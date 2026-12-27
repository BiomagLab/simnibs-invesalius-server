#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
  python server.py [host] port

  Default host: 127.0.0.1
  Port:         must match the relay_server.py port (e.g. 5000)

InVesalius must be started with:
  python app.py --remote-host http://localhost:5000
"""

import argparse
import logging
import os
import time

from src.simnibs_server.core.socket_client import SocketClient
from src.simnibs_server.core.message_emit import MessageEmit
from src.simnibs_server.core.message_handler import MessageHandler

log = logging.getLogger("simnibs-server")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Run the SimNIBS worker.")
    parser.add_argument("host", nargs="?", default="127.0.0.1")
    parser.add_argument("port", type=int)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    relay_url = f"http://{args.host}:{args.port}"
    socket_client = SocketClient(
        relay_url,
        token=os.environ.get("SIMNIBS_RELAY_TOKEN"),
        session=os.environ.get("SIMNIBS_SESSION", "default"),
    )
    message_emit = MessageEmit(socket_client)
    message_handler = MessageHandler(socket_client, message_emit)
    log.info("Connecting to relay at %s", relay_url)
    socket_client.connect()

    try:
        while True:
            message_handler.process_messages()
            time.sleep(0.05)
    except KeyboardInterrupt:
        log.info("Shutting down.")
    finally:
        try:
            message_handler.wait()
        finally:
            socket_client.disconnect()


if __name__ == "__main__":
    main()
