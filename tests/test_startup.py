import asyncio
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from telethon import TelegramClient
from telethon.sessions import MemorySession


class StartupTests(unittest.TestCase):
    def test_clients_are_created_inside_the_running_loop(self):
        created = []

        def client(name, api_id, api_hash):
            # Use the real Telethon constructor without touching any session files.
            instance = TelegramClient(MemorySession(), api_id, api_hash)
            instance.start = AsyncMock()
            instance.get_me = AsyncMock(return_value=SimpleNamespace(
                id=1, first_name="Test", username="test"))
            instance.run_until_disconnected = AsyncMock()
            created.append(instance)
            return instance

        config = SimpleNamespace(API_ID=1, API_HASH="test", PHONE="test", BOT_TOKEN="test")
        with patch.dict(sys.modules, {"config": config, "bot": Mock(), "forwarder": Mock()}), \
                patch("telethon.TelegramClient", side_effect=client), patch("builtins.print"):
            import main
            self.assertEqual(created, [])
            asyncio.run(main.main())
        self.assertEqual(len(created), 2)
        for instance in created:
            instance.start.assert_awaited_once()
            instance.run_until_disconnected.assert_awaited_once()
