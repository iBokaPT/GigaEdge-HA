import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

from wyoming.event import Event, async_read_event, async_write_event

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "addon/service"))
from engine import Engine, secret
from server import Server


class RecordingEngine:
    options = {"voice": "male"}
    def __init__(self):
        self.calls = []

    async def run(self, stage, data, voice):
        self.calls.append((stage, data, voice))
        return {"asr": "лампа".encode(), "tts": bytes(6000),
                "function_calling": "Готово".encode()}[stage]


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = RecordingEngine()
        self.server = await asyncio.start_server(Server(self.engine, "pair").serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    async def exchange(self, events):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            for event in events:
                await async_write_event(event, writer)
            result = []
            while True:
                event = await asyncio.wait_for(async_read_event(reader), 3)
                result.append(event)
                if event.type not in ("audio-start", "audio-chunk"):
                    return result
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_describe(self):
        data = (await self.exchange([Event("describe")]))[0].data
        self.assertEqual(["ru"], data["asr"][0]["models"][0]["languages"])
        self.assertEqual(["voice_2", "voice_1"], [x["name"] for x in data["tts"][0]["voices"]])

    async def test_transcribe(self):
        fmt = dict(rate=16000, channels=1, width=2)
        result = await self.exchange([Event("transcribe"), Event("audio-start", fmt),
                                      Event("audio-chunk", fmt, bytes(1600)), Event("audio-stop")])
        self.assertEqual("лампа", result[0].data["text"])
        self.assertEqual([("asr", bytes(1600), "voice_2")], self.engine.calls)

    async def test_tts(self):
        result = await self.exchange([Event("synthesize", {"text": "Да", "voice": {"name": "voice_1"}})])
        self.assertEqual(["audio-start", "audio-chunk", "audio-chunk", "audio-stop"], [x.type for x in result])
        self.assertEqual(24000, result[0].data["rate"])
        self.assertEqual("voice_1", self.engine.calls[0][2])

    async def test_auth_then_next_connection(self):
        event = Event("gigaedge-command", {"text": "свет", "key": "other"})
        self.assertEqual("error", (await self.exchange([event]))[0].type)
        self.assertFalse(self.engine.calls)
        event.data["key"] = "pair"
        self.assertEqual("Готово", (await self.exchange([event]))[0].data["text"])
        self.assertEqual(1, len(self.engine.calls))

    async def test_unsupported_format(self):
        result = await self.exchange([Event("transcribe"), Event("audio-start", dict(rate=44100, width=2, channels=1))])
        self.assertEqual("error", result[0].type)
        self.assertFalse(self.engine.calls)

    async def test_invalid_framing(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(b'{"type":"audio-chunk","payload_length":1000000000}\n')
        await writer.drain()
        self.assertEqual("error", (await asyncio.wait_for(async_read_event(reader), 1)).type)
        writer.close()
        await writer.wait_closed()

    async def test_single_worker(self):
        engine = Engine(None, None, None, {})
        async with engine.lock:
            with self.assertRaisesRegex(ValueError, "занят"):
                await engine.run("asr", b"", "voice_1")


class SecretTests(unittest.TestCase):
    def test_private_regular_file_only(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "mcp_token"
            path.write_text("test-only\n")
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                secret(path)
            path.chmod(0o600)
            self.assertEqual("test-only", secret(path))
            link = path.with_name("link")
            link.symlink_to(path)
            with self.assertRaises(OSError):
                secret(link)


async def serve_test_engine():
    service = Server(RecordingEngine(), "test-pair")
    listener = await asyncio.start_server(service.serve, "127.0.0.1", 0)
    async with listener:
        print(listener.sockets[0].getsockname()[1], flush=True)
        await listener.serve_forever()


if __name__ == "__main__":
    if sys.argv[1:] == ["--serve"]:
        asyncio.run(serve_test_engine())
    else:
        unittest.main()
