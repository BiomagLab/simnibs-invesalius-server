# simnibs-invesalius-server

External processing server that runs [SimNIBS](https://simnibs.github.io/simnibs/) head modelling and TMS electric-field simulations, and relays results back to [InVesalius](https://github.com/invesalius/invesalius3) via Socket.IO.

---

## Architecture

Two processes sit between InVesalius and SimNIBS:

- **`relay_server.py`** — a small async Socket.IO/ASGI hub. It has no SimNIBS dependency and just forwards messages between rooms: `from_neuronavigation` → `to_simnibs`, `from_simnibs` → `to_neuronavigation`, `from_robot` → `to_neuronavigation`.
- **`server.py`** — the SimNIBS worker. Connects to the relay as a Socket.IO client, polls its receive buffer, dispatches requests to the `processing/` runners, and emits progress/results/errors back through the relay.

```
InVesalius  <-- Socket.IO -->  relay_server.py  <-- Socket.IO -->  server.py  -->  SimNIBS
```

---

## Structure

```
simnibs-invesalius-server/
├── relay_server.py
├── server.py
├── src/
│   └── simnibs_server/
│       ├── core/
│       │   ├── socket_client.py
│       │   ├── message_handler.py
│       │   └── message_emit.py
│       └── processing/
│           ├── charm_runner.py
│           ├── sim_runner.py
│           ├── msh_to_surface.py
│           └── output_dir.py
├── requirements.txt
└── README.md
```

---

## Message protocol

All messages follow the InVesalius pubsub format: `{"topic": "...", "data": {...}}`.

SimNIBS requests from the updated InVesalius include a unique `request_id` in `data`. The worker echoes it in progress, completion, file-opening, and error events, including validation and busy errors. Each running job keeps its own ID. Requests without an ID remain supported for older clients.

### Incoming (InVesalius → server)

| Topic | Data | Notes |
|---|---|---|
| `From Neuronavigation: Send coil pose` | `coord` | Received but currently unused server-side — InVesalius owns the coil-pose → `matsimnibs` conversion. |
| `SimNIBS: Run charm` | `subject_dir`, `mri_files`, `forcerun`, `force_qform`, `force_sform` | Runs CHARM segmentation. `forcerun` uses a new sibling directory when `subject_dir` is not empty. |
| `SimNIBS: Cancel charm` | — | CHARM cannot be interrupted via the Python API; this only reports the limitation back. |
| `SimNIBS: Run simulation` | `m2m_dir`, `output_dir`, `coil`, `didt`, `matsimnibs`, `overwrite` | Runs a TMS e-field simulation for one coil position. Requires a coil pose matrix from navigation. |
| `SimNIBS: Cancel simulation` | — | Same limitation as charm cancellation. |
| `SimNIBS: Convert msh` | `result_msh` | Converts an existing result `.msh` to a VTK surface without re-running the simulation. |

### Outgoing (server → InVesalius)

| Topic | Data | Sent when |
|---|---|---|
| `SimNIBS progress` | `message`, `percent`, `request_id` | Throughout CHARM, simulation, and msh conversion. |
| `Charm done` | `m2m_dir`, `request_id` | CHARM finishes successfully; followed by `SimNIBS open nifti` for the tissue-label NIfTI. |
| `SimNIBS efield loaded` | `result_msh`, `request_id` | Simulation (or standalone conversion) finishes; path is the VTK surface. Conversion failures emit `SimNIBS error` and preserve the raw `.msh`. |
| `SimNIBS error` | `message`, `request_id` | Any failure in charm, simulation, or conversion. |
| `SimNIBS open nifti` | `filepath`, `request_id` | Asks InVesalius to load the tissue-label NIfTI only if the matching CHARM result was accepted. |
| `Open other files` | `filepath` | Legacy file-opening event for requests without an ID. |

### Behavior notes

- **Output folders**: simulation runs use a new `output_dir_<unique-id>` directory by default. `overwrite: true` uses the requested directory only if it is empty; otherwise a new sibling directory is created. CHARM refuses non-empty directories unless `forcerun: true`, which also creates a new sibling. Existing files are never deleted. Completion events carry the actual output path.
- **Input protection**: use dedicated output directories outside the input MRI/model directories. Outputs cannot contain input files or overlap input model directories. Filesystem roots, the home directory, and the working directory are rejected as outputs.
- **One task at a time**: CHARM, simulations, and conversions share one processing slot. Additional requests receive a busy error. Shutdown waits for the current task to finish before disconnecting.
- **Request lifetime**: the updated InVesalius keeps its active request across a temporary disconnect in the same project. Cancelled requests, results from a closed project, and duplicate completions are ignored. Closing or restarting InVesalius does not restore an active request. Cancellation discards the client-side result; it does not stop the solver or free the worker until processing ends.
- **Reconnects**: completion, error, and file-opening events remain queued in the worker until acknowledged by the relay. The relay replays the latest completion (and its file-opening event) when navigation reconnects to the same session, retaining the last 128 sessions. Delivery can repeat an event after a lost acknowledgement. This state is kept in memory and is lost when the corresponding process exits; progress events are not replayed.
- **Validation**: malformed requests emit an error without stopping the worker. Flags must be booleans; `didt` must be finite; `matsimnibs` must be a finite, non-singular 4x4 matrix with homogeneous last row `[0, 0, 0, 1]`.
- **Surface conversion**: the gray-matter triangle surface (tag `1002`) must exist. Other tissue surfaces are never substituted. Vector-only meshes reuse one interpolation for both vector output and its magnitude.
- **GMSH**: `open_in_gmsh` is disabled for simulation runs — results are rendered in InVesalius instead.

---

## Windows x64 setup with uv

Install [uv](https://docs.astral.sh/uv/), Git and Visual Studio Build Tools with **Desktop development with C++** (MSVC and the Windows SDK). The `surfa` dependency builds from source. You can skip the standalone SimNIBS installer, Conda and Pixi.

From the repository root, run both commands in PowerShell once per environment.

```powershell
uv sync
uv run native.py
```

1. `uv sync` creates a Python 3.11 environment in `.venv` and downloads SimNIBS 4.6.0 and its Python dependencies. The first download can take several minutes.
2. **The second command is required.** [native.py](native.py) downloads eight Windows packages from conda-forge, verifies their SHA-256 hashes and extracts the MUMPS bindings and native libraries (including GMP, MPFR, BLAS and LAPACK) into `.venv`. It also registers the DLL directory for Python processes in that environment.

Repeat both steps if you recreate `.venv`. Close processes using it before reinstalling. To check the installation before starting a job, run

```powershell
uv run python -c "from simnibs import mesh_io, sim_struct; from simnibs.segmentation import charm_main; print(type(sim_struct.SESSION()))"
```

## Running

With the Windows setup above, start the relay and worker in separate terminals from the repository root.

```powershell
# Terminal 1
uv run python relay_server.py 5000

# Terminal 2
uv run python server.py 5000
```

Then run `python app.py --remote-host http://127.0.0.1:5000` from the InVesalius 3 directory in its own Python environment.

### Using an existing SimNIBS installation

Start the relay, then the SimNIBS server (from a SimNIBS-enabled Python environment), then InVesalius pointed at the relay:

```bash
python relay_server.py [host] <port>
python server.py [host] <port>          # same host/port as the relay
python app.py --remote-host http://<relay-host>:<port>   # InVesalius
```

Default host for both is `127.0.0.1`.

### Relay access and sessions

Local use keeps the existing commands and uses the `default` session. Without a token, the relay accepts loopback clients only and keeps Socket.IO's same-origin checks. Payloads are limited to 1 MB; this protocol sends file paths, not MRI or mesh contents.

For network use, set `SIMNIBS_RELAY_TOKEN` to the same secret in the relay and worker environments. Set `SIMNIBS_SESSION` in the worker to identify the paired navigation session (letters, digits, `_` and `-`, up to 64 characters). Start the relay and worker with the desired host/port, then pass the token and session in InVesalius's remote URL:

```bash
python app.py --remote-host "http://<relay-host>:<port>?token=<url-encoded-secret>&session=station1"
```

Clients that support Socket.IO authentication can instead provide `auth={"token": "...", "session": "station1", "role": "neuronavigation"}`. The worker sends its authentication automatically. Each session accepts one SimNIBS worker, and messages/results stay within that session. Run one relay process; multiple relay processes do not share session state. The relay script disables request logs to avoid recording URL tokens; when launching with Uvicorn directly, use `--log-level warning --no-access-log`. Use HTTPS through a trusted reverse proxy when the network is not trusted, and keep token-bearing URLs out of proxy logs and shared command histories.

---

## Experimental live cortical field

The optional live worker uses a separate relay session. The existing
SimNIBS worker and static results still use their original protocol.
InVesalius needs a client for the events below. This prototype has only
been exercised with simulated tracking and is intended for development.

### Prepare a subject and start the worker

Use the Windows setup above and an NVIDIA GPU with a CUDA 13 compatible
driver. Preparation runs under SimNIBS 4.6 (Python 3.11). The worker's
inline dependencies let uv run cuNIBS 0.6.1 under Python 3.12 separately.

```powershell
# Once per head, choose a new output file outside the repository.
uv run python prepare_live.py C:\data\head.msh C:\data\head.live.npz

# Terminal 1, unless the relay is already running
uv run python relay_server.py 5000

# Terminal 2, replace the example current slope with the intended A/s
uv run --python 3.12 live_worker.py C:\data\head.msh C:\data\coil.ccd C:\data\head.live.npz http://127.0.0.1:5000 --didt 1000000
```

Preparation requires scalp (1005) and gray matter (1002) triangles.
It stores subject geometry, projection weights and default isotropic
SimNIBS conductivities for the volume tags present. Unknown tissues fail
preparation. Custom session conductivities and anisotropy are unsupported.
Keep this file private and use only trusted local inputs. The worker checks
the mesh SHA-256 and extends the pinned cuNIBS tissue tables in memory.
Restart the worker to change head, coil or current slope, or after a relay
disconnect. Use one tracking source per session. The default live session
is `live`; set `SIMNIBS_SESSION` to change it. Relay token rules apply.

### Client contract

Connect as `neuronavigation` on the same live session. Use the existing
`from_neuronavigation` and `to_neuronavigation` Socket.IO events with
the usual `topic` and `data` envelope. All three messages include
`data.mesh_id`, the lowercase SHA-256 printed during preparation.

| Topic | Additional data |
|---|---|
| `Live E-field: Pose` | Send a rigid 4×4 `matsimnibs` in the head frame (mm) and an increasing numeric `timestamp` in monotonic seconds on every tracking sample, including stationary samples. |
| `Live E-field: Field` | Echoed `timestamp`, `method` (`fem` or `local6d`), `didt` in A/s and binary `values` in V/m. |
| `Live E-field: Clear` | Hide the previous field. |

Decode `values` as little-endian float32 magnitudes in ascending mesh node
ID order for surface 1002, matching the static VTK export. Each frame
must fit the relay's 1,000,000-byte limit (250,000 vertices). The client
must verify the mesh, vertex mapping, count and timestamp before display,
distinguish estimates from FEM results, and clear on tracking loss,
disconnect or stale data. Live frames are never replayed.

Use exactly one navigation client in the live session. Its Socket.IO
handler for `Live E-field: Field` must **return true after displaying
the field**. Return false to reject a stale or invalid frame. The worker
waits for this acknowledgement while tracking continues. The relay
disconnects an unresponsive viewer after one second to prevent queued
frames. Acknowledge only after the UI consumes the frame. Returning true
when adding a frame to a UI queue defeats this protection.

Keep the acknowledged field visible while fresh tracking samples remain
within 0.1 mm and 0.1° of its pose. The worker suppresses duplicate frames,
so monitor tracking freshness independently of frame arrival. Hide the
overlay immediately on tracking loss or when the displayed pose differs by
more than 1 mm or 1°. Reject delayed frames before painting them.

### Experimental motion policy

Only the latest pending pose is kept. Tracking runs at the input rate and
the worker starts at most 30 visual updates per second. Clears bypass
that rate limit. The following thresholds need
validation with the actual tracker, coil geometry and network latency.

- Hide the field above 50 mm/s or 60°/s, or if the coil origin is over
  30 mm from the nearest scalp vertex. This distance does not measure
  casing clearance.
- Use FEM above 10 mm/s or 10°/s until the fast-motion cutoff. Slower
  movement can use a first-order estimate within ±1 mm and ±1° per
  component in the reference coil frame. Outside that box use FEM.
- After 300 ms within 0.3 mm and 0.3°, build a local model from a FEM
  result and 12 extra solves interleaved with tracking. The initial FEM
  field can be reused for a stationary coil. Movement that breaks stability
  invalidates unfinished samples even if the coil returns before the next
  update. Recenter when stable outside that smaller region.
- Discard results if a newer pose differs by more than 1 mm or 1°,
  motion invalidates the calculation, or the server-side age exceeds
  300 ms. The client must also check end-to-end age using its own clock.

Run the motion checks with `uv run python -m unittest discover -s tests`.

## Requirements for an existing SimNIBS environment

- Python 3.10+
- SimNIBS 4.x installed with its Python environment active — `simnibs.segmentation.charm_main`, `simnibs.simulation`, and `simnibs.mesh_io` must be importable.
- InVesalius 3
- See [requirements.txt](requirements.txt) for the remaining Python dependencies (Socket.IO client/server, uvicorn, scipy, nibabel).
