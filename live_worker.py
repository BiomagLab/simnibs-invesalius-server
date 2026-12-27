# /// script
# requires-python = "==3.12.*"
# dependencies = ["cunibs[cu13]==0.6.1", "python-socketio[client]>=5.18.1"]
# ///
"""Experimental live cuNIBS worker for one head, coil and relay session."""
import argparse
import logging
import os
from threading import Condition
from time import monotonic

import numpy as np
import socketio
from cunibs import Coil, CoilPose, Subject

from src.simnibs_server.core.motion import MAX_GAP, Motion, difference
from src.simnibs_server.processing.cortical_solver import CorticalSolver, load_projection
from src.simnibs_server.processing.local_field import LocalField


def serve(client, solver, data, relay, auth):
    mesh_id = str(data["mesh_id"])
    motion = Motion(data["scalp"])
    ready = Condition()
    stopped = False

    @client.event
    def disconnect(reason=None):
        nonlocal stopped
        with ready:
            stopped = True
            ready.notify()

    @client.on("to_simnibs")
    def receive(message):
        if not isinstance(message, dict) or message.get("topic") != "Live E-field: Pose":
            return
        with ready:
            try:
                payload = message["data"]
                if payload["mesh_id"] != mesh_id:
                    raise ValueError("Wrong head mesh")
                matrix = CoilPose(payload["matsimnibs"]).matrix
                if motion.update(matrix, payload["timestamp"], monotonic()) is None:
                    return
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                logging.warning("Invalid tracking sample: %s", exc)
                motion.latest = None
                motion.anchor = None
                motion.generation += 1
            ready.notify()

    def send(topic, **payload):
        payload["mesh_id"] = mesh_id
        message = {"topic": "Live E-field: " + topic, "data": payload}
        if client.call("from_simnibs", message, timeout=2) is not True:
            raise RuntimeError("Relay rejected live field")

    client.connect(relay, auth=auth, transports=["websocket"])
    print(f"Live worker ready: {mesh_id}", flush=True)
    model = previous = None
    visible = False
    try:
        while True:
            with ready:
                ready.wait_for(lambda: stopped or motion.latest is not previous, timeout=MAX_GAP)
                if stopped:
                    return
                pose = motion.latest
            if pose is None or pose is previous or not pose.accepts(pose, monotonic()):
                previous = pose
                if visible:
                    send("Clear")
                    visible = False
                continue
            previous = pose
            field = None
            if (model is not None and pose.mode == "stable"
                    and max(difference(model.frame, pose.matrix)) > 0.3):
                model = None
            if model is not None and pose.mode in ("slow", "stable"):
                field = model.estimate(pose.matrix)
            method = "local6d" if field is not None else "fem"
            if field is None:
                field = solver.solve(pose.matrix[None])
            if not np.isfinite(field).all():
                send("Clear")
                raise ValueError("Nonfinite cortical field")
            values = field.astype("<f4", copy=False).tobytes()
            with ready:
                latest = motion.latest
            if latest is None or not latest.accepts(pose, monotonic()):
                if visible:
                    send("Clear")
                    visible = False
                continue
            send("Field", timestamp=pose.timestamp, method=method, didt=solver.didt, values=values)
            visible = True
            if method == "fem" and pose.mode == latest.mode == "stable":
                if model is None:
                    model = LocalField(pose.matrix, field)
                if model.slopes is None:
                    model.advance(solver.solve)
    finally:
        client.disconnect()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mesh")
    parser.add_argument("coil")
    parser.add_argument("projection")
    parser.add_argument("relay", help="Relay URL including port")
    parser.add_argument("--didt", type=float, required=True, help="Current slope in A/s")
    args = parser.parse_args()
    data = load_projection(args.projection, args.mesh)
    if (len(data["ptr"]) - 1) * 4 > 1_000_000:
        parser.error("Cortical frame exceeds the relay binary packet limit")
    auth = dict(role="simnibs", session=os.getenv("SIMNIBS_SESSION", "live"),
                token=os.getenv("SIMNIBS_RELAY_TOKEN", ""))
    coil = Coil.load(args.coil)
    with Subject.from_mesh(args.mesh) as subject:
        solver = CorticalSolver(subject, coil, data, args.didt)
        serve(socketio.Client(reconnection=False), solver, data, args.relay, auth)


if __name__ == "__main__":
    main()
