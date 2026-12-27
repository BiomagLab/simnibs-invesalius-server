import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

import socketio

import relay_server


class LiveRelayTest(unittest.IsolatedAsyncioTestCase):
    async def test_renderer_ack_controls_delivery(self):
        client = Mock()
        client.get_session = AsyncMock(return_value={"role": "simnibs", "session": "live"})
        client.manager.get_participants.return_value = [("viewer", "transport")]
        client.disconnect = AsyncMock()
        rendered = asyncio.Event()

        async def acknowledge(*args, **kwargs):
            return await rendered.wait()

        client.call = AsyncMock(side_effect=acknowledge)
        message = {"topic": "Live E-field: Field", "data": {"values": b"data"}}
        with patch.object(relay_server, "sio", client):
            task = asyncio.create_task(relay_server.from_simnibs("worker", message))
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            rendered.set()
            self.assertTrue(await task)
            client.call.assert_awaited_once_with("to_neuronavigation", message, to="viewer", timeout=1)
            client.call.side_effect = socketio.exceptions.TimeoutError
            self.assertFalse(await relay_server.from_simnibs("worker", message))
            client.disconnect.assert_awaited_once_with("viewer")
            client.manager.get_participants.return_value = []
            self.assertFalse(await relay_server.from_simnibs("worker", message))
            client.emit.assert_not_called()
