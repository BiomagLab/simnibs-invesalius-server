# InVesalius integration

See the [installation and startup guide](../README.md) first.

## Relay access and sessions

Local use keeps the existing commands and uses the `default` session. Without a token, the relay accepts loopback clients only and keeps Socket.IO's same-origin checks. Payloads are limited to 1 MB; this protocol sends file paths, not MRI or mesh contents.

For network use, set `SIMNIBS_RELAY_TOKEN` to the same secret in the relay and worker environments. Set `SIMNIBS_SESSION` in the worker to identify the paired navigation session (letters, digits, `_` and `-`, up to 64 characters). Start the relay and worker with the desired host/port, then pass the token and session in InVesalius's remote URL:

```bash
python app.py --remote-host "http://<relay-host>:<port>?token=<url-encoded-secret>&session=station1"
```

Clients that support Socket.IO authentication can instead provide `auth={"token": "...", "session": "station1", "role": "neuronavigation"}`. The worker sends its authentication automatically. Each session accepts one SimNIBS worker, and messages/results stay within that session. Run one relay process; multiple relay processes do not share session state. The relay script disables request logs to avoid recording URL tokens; when launching with Uvicorn directly, use `--log-level warning --no-access-log`. Use HTTPS through a trusted reverse proxy when the network is not trusted, and keep token-bearing URLs out of proxy logs and shared command histories.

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

## Live E-field

The worker uses the `live` session by default. Override it with
`SIMNIBS_SESSION` and use the same session in the tracking client.
Restart the worker after a relay disconnect.

Preparation requires scalp (1005) and gray matter (1002) triangles.
It stores subject geometry, projection weights and default isotropic
SimNIBS conductivities for the volume tags present. Unknown tissues fail
preparation. Custom session conductivities and anisotropy are unsupported.
Use trusted local files. The worker checks the mesh SHA-256 and extends
the cuNIBS 0.6.1 tissue tables in memory.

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
