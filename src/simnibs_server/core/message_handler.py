#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
import math
import os
import threading
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from src.simnibs_server.core.socket_client import SocketClient
    from src.simnibs_server.core.message_emit import MessageEmit

log = logging.getLogger(__name__)


class MessageHandler:
    def __init__(self, socket_client: "SocketClient", message_emit: "MessageEmit") -> None:
        self._client = socket_client
        self._emit = message_emit
        self._job_lock = threading.Lock()
        self._job_thread = None

    def process_messages(self) -> None:
        """Drain the socket buffer and dispatch each message."""
        for msg in self._client.get_buffer():
            try:
                if not isinstance(msg, dict) or not isinstance(msg.get("topic"), str):
                    raise ValueError("Message must contain a string topic.")
                data = msg.get("data", {})
                if not isinstance(data, dict):
                    raise ValueError("Message data must be an object.")
                self._dispatch(msg["topic"], data)
            except Exception as exc:
                log.exception("Could not process request")
                self._emit.error(f"Invalid or failed request: {exc}")

    def _start_job(self, target, **kwargs) -> None:
        if not self._job_lock.acquire(blocking=False):
            self._emit.error("Server is busy; wait for the current task to finish.")
            return

        def execute():
            try:
                target(**kwargs)
            except Exception as exc:
                log.exception("Processing task failed")
                self._emit.error(str(exc))
            finally:
                self._job_lock.release()

        self._job_thread = threading.Thread(target=execute, daemon=False, name="simnibs-job")
        try:
            self._job_thread.start()
        except Exception:
            self._job_lock.release()
            raise

    def wait(self) -> None:
        """Keep the connection alive until the current task has reported its result."""
        if self._job_thread and self._job_thread.is_alive():
            log.info("Waiting for the current processing task to finish.")
            self._job_thread.join()

    @staticmethod
    def _path(data: dict, key: str) -> str:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError(f"{key} must be a non-empty path string.")
        return value

    @staticmethod
    def _flag(data: dict, key: str) -> bool:
        value = data.get(key, False)
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false.")
        return value

    def _dispatch(self, topic: str, data) -> None:
        match topic:
            case "From Neuronavigation: Send coil pose":
                self._on_coil_pose(data)
            case "SimNIBS: Run charm":
                self._on_run_charm(data)
            case "SimNIBS: Cancel charm":
                self._on_cancel_charm()
            case "SimNIBS: Run simulation":
                self._on_run_simulation(data)
            case "SimNIBS: Cancel simulation":
                self._on_cancel_simulation()
            case "SimNIBS: Convert msh":
                self._on_convert_msh(data)
            case _ if topic.startswith("SimNIBS:"):
                log.warning("Ignoring unknown request %r — is this server up to date?", topic)

    def _on_coil_pose(self, data: dict) -> None:
        # InVesalius owns the coil-pose -> matsimnibs
        log.debug("Coil pose received from navigation (unused server-side): %s", data.get("coord"))

    def _on_run_charm(self, data: dict) -> None:
        from src.simnibs_server.processing import charm_runner

        subject_dir = self._path(data, "subject_dir")
        mri_files = data.get("mri_files", [])
        forcerun = self._flag(data, "forcerun")
        force_qform = self._flag(data, "force_qform")
        force_sform = self._flag(data, "force_sform")

        if not isinstance(mri_files, list) or not 1 <= len(mri_files) <= 2:
            raise ValueError("mri_files must contain one T1 path and optionally one T2 path.")
        for path in mri_files:
            self._path({"mri_file": path}, "mri_file")
        if force_qform and force_sform:
            raise ValueError("force_qform and force_sform cannot both be true.")

        self._start_job(
            charm_runner.run,
            subject_dir=subject_dir,
            mri_files=mri_files,
            forcerun=forcerun,
            force_qform=force_qform,
            force_sform=force_sform,
            progress_cb=lambda msg, pct: self._emit.progress(msg, pct),
            done_cb=self._on_charm_done,
        )

    def _on_cancel_charm(self) -> None:
        log.info("Cancel charm requested")
        self._emit.progress("Cancellation requested — charm is running and cannot be "
                            "interrupted cleanly via the Python API.", 0)

    def _on_charm_done(self, success: bool, error: Optional[str], subject_dir: Optional[str]) -> None:
        if success:
            self._emit.charm_done(subject_dir)
            self._open_m2m_nifti(subject_dir)
        else:
            self._emit.error(error or "charm failed")

    def _on_run_simulation(self, data: dict) -> None:
        from src.simnibs_server.processing import sim_runner
        import numpy as np

        m2m_dir = self._path(data, "m2m_dir")
        out_dir = self._path(data, "output_dir")
        coil = self._path(data, "coil")
        didt = data.get("didt", 1_000_000.0)
        matsimnibs = data.get("matsimnibs")
        overwrite = self._flag(data, "overwrite")

        if (isinstance(didt, bool) or not isinstance(didt, (int, float))
                or not math.isfinite(didt)):
            raise ValueError("didt must be a finite number.")
        matrix = np.asarray(matsimnibs)
        if (matrix.shape != (4, 4) or matrix.dtype.kind not in "iuf"
                or not np.isfinite(matrix).all()
                or not np.allclose(matrix[3], [0, 0, 0, 1])
                or np.linalg.matrix_rank(matrix[:3, :3]) < 3):
            raise ValueError("matsimnibs must be a finite, non-singular 4x4 coil pose matrix.")
        self._start_job(
            sim_runner.run,
            m2m_dir=m2m_dir,
            out_dir=out_dir,
            coil=coil,
            didt=didt,
            matsimnibs=matsimnibs,
            progress_cb=self._emit.progress,
            done_cb=self._on_sim_done,
            overwrite=overwrite,
        )

    def _on_convert_msh(self, data: dict) -> None:
        """Convert a result .msh that already exists on disk."""
        result_msh = self._path(data, "result_msh")
        if not os.path.isfile(result_msh):
            self._emit.error(f"SimNIBS: Convert msh — file not found: {result_msh}")
            return

        self._start_job(self._convert_msh, result_msh=result_msh)

    def _convert_msh(self, result_msh: str) -> None:
        from src.simnibs_server.processing import msh_to_surface

        try:
            surface_path, vmin, vmax = msh_to_surface.convert(
                result_msh, progress_cb=lambda msg, pct: self._emit.progress(msg, pct)
            )
        except Exception as exc:  # noqa: BLE001 - report back to InVesalius
            log.exception("Could not convert %s", result_msh)
            self._emit.error(f"Could not convert {os.path.basename(result_msh)}: {exc}")
            return

        log.info("E-field surface written: %s (range %.3g..%.3g)", surface_path, vmin, vmax)
        self._emit.progress("E-field surface ready.", 100)
        self._emit.simulation_done(surface_path)

    def _on_cancel_simulation(self) -> None:
        log.info("Cancel simulation requested")
        self._emit.progress("Cancellation requested — simulation cannot be interrupted "
                            "cleanly via the Python API.", 0)

    def _on_sim_done(self, success: bool, error: Optional[str], result_msh: Optional[str]) -> None:
        if success:
            self._emit.simulation_done(result_msh)
        else:
            self._emit.error(error or "simulation failed")

    def _open_m2m_nifti(self, subject_dir: Optional[str]) -> None:
        """After charm completes, tell InVesalius to open the tissue-label NIfTI."""
        if not subject_dir:
            return
        for name in ("final_tissues.nii.gz", "final_tissues.nii"):
            nifti_path = os.path.join(subject_dir, name)
            if os.path.isfile(nifti_path):
                self._emit.open_nifti(nifti_path)
                return
        log.warning("charm done but no tissue NIfTI found in %s", subject_dir)
