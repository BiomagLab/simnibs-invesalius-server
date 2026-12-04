"""Create output directories without deleting previous results or input data."""

import tempfile
from pathlib import Path


def create_output_dir(path: str, inputs: list[str], *, fresh: bool = False) -> str:
    output = Path(path).resolve()
    if output in (Path(output.anchor), Path.home().resolve(), Path.cwd().resolve()):
        raise ValueError(f"Choose a dedicated output directory: {output}")
    for source in inputs:
        source = Path(source).resolve()
        if (source == output or output in source.parents
                or (source.is_dir() and source in output.parents)):
            raise ValueError(f"Output directory overlaps input data: {source}")
    if output.exists() and not output.is_dir():
        raise ValueError(f"Output path is not a directory: {output}")
    if fresh or (output.is_dir() and any(output.iterdir())):
        output.parent.mkdir(parents=True, exist_ok=True)
        return tempfile.mkdtemp(prefix=output.name + "_", dir=output.parent)
    output.mkdir(parents=True, exist_ok=True)
    return str(output)
