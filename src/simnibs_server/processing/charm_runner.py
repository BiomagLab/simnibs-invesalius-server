#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
from pathlib import Path
from typing import Callable, Optional

from src.simnibs_server.processing.output_dir import create_output_dir

log = logging.getLogger(__name__)

ProgressCb = Callable[[str, int], None]
DoneCb = Callable[[bool, Optional[str], Optional[str]], None]


def run(
    subject_dir: str,
    mri_files: list[str],
    forcerun: bool = False,
    force_qform: bool = False,
    force_sform: bool = False,
    progress_cb: ProgressCb = lambda *_: None,
    done_cb: DoneCb = lambda *_: None,
) -> None:
    """Run CHARM in the handler's background thread and report the outcome once."""
    try:
        from simnibs.segmentation import charm_main

        if not mri_files or len(mri_files) > 2:
            raise ValueError("Provide one T1 MRI and optionally one T2 MRI.")
        mri_files = [str(Path(path).resolve()) for path in mri_files]
        for path in mri_files:
            if not Path(path).is_file():
                raise ValueError(f"MRI file not found: {path}")
        output = Path(subject_dir)
        if output.is_dir() and any(output.iterdir()) and not forcerun:
            raise ValueError("Output directory is not empty; use forcerun for a new sibling directory.")
        subject_dir = create_output_dir(subject_dir, mri_files)
        progress_cb(f"Starting CHARM segmentation in {subject_dir}", 0)
        charm_main.run(
            subject_dir=subject_dir,
            T1=mri_files[0],
            T2=mri_files[1] if len(mri_files) > 1 else None,
            registerT2=len(mri_files) > 1,
            initatlas=True,
            segment=True,
            create_surfaces=True,
            mesh_image=True,
            force_qform=force_qform,
            force_sform=force_sform,
        )
        if not Path(subject_dir).is_dir():
            raise RuntimeError(f"Expected output folder not found: {subject_dir}")
        progress_cb("Head model complete.", 100)
    except Exception as exc:
        log.exception("CHARM failed")
        done_cb(False, str(exc), None)
    else:
        done_cb(True, None, subject_dir)
