"""HA Core 2026.12.3 client compatibility against a loopback service with a test engine."""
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
from test_service import RecordingEngine
from server import Server
from custom_components.gigaedge.client import request
from custom_components.gigaedge.config_flow import GigaEdgeFlow
from custom_components.gigaedge.conversation import GigaEdgeAgent
from homeassistant.components import conversation
from homeassistant.components.wyoming.data import WyomingService
from homeassistant.components.wyoming.stt import WyomingSttProvider
from homeassistant.components.wyoming.tts import WyomingTtsProvider
from homeassistant.const import Platform
from homeassistant.core import Context, HomeAssistant


async def run():
    service = Server(RecordingEngine(), "test-pair")
    listener = await asyncio.start_server(service.serve, "127.0.0.1", 0)
    async with listener:
        port = listener.sockets[0].getsockname()[1]
        settings = {"host": "127.0.0.1", "port": port, "agent_key": "test-pair"}
        config = SimpleNamespace(entry_id="local-test", data=settings)
        wyoming = await WyomingService.create(settings["host"], port)
        assert set(wyoming.platforms) == {Platform.STT, Platform.TTS}
        async def chunks():
            yield bytes(1600)
        stt = WyomingSttProvider(config, wyoming)
        speech = await stt.async_process_audio_stream(SimpleNamespace(language="ru"), chunks())
        assert speech.text == "лампа", speech
        tts = WyomingTtsProvider(config, None, wyoming)
        kind, data = await tts.async_get_tts_audio("Да", "ru", {"voice": "voice_1"})
        assert kind == "wav"
        with wave.open(io.BytesIO(data)) as wav:
            assert wav.getframerate() == 24000 and wav.getnframes() == 3000
        with tempfile.TemporaryDirectory() as work:
            hass = HomeAssistant(work)
            flow = GigaEdgeFlow()
            flow.hass = hass
            form = await flow.async_step_user()
            assert form["data_schema"](settings) == settings
            await request(settings)
            agent = GigaEdgeAgent(config)
            user = conversation.ConversationInput("лампа", Context(), None, None, None, "ru", "conversation.gigaedge")
            log = conversation.ChatLog(hass, "local-test")
            result = await agent._async_handle_message(user, log)
            assert result.response.speech["plain"]["speech"] == "Готово"
            assert log.content[-1].content == "Готово"
            config.data = {**settings, "agent_key": "invalid"}
            result = await agent._async_handle_message(user, log)
            assert result.response.as_dict()["response_type"] == "error"
        print("HA Core: обнаружение STT/TTS, поток PCM, WAV, форма, ответ агента и отказ ключа прошли")


if __name__ == "__main__":
    asyncio.run(run())
