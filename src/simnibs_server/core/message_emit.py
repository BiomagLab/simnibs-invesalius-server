#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.simnibs_server.core.socket_client import SocketClient

log = logging.getLogger(__name__)


class MessageEmit:
    """Sends typed messages back to InVesalius via the relay."""

    def __init__(self, socket_client: "SocketClient", request_id: str | None = None) -> None:
        self._client = socket_client
        self.request_id = request_id

    def for_request(self, request_id):
        return MessageEmit(self._client, request_id)

    def _send(self, topic, data, retry=False):
        if self.request_id is not None:
            data["request_id"] = self.request_id
        self._client.emit(topic, data, retry=retry)

    def progress(self, message: str, percent: int) -> None:
        self._send("SimNIBS progress", {"message": message, "percent": percent})

    def charm_done(self, m2m_dir: str) -> None:
        self._send("Charm done", {"m2m_dir": m2m_dir}, retry=True)

    def simulation_done(self, result_msh: str) -> None:
        self._send("SimNIBS efield loaded", {"result_msh": result_msh}, retry=True)

    def error(self, message: str) -> None:
        log.error(message)
        self._send("SimNIBS error", {"message": message}, retry=True)

    def open_nifti(self, filepath: str) -> None:
        topic = "Open other files" if self.request_id is None else "SimNIBS open nifti"
        self._send(topic, {"filepath": filepath}, retry=True)
