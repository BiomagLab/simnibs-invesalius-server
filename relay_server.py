#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import hmac
import ipaddress
import os
import re
from collections import OrderedDict
from urllib.parse import parse_qs

import socketio
import uvicorn

sio = socketio.AsyncServer(
    async_mode="asgi",
    max_http_buffer_size=1_000_000,
    always_connect=True,
)
app = socketio.ASGIApp(sio)
_TOKEN = os.environ.get("SIMNIBS_RELAY_TOKEN", "")
_workers: dict[str, str] = {}
# shortcut: keep the latest completion for 128 sessions in memory, persist for restart recovery.
_results = OrderedDict()


async def _forward(sid, msg, role, event, destination):
    session = await sio.get_session(sid)
    if session.get("role") != role:
        return False
    if (not isinstance(msg, dict) or not isinstance(msg.get("topic"), str)
            or not isinstance(msg.get("data", {}), dict)):
        return False
    if role == "simnibs":
        key = session["session"]
        if msg["topic"] == "Live E-field: Field":
            # One renderer per live session. Its acknowledgement releases the next frame.
            peers = list(sio.manager.get_participants("/", f"{key}:{destination}"))
            if len(peers) != 1:
                return False
            renderer, _ = peers[0]
            try:
                return await sio.call(event, msg, to=renderer, timeout=1) is True
            except socketio.exceptions.TimeoutError:
                await sio.disconnect(renderer)
                return False
        if msg["topic"] in ("Charm done", "SimNIBS efield loaded", "SimNIBS error"):
            _results[key] = [msg]
        elif (msg["topic"] in ("Open other files", "SimNIBS open nifti") and key in _results
              and _results[key][0]["topic"] == "Charm done"
              and msg.get("data", {}).get("request_id")
              == _results[key][0].get("data", {}).get("request_id")):
            _results[key] = _results[key][:1] + [msg]
        if key in _results:
            _results.move_to_end(key)
            if len(_results) > 128:
                _results.popitem(last=False)
    await sio.emit(event, msg, room=f"{session['session']}:{destination}", skip_sid=sid)
    return True


@sio.event
async def from_neuronavigation(sid, msg):
    return await _forward(sid, msg, "neuronavigation", "to_simnibs", "simnibs")


@sio.event
async def from_simnibs(sid, msg):
    return await _forward(sid, msg, "simnibs", "to_neuronavigation", "neuronavigation")


@sio.event
async def from_robot(sid, msg):
    return await _forward(sid, msg, "neuronavigation", "to_neuronavigation", "neuronavigation")


@sio.event
async def connect(sid, environ, auth=None):
    if auth is None:
        auth = {}
    if not isinstance(auth, dict):
        return False
    query = parse_qs(environ.get("QUERY_STRING", ""))
    if any(len(values) != 1 for values in query.values()):
        return False
    token = auth.get("token", query.get("token", [""])[0])
    if _TOKEN:
        if not isinstance(token, str) or not hmac.compare_digest(token.encode(), _TOKEN.encode()):
            return False
    else:
        try:
            if not ipaddress.ip_address(environ.get("REMOTE_ADDR", "")).is_loopback:
                return False
        except ValueError:
            return False
    session = auth.get("session", query.get("session", ["default"])[0])
    role = auth.get("role", "neuronavigation")
    if not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", session):
        return False
    if role not in ("simnibs", "neuronavigation"):
        return False
    if role == "simnibs":
        if session in _workers:
            return False
        _workers[session] = sid
    try:
        await sio.save_session(sid, {"role": role, "session": session})
        await sio.enter_room(sid, f"{session}:{role}")
        if role == "neuronavigation":
            for message in _results.get(session, []):
                await sio.emit("to_neuronavigation", message, to=sid)
    except Exception:
        if _workers.get(session) == sid:
            del _workers[session]
        raise
    print(f"[relay] client connected: {sid} ({session}, {role})")


@sio.event
async def disconnect(sid, reason=None):
    for session, worker_sid in list(_workers.items()):
        if worker_sid == sid:
            del _workers[session]
    print(f"[relay] client disconnected: {sid}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Run the Socket.IO relay.")
    parser.add_argument("host", nargs="?", default="127.0.0.1")
    parser.add_argument("port", type=int)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if args.host not in ("127.0.0.1", "::1", "localhost") and not _TOKEN:
        parser.error("set SIMNIBS_RELAY_TOKEN before binding to a network interface")
    print(f"[relay] starting on {args.host}:{args.port}")
    uvicorn.run(
        app, host=args.host, port=args.port, loop="asyncio",
        log_level="warning", access_log=False,
    )


if __name__ == "__main__":
    main()
