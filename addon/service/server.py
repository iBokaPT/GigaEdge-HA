"""Wyoming STT/TTS and an authenticated text endpoint for the HA conversation entity."""
import asyncio
import json
import logging
import os
from pathlib import Path
import secrets
import tempfile

from wyoming.audio import AudioStart, AudioChunk, AudioStop
from wyoming.asr import Transcript
from wyoming.error import Error
from wyoming.event import Event, async_write_event
from wyoming.info import Attribution, AsrModel, AsrProgram, Info, TtsProgram, TtsVoice
from wyoming.ping import Pong

from engine import Engine, prepare_graphs, secret

VOICES = {"female": "voice_1", "male": "voice_2"}
ATTR = Attribution("GigaEdge", "https://github.com/salute-developers/giga-edge-sdk")


def info(default_voice):
    common = dict(attribution=ATTR, installed=True, version="1.0.0")
    voices = [TtsVoice(name=VOICES[gender], description=label, languages=["ru"], **common)
              for gender, label in sorted([("female", "Женский"), ("male", "Мужской")],
                                          key=lambda pair: pair[0] != default_voice)]
    return Info(asr=[AsrProgram(name="gigaam", description="GigaAM v4", models=[
        AsrModel(name="gigaam-v4", description="Русский", languages=["ru"], **common)], **common)],
        tts=[TtsProgram(name="gigaedge", description="Гига Ёж", voices=voices, **common)]).event()


async def read_event(reader):
    line = await reader.readline()
    if not line:
        return None
    header = json.loads(line)
    data = header.get("data", {})
    for key, maximum in (("data_length", 16384), ("payload_length", 65536)):
        size = header.get(key, 0)
        if type(size) is not int or not 0 <= size <= maximum:
            raise ValueError("Некорректный размер сообщения")
    if header.get("data_length"):
        data.update(json.loads(await reader.readexactly(header["data_length"])))
    audio = await reader.readexactly(header.get("payload_length", 0))
    return Event(header["type"], data, audio)


def phrase(data):
    value = data.get("text")
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise ValueError("Ожидается текст длиной от 1 до 1000 символов.")
    return value.encode()


class Server:
    def __init__(self, engine, pairing):
        self.engine = engine
        self.pairing = pairing
        self.clients = 0

    async def serve(self, reader, writer):
        self.clients += 1
        async def send(event):
            await asyncio.wait_for(async_write_event(event, writer), 10)
        try:
            if self.clients > 8:
                return
            voice = VOICES[self.engine.options["voice"]]
            recording = None
            while event := await asyncio.wait_for(read_event(reader), 45):
                if event.type == "describe":
                    await send(info(self.engine.options["voice"]))
                elif event.type == "ping":
                    await send(Pong(text=event.data.get("text")).event())
                elif event.type == "transcribe":
                    recording = bytearray()
                elif event.type in ("audio-start", "audio-chunk"):
                    if recording is None or any(event.data.get(k) != v for k, v in
                                                (("rate", 16000), ("width", 2), ("channels", 1))):
                        raise ValueError("Ожидается поток PCM16, моно, 16000 Гц.")
                    if event.type == "audio-chunk":
                        if len(event.payload) % 2 or len(recording) + len(event.payload) > 960000:
                            raise ValueError("Запись превышает 30 секунд или содержит неполный отсчёт.")
                        recording.extend(event.payload)
                elif event.type == "audio-stop" and recording is not None:
                    text = await self.engine.run("asr", bytes(recording), voice) if recording else b""
                    await send(Transcript(text.decode()).event())
                    return
                elif event.type == "synthesize":
                    requested = (event.data.get("voice") or {}).get("name") or voice
                    if requested not in VOICES.values():
                        raise ValueError("Неизвестный голос")
                    audio = await self.engine.run("tts", phrase(event.data), requested)
                    await send(AudioStart(24000, 2, 1).event())
                    for pos in range(0, len(audio), 4800):
                        await send(AudioChunk(24000, 2, 1, audio[pos:pos+4800]).event())
                    await send(AudioStop().event())
                    return
                elif event.type in ("gigaedge-auth", "gigaedge-command"):
                    key = event.data.get("key")
                    if not isinstance(key, str) or not secrets.compare_digest(key.encode(), self.pairing.encode()):
                        raise ValueError("Неверный ключ агента")
                    if event.type == "gigaedge-auth":
                        await send(Event("gigaedge-ready"))
                    else:
                        answer = await self.engine.run("function_calling", phrase(event.data), voice)
                        await send(Event("gigaedge-answer", {"text": answer.decode()}))
                    return
                else:
                    raise ValueError("Неожиданное событие")
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except (TimeoutError, asyncio.TimeoutError):
            await send(Error("Истекло время ожидания.").event())
        except (ValueError, KeyError, TypeError, OSError, AttributeError) as error:
            message = str(error) if type(error) is ValueError else "Проверьте запрос и файлы конфигурации."
            await send(Error(message).event())
        finally:
            self.clients -= 1
            writer.close()
            await writer.wait_closed()


async def main():
    os.umask(0o077)
    os.nice(10)
    options = json.loads(Path("/data/options.json").read_text())
    try:
        Path("/proc/self/oom_score_adj").write_text("500")
    except OSError as error:
        logging.warning("Ядро не позволило задать приоритет OOM (%s). Контроль памяти включён.", error.errno)
    folder = Path("/config")
    private = Path("/data")
    imported = folder / "mcp_token"
    if imported.exists():
        value = secret(imported)
        with tempfile.NamedTemporaryFile(mode="w", dir=private, delete=False) as handle:
            handle.write(value)
        Path(handle.name).replace(private / "mcp_token")
        imported.unlink()
    pairing = folder / "agent_key"
    if not pairing.exists():
        with pairing.open("x") as stream:
            stream.write(secrets.token_hex(32) + "\n")
    with tempfile.TemporaryDirectory() as work:
        graphs = Path(work)
        prepare_graphs(Path("/opt/models"), graphs, options.get("current_room", ""))
        service = Server(Engine("/opt/bin/gigaedge_worker", graphs, private, options), secret(pairing))
        server = await asyncio.start_server(service.serve, "0.0.0.0", 10350, limit=16384)
        logging.info("Гига Ёж готов принимать соединения на порту 10350")
        try:
            async with server:
                await server.serve_forever()
        finally:
            await service.engine.asr.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
