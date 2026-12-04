#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
import threading
from collections import deque
from queue import Empty, Queue
from typing import Optional

import socketio

logging.getLogger("socketio").setLevel(logging.WARNING)
logging.getLogger("engineio").setLevel(logging.WARNING)

log = logging.getLogger(__name__)


class SocketClient:
    """
    Thread-safe Socket.IO client for the SimNIBS processing server.

    Parameters
    ----------
    remote_host:
        URL of the relay server, e.g. ``"http://127.0.0.1:5000"``.
    """

    def __init__(self, remote_host: str, *, token: Optional[str] = None, session: str = "default"):
        self._remote_host = remote_host
        self._auth = {"role": "simnibs", "session": session, "token": token}
        self._buffer: Queue = Queue()
        # shortcut: completions live in memory, persist them if restart recovery is needed.
        self._pending = deque()
        self._emit_lock = threading.Lock()
        self._connected = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sio: Optional[socketio.Client] = None

    def connect(self) -> None:
        """Start the background thread and begin connecting to the relay."""
        if self._thread and self._thread.is_alive():
            log.warning("SocketClient: already running")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="SimNIBS-SocketClient",
        )
        self._thread.start()
        log.info("SocketClient: background thread started")

    def disconnect(self) -> None:
        """Stop the background thread and close the connection."""
        self._flush_pending()
        if self._pending:
            log.warning("Shutting down with %d unacknowledged completion messages", len(self._pending))
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def emit(self, topic: str, data: dict, *, retry: bool = False) -> bool:
        """
        Send a message to InVesalius via the relay.

        The message is wrapped in the InVesalius pubsub envelope
        ``{"topic": topic, "data": data}`` and emitted on ``from_simnibs``.

        Parameters
        ----------
        topic:
            InVesalius pubsub topic string, e.g. ``"Charm done"``.
        data:
            Payload dict, e.g. ``{"m2m_dir": "/data/m2m_ernie"}``.

        Returns
        -------
        bool
            True if sent, or queued for acknowledged delivery when retry=True.
        """
        message = {"topic": topic, "data": data}
        with self._emit_lock:
            if retry:
                self._pending.append(message)
                return True
            if not self._sio or not self._connected:
                return False
            try:
                self._sio.emit("from_simnibs", message)
                return True
            except Exception as exc:
                log.error("SocketClient: emit failed for '%s': %s", topic, exc)
                return False

    def _flush_pending(self) -> None:
        with self._emit_lock:
            while self._pending and self._sio and self._connected:
                try:
                    accepted = self._sio.call("from_simnibs", self._pending[0], timeout=5)
                    if accepted is not True:
                        log.warning("Relay did not accept the completion message; will retry")
                        return
                except Exception as exc:
                    log.warning("Completion delivery failed; will retry: %s", exc)
                    return
                self._pending.popleft()

    def get_buffer(self) -> list[dict]:
        """
        Drain and return all buffered messages received since the last call.

        Each message is the raw dict received on ``to_simnibs``, expected to
        have the shape ``{"topic": str, "data": dict}``.

        Returns
        -------
        list[dict]
            May be empty if no messages have arrived.
        """
        messages = []
        while True:
            try:
                messages.append(self._buffer.get_nowait())
            except Empty:
                break
        return messages

    def clear_buffer(self) -> None:
        """Discard all buffered messages."""
        while True:
            try:
                self._buffer.get_nowait()
            except Empty:
                break

    @property
    def is_connected(self) -> bool:
        return self._connected

    def _run(self) -> None:
        self._sio = socketio.Client(
            logger=False,
            engineio_logger=False,
            reconnection=False,
        )

        @self._sio.event
        def connect():
            self._connected = True
            log.info("SocketClient: connected to %s", self._remote_host)

        @self._sio.event
        def disconnect(reason=None):
            self._connected = False
            log.warning("SocketClient: disconnected (will retry)")

        @self._sio.event
        def connect_error(data):
            self._connected = False
            log.warning("SocketClient: connection error: %s", data)

        @self._sio.on("to_simnibs")
        def on_to_simnibs(msg):
            """
            Receives messages forwarded by the relay from InVesalius.
            Expected shape: {"topic": str, "data": dict}
            """
            if isinstance(msg, dict) and "topic" in msg:
                self._buffer.put(msg)
            else:
                log.warning("SocketClient: unexpected message shape: %s", msg)

        while not self._stop_event.is_set():
            try:
                if not self._sio.connected:
                    log.info("SocketClient: connecting to %s…", self._remote_host)
                    self._sio.connect(
                        self._remote_host,
                        auth=self._auth,
                        wait_timeout=5,
                        transports=["websocket", "polling"],
                    )
                while self._sio.connected and not self._stop_event.is_set():
                    self._flush_pending()
                    self._stop_event.wait(0.5)
            except Exception as exc:
                if not self._stop_event.is_set():
                    log.warning("SocketClient: %s — retrying in 2 s", exc)
                    self._stop_event.wait(2)

        if self._sio and self._sio.connected:
            self._sio.disconnect()
        log.info("SocketClient: stopped")
