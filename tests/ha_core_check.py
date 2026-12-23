"""Exercise HA Core clients on loopback with either the test engine or the real SDK."""
import argparse
import asyncio
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "addon/service"))
from custom_components.gigaedge.client import request
from custom_components.gigaedge.config_flow import GigaEdgeFlow
from custom_components.gigaedge.conversation import GigaEdgeAgent
from homeassistant.components import conversation
from homeassistant.components.wyoming.data import WyomingService
from homeassistant.components.wyoming.stt import WyomingSttProvider
from homeassistant.components.wyoming.tts import WyomingTtsProvider
from homeassistant.const import Platform
from homeassistant.core import Context, HomeAssistant


async def run(args):
    server = None
    port = args.virtual_port
    try:
        if not port:
            server = await asyncio.create_subprocess_exec(
                ROOT / ".local/tools/bin/python", ROOT / "tests/test_service.py", "--serve",
                stdout=asyncio.subprocess.PIPE)
            port = int(await asyncio.wait_for(server.stdout.readline(), 10))
        settings = {"host": "127.0.0.1", "port": port, "agent_key": "test-only" if args.wav else "test-pair"}
        config = SimpleNamespace(entry_id="local-test", data=settings)
        wyoming = await WyomingService.create(settings["host"], port)
        assert set(wyoming.platforms) == {Platform.STT, Platform.TTS}
        async def chunks():
            if args.wav:
                with wave.open(str(args.wav)) as recording:
                    while data := recording.readframes(800):
                        yield data
            else:
                yield bytes(1600)
        stt = WyomingSttProvider(config, wyoming)
        speech = await stt.async_process_audio_stream(SimpleNamespace(language="ru"), chunks())
        assert ("кухне" in speech.text if args.wav else speech.text == "лампа"), speech
        tts = WyomingTtsProvider(config, None, wyoming)
        with tempfile.TemporaryDirectory() as work:
            hass = HomeAssistant(work)
            flow = GigaEdgeFlow()
            flow.hass = hass
            form = await flow.async_step_user()
            assert form["data_schema"](settings) == settings
            await request(settings)
            agent = GigaEdgeAgent(config)
            user = conversation.ConversationInput(speech.text, Context(), None, None, None, "ru", "conversation.gigaedge")
            log = conversation.ChatLog(hass, "local-test")
            result = await agent._async_handle_message(user, log)
            answer = result.response.speech["plain"]["speech"]
            assert answer and log.content[-1].content == answer
            if not args.wav:
                assert answer == "Готово"
            kind, data = await tts.async_get_tts_audio(answer, "ru", {"voice": "voice_1"})
            assert kind == "wav"
            with wave.open(io.BytesIO(data)) as wav:
                assert wav.getframerate() == 24000
                assert any(wav.readframes(wav.getnframes())) if args.wav else wav.getnframes() == 3000
            config.data = {**settings, "agent_key": "invalid"}
            result = await agent._async_handle_message(user, log)
            assert result.response.as_dict()["response_type"] == "error"
        print("HA Core: обнаружение STT/TTS, поток PCM, WAV, форма, ответ агента и отказ ключа прошли")

    finally:
        if server:
            server.terminate()
            await server.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--virtual-port", type=int)
    parser.add_argument("--wav", type=Path)
    args = parser.parse_args()
    if bool(args.virtual_port) != bool(args.wav):
        parser.error("--virtual-port and --wav must be used together")
    asyncio.run(run(args))
