#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
import os
from typing import Callable, Optional

from src.simnibs_server.processing.output_dir import create_output_dir

log = logging.getLogger(__name__)

ProgressCb = Callable[[str, int], None]
DoneCb = Callable[[bool, Optional[str], Optional[str]], None]


def run(
    m2m_dir: str,
    out_dir: str,
    coil: str,
    didt: float,
    matsimnibs: list,
    progress_cb: ProgressCb,
    done_cb: DoneCb,
    overwrite: bool = False,
) -> None:
    """Run a TMS simulation without deleting previous results."""
    try:
        import numpy as np
        import simnibs
        from simnibs import sim_struct

        m2m_dir = os.path.abspath(m2m_dir)
        progress_cb("Building simulation session...", 5)
        s = sim_struct.SESSION()
        out_dir = create_output_dir(out_dir, [m2m_dir, coil], fresh=not overwrite)
        progress_cb(f"Writing to {out_dir}", 6)
        s.subpath = m2m_dir
        s.pathfem = out_dir
        s.open_in_gmsh = False
        tms = s.add_tmslist()
        tms.fnamecoil = coil
        pos = tms.add_position()
        pos.matsimnibs = np.array(matsimnibs)
        pos.didt = didt
        progress_cb("Running SimNIBS simulation...", 10)
        simnibs.run_simnibs(s)

        result_msh = _find_result_msh(out_dir)
        if result_msh is None:
            raise RuntimeError(f"Simulation finished but no result .msh found in {out_dir}")
        progress_cb("Preparing E-field surface...", 95)
        from src.simnibs_server.processing import msh_to_surface

        try:
            surface_path, vmin, vmax = msh_to_surface.convert(result_msh)
        except Exception as exc:
            raise RuntimeError(
                f"Simulation output preserved at {result_msh}, but VTK conversion failed: {exc}"
            ) from exc
        log.info("E-field surface written: %s (range %.3g..%.3g)", surface_path, vmin, vmax)
        progress_cb("Simulation complete.", 100)
    except Exception as exc:
        log.exception("Simulation failed")
        done_cb(False, str(exc), None)
    else:
        done_cb(True, None, surface_path)


def _find_result_msh(out_dir: str) -> Optional[str]:
    """Return the first TMS result mesh found in this run's output directory."""
    for name in sorted(os.listdir(out_dir)):
        if name.endswith(".msh") and "_TMS_" in name:
            return os.path.join(out_dir, name)
    return None
