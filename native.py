# /// script
# requires-python = ">=3.11.4,<3.12"
# dependencies = ["zstandard"]
# ///
"""Install the Windows binaries needed by SimNIBS in the project's uv environment."""

import hashlib
import io
import tarfile
import urllib.request
import zipfile
from pathlib import Path

import zstandard

PACKAGES = {
    'libgcc-16.2.0-h110b43a_10.conda': 'cd2bcb9da5c9e96a50df0c2d2b6da98139ba723e11d095da91822458b5e8e942',
    'libwinpthread-12.0.0.r688.g6b2176247.1-h57928b3_0.conda': 'bab5558663cb0e964988b859abd69d0f2380b6ea9f140495ab543e51af13635d',
    'gmp-6.3.0-hbc858fe_3.conda': '4d5c62e6694cfc3433fb6fa09bb238db078204a19b16ee7f922073da6fd0220f',
    'libblas-3.9.0-35_h5709861_mkl.conda': '4180e7ab27ed03ddf01d7e599002fcba1b32dcb68214ee25da823bac371ed362',
    'liblapack-3.9.0-35_hf9ab0e9_mkl.conda': '56e0992fb58eed8f0d5fa165b8621fa150b84aa9af1467ea0a7a9bb7e2fced4f',
    'mpfr-4.2.2-hb393127_1.conda': '8d2a8450dc7a45f712ae49e9ea4e97c8870314b22cda65a421c3553941148518',
    'mumps-seq-5.8.2-flang_h3fd9f6e_3.conda': '1d800093f8a0415f3c9677d24ede8ba6ba0c9c037cfbf4d783592d4c1ae09883',
    'python-mumps-0.0.6-nompi_hdcb7f73.conda': 'd2af173af892249122398b99a2523c180b5d744bb668184a2d341c2bc4610a5e',
}


def install():
    env = Path(__file__).resolve().parent / ".venv"
    site = env / "Lib/site-packages"
    if not (env / "Scripts/python.exe").is_file() or not site.is_dir():
        raise SystemExit("Run uv sync first on Windows x64.")

    for name, digest in PACKAGES.items():
        print(f"Installing {name}")
        url = f"https://conda.anaconda.org/conda-forge/win-64/{name}"
        with urllib.request.urlopen(url, timeout=45) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch for {name}")

        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            payload = next(n for n in archive.namelist() if n.startswith("pkg-"))
            with zstandard.ZstdDecompressor().stream_reader(archive.open(payload)) as stream:
                with tarfile.open(fileobj=stream, mode="r|") as files:
                    for member in files:
                        dll = member.name.startswith("Library/bin/") and member.name.endswith(".dll")
                        if member.isfile() and (dll or member.name.startswith("Lib/site-packages/mumps/")):
                            files.extract(member, env, filter="data")

    (site / "simnibs_dlls.pth").write_text(
        'import os, sys; os.path.isdir(sys.prefix + "/Library/bin") and '
        'os.add_dll_directory(sys.prefix + "/Library/bin")\n'
    )


if __name__ == "__main__":
    install()
