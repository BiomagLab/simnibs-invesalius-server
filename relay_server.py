#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse

import socketio
import uvicorn

sio = socketio.AsyncServer(
    async_mode="asgi",
    max_http_buffer_size=500_000_000,
    cors_allowed_origins="*",
)
app = socketio.ASGIApp(sio)


@sio.event
async def from_neuronavigation(sid, msg):
    await sio.emit("to_simnibs", msg, skip_sid=sid)


@sio.event
async def from_simnibs(sid, msg):
    await sio.emit("to_neuronavigation", msg, skip_sid=sid)


@sio.event
async def from_robot(sid, msg):
    await sio.emit("to_neuronavigation", msg, skip_sid=sid)


@sio.event
async def connect(sid, environ):
    print(f"[relay] client connected: {sid}")


@sio.event
async def disconnect(sid):
    print(f"[relay] client disconnected: {sid}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Run the Socket.IO relay.")
    parser.add_argument("host", nargs="?", default="127.0.0.1")
    parser.add_argument("port", type=int)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    print(f"[relay] starting on {args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, loop="asyncio")


if __name__ == "__main__":
    main()
