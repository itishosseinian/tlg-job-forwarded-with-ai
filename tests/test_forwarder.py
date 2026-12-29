import asyncio
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from telethon import TelegramClient, events, types
from telethon.sessions import MemorySession
from telethon.tl.types import InputPeerChannel


def message(text="Python developer", *, outgoing=False, media=None):
    msg = types.Message(id=32, peer_id=types.PeerChannel(42), message=text,
                        out=outgoing, media=media)
    event = events.NewMessage.Event(msg)
    event.get_chat = AsyncMock(return_value=SimpleNamespace(title="Jobs", username="jobs"))
    event.get_sender = AsyncMock(return_value=None)
    event._set_client(TelegramClient(MemorySession(), 1, "test"))
    return event


class ForwardingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.chat = {"prompt_id": "1", "receiver": "me"}
        self.settings = {
            "system": {"enabled": True},
            "chats": {"@jobs": self.chat},
            "prompts": {"1": {"text": "Python jobs"}},
        }
        self.client = Mock(send_message=AsyncMock(), send_file=AsyncMock())
        self.client.on.return_value = lambda callback: setattr(self, "handle", callback)
        # No Telegram sessions, config files, API keys or network required.
        with patch.dict(sys.modules, {
            "clients": SimpleNamespace(user_client=self.client, bot_client=Mock()),
            "config": SimpleNamespace(OPENAI_API_KEY="test", MODEL="test"),
            "db": SimpleNamespace(read=self.settings.get),
            "openai": SimpleNamespace(AsyncOpenAI=Mock()),
        }):
            import forwarder
            from bot import config
            self.forwarder = forwarder
            self.config = config
            forwarder.register()
        self.classify = AsyncMock(return_value=True)
        self.enterContext(patch.object(forwarder, "_classify", self.classify))
        # The production handler logs errors. Make sure a swallowed exception
        # can't turn a negative assertion into a false positive.
        self.log = self.enterContext(patch("builtins.print"))

    def tearDown(self):
        for call in self.log.call_args_list:
            self.assertNotIn("error]", str(call))

    async def test_own_delivery_is_not_classified_again(self):
        self.chat["receiver"] = "@jobs"
        await self.handle(message())
        sent = self.client.send_message.await_args.args[1]
        await self.handle(message(sent, outgoing=True))
        self.assertEqual(self.classify.await_count, 1)
        self.client.send_message.assert_awaited_once()

    async def test_media_caption_is_not_reprocessed(self):
        await self.handle(message(media=object()))
        caption = self.client.send_file.await_args.kwargs["caption"]
        await self.handle(message(caption, outgoing=True, media=object()))
        self.assertEqual(self.classify.await_count, 1)
        self.client.send_file.assert_awaited_once()

    async def test_normal_outgoing_and_incoming_messages_still_work(self):
        await self.handle(message("📌 From: Python developer", outgoing=True))
        await self.handle(message(self.client.send_message.await_args.args[1]))
        self.assertEqual(self.client.send_message.await_count, 2)

    async def test_switch_off_during_classification(self):
        def disable(*args):
            self.settings["system"]["enabled"] = False
            return True

        self.classify.side_effect = disable
        await self.handle(message())
        self.classify.assert_awaited_once()
        self.client.send_message.assert_not_awaited()

    async def test_switch_off_with_a_backlog(self):
        busy, resume = asyncio.Event(), asyncio.Event()

        async def classify(*args):
            if self.classify.await_count == 5:
                busy.set()
            await resume.wait()
            return True

        self.classify.side_effect = classify
        batch = asyncio.gather(*(self.handle(message(str(i))) for i in range(25)))
        try:
            await asyncio.wait_for(busy.wait(), timeout=3)
            self.settings["system"]["enabled"] = False
        finally:
            resume.set()
            await batch
        self.assertEqual((self.classify.await_count, self.client.send_message.await_count),
                         (5, 0))

    async def test_receiver_changed_during_sender_lookup(self):
        event = message(media=object())
        event.get_sender.side_effect = lambda: self.chat.update(receiver="@other")
        await self.handle(event)
        self.client.send_file.assert_not_awaited()

    async def test_rule_edited_while_queued(self):
        gate = asyncio.Semaphore(0)
        with patch.object(self.forwarder, "_sem", gate):
            task = asyncio.create_task(self.handle(message()))
            await asyncio.sleep(0)
            self.settings["prompts"]["1"]["text"] = "Design jobs"
            gate.release()
            await task
        self.classify.assert_not_awaited()
        self.client.send_message.assert_not_awaited()

    async def test_disable_before_media_fallback(self):
        def fail(*args, **kwargs):
            self.chat["enabled"] = False
            raise ValueError("media unavailable")
        self.client.send_file.side_effect = fail
        await self.handle(message(media=object()))
        self.client.send_file.assert_awaited_once()
        self.client.send_message.assert_not_awaited()

    async def test_media_fallback_when_still_enabled(self):
        self.client.send_file.side_effect = ValueError("media unavailable")
        await self.handle(message(media=object()))
        self.client.send_message.assert_awaited_once()

    async def test_private_channel_receiver_resolves_from_telethon_session(self):
        self.chat["receiver"] = "-1000000000042"
        await self.handle(message())
        target = self.client.send_message.await_args.args[0]
        session = MemorySession()
        session.process_entities([InputPeerChannel(42, 123)])
        self.assertEqual(session.get_input_entity(target), InputPeerChannel(42, 123))

    async def test_legacy_unsigned_ids_still_work(self):
        self.settings["chats"] = {"42": self.chat}
        self.chat["receiver"] = "77"
        await self.handle(message(media=object()))
        self.assertEqual(self.client.send_file.await_args.args[0], 77)

    async def test_picker_retains_channel_id(self):
        async def dialogs():
            yield SimpleNamespace(is_group=False, is_channel=True, name="Jobs",
                                  id=-1000000000042, entity=SimpleNamespace(id=42))
        self.client.iter_dialogs = dialogs
        dialog, = await self.config.load_dialogs(force=True)
        self.assertEqual(self.config._dialog_key(dialog), "-1000000000042")
