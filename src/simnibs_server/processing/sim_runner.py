#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import glob
import logging
import os
import shutil
from typing import Callable, Optional

log = logging.getLogger(__name__)

ProgressCb = Callable[[str, int], None]
DoneCb = Callable[[bool, Optional[str], Optional[str]], None]

# Files that only SimNIBS writes into an output folder.
_SIM_ARTIFACT_PATTERNS = (
    "simnibs_simulation*.mat",
    "simnibs_simulation*.log",
    "*_TMS_*.msh",
)


def run(
    m2m_dir: str,              # m2m_subjectID folder produced by CHARM
    out_dir: str,              # where simulation results are written
    coil: str,                 # SimNIBS coil file (.tcd or .ccd)
    didt: float,               # rate of change of coil current (A/s), e.g. 1e6
    matsimnibs: list,          # 4×4 coil-to-MRI transform, as a nested list
    progress_cb: ProgressCb,   # called with (message, percent) during the run
    done_cb: DoneCb,           # called with (success, error_msg, result_msh_path)
    overwrite: bool = False,   # empty out_dir first, discarding the previous run
) -> None:
    """Run a TMS e-field simulation using the SimNIBS Python API.

    Called in a daemon thread by the message handler.
    """
    try:
        import simnibs
        from simnibs import sim_struct
    except ImportError as exc:
        done_cb(False, f"Could not import simnibs: {exc}", None)
        return

    if overwrite:
        try:
            removed = _clear_output_dir(out_dir)
        except Exception as exc:
            done_cb(False, f"Could not empty the output folder {out_dir}: {exc}", None)
            return
        if removed:
            log.info("Emptied %s (%d entries) before re-running", out_dir, removed)

    os.makedirs(out_dir, exist_ok=True)
    progress_cb("Building simulation session…", 5)

    try:
        import numpy as np

        s = sim_struct.SESSION()
        s.subpath = m2m_dir
        s.pathfem = out_dir

        tms = s.add_tmslist()
        tms.fnamecoil = coil

        pos = tms.add_position()
        pos.matsimnibs = np.array(matsimnibs)
        pos.didt = didt

        progress_cb("Running SimNIBS simulation…", 10)
        simnibs.run_simnibs(s)

    except Exception as exc:
        done_cb(False, str(exc), None)
        return

    # Locate the output mesh (SimNIBS writes subject_TMS_*.msh)
    result_msh = _find_result_msh(out_dir)
    if result_msh is None:
        done_cb(False, f"Simulation finished but no result .msh found in {out_dir}", None)
        return

    # InVesalius cannot read gmsh .msh files, so convert the E-field to a VTK
    # surface it can render directly. On failure, fall back to the raw mesh.
    progress_cb("Preparing E-field surface…", 95)
    result_path = result_msh
    try:
        from src.simnibs_server.processing import msh_to_surface

        surface_path, vmin, vmax = msh_to_surface.convert(result_msh)
        log.info("E-field surface written: %s (range %.3g..%.3g)", surface_path, vmin, vmax)
        result_path = surface_path
    except Exception as exc:
        log.exception("Could not convert result mesh to a VTK surface: %s", exc)

    progress_cb("Simulation complete.", 100)
    done_cb(True, None, result_path)


def _is_simnibs_output_dir(out_dir: str) -> bool:
    """True if out_dir holds files SimNIBS wrote, and is therefore safe to empty."""
    return any(
        glob.glob(os.path.join(out_dir, pattern)) for pattern in _SIM_ARTIFACT_PATTERNS
    )


def _has_results(out_dir: str) -> bool:
    """True if SimNIBS would refuse to run in out_dir because it already holds results."""
    return bool(glob.glob(os.path.join(out_dir, "simnibs_simulation*.mat")))


def resolve_output_dir(out_dir: str, limit: int = 100) -> str:
    """Return the folder this run should write to, given what is already on disk."""
    if not out_dir or not _has_results(out_dir):
        return out_dir
    for n in range(2, limit + 1):
        candidate = f"{out_dir}_{n:03d}"
        if not _has_results(candidate):
            return candidate
    return out_dir


def _clear_output_dir(out_dir: str) -> int:
    """Only ever empties a folder SimNIBS itself wrote to."""
    if not os.path.isdir(out_dir) or not _is_simnibs_output_dir(out_dir):
        return 0
    removed = 0
    for name in os.listdir(out_dir):
        entry = os.path.join(out_dir, name)
        if os.path.isdir(entry) and not os.path.islink(entry):
            shutil.rmtree(entry)
        else:
            os.unlink(entry)
        removed += 1
    return removed


def _find_result_msh(out_dir: str) -> Optional[str]:
    """Return the first TMS result mesh found in out_dir, or None."""
    for name in os.listdir(out_dir):
        if name.endswith(".msh") and "_TMS_" in name:
            return os.path.join(out_dir, name)
    return None
