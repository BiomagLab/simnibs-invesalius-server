# SimNIBS server for InVesalius

Run CHARM head modeling and TMS electric-field simulations from [InVesalius 3](https://github.com/invesalius/invesalius3). The Windows setup downloads SimNIBS 4.6 automatically. Only the experimental live mode requires an NVIDIA GPU.

## Install on Windows x64

Install [Git](https://git-scm.com/downloads/win), [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Visual Studio Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/). Select **Desktop development with C++** with MSVC and the Windows SDK.

Open PowerShell and run these commands. If you already cloned the repository, open its folder and start at `uv sync`.

```powershell
git clone https://github.com/BiomagLab/simnibs-invesalius-server.git
cd simnibs-invesalius-server
uv sync
uv run native.py
```

**Both setup commands are required.** `uv sync` creates the Python 3.11 environment. `uv run native.py` installs the Windows libraries SimNIBS needs. Repeat both if you recreate `.venv`.

Verify the installation. The command should print `SimNIBS ready`.

```powershell
uv run python -c "from simnibs import mesh_io, sim_struct; from simnibs.segmentation import charm_main; sim_struct.SESSION(); print('SimNIBS ready')"
```

## Run locally

Start each command in a **separate terminal** and leave it running.

1. Start the relay from this repository.

   ```powershell
   uv run python relay_server.py 5000
   ```

2. Start the SimNIBS worker from the same folder.

   ```powershell
   uv run python server.py 5000
   ```

3. Open the InVesalius 3 folder, activate its own Python environment and launch a version with SimNIBS support.

   ```powershell
   python app.py --remote-host http://127.0.0.1:5000
   ```

Use the SimNIBS panel in InVesalius to run CHARM, simulate a coil pose or open a result. Choose a separate output folder outside the MRI and head model directories. The worker processes one job at a time.

If port 5000 is busy, change it in all three commands. For separate computers, make sure both applications can access the same file paths and follow the [network setup](docs/integration.md#relay-access-and-sessions).

## Optional live E-field (experimental)

**For development only.** This mode requires a compatible tracking client and an NVIDIA GPU with a CUDA 13 compatible driver. The standard InVesalius workflow above does not enable live updates.

With the relay running, replace the example paths and current slope (A/s) below. Prepare each CHARM mesh once, then start the live worker. uv manages Python 3.12 and cuNIBS separately.

```powershell
uv run python prepare_live.py C:\data\head.msh C:\data\head.live.npz
uv run --python 3.12 live_worker.py C:\data\head.msh C:\data\coil.ccd C:\data\head.live.npz http://127.0.0.1:5000 --didt 1000000
```

Keep the generated file private. Restart the worker when changing the head, coil or current slope. See the [integration guide](docs/integration.md) for mesh requirements, live tracking and Socket.IO messages.
