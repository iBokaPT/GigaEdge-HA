"""Measure isolated SDK stages and check their effects in the official virtual house."""
import argparse
from contextlib import AsyncExitStack
from array import array
import asyncio
import json
import logging
import math
from pathlib import Path
import statistics
import sys
import tempfile
import threading
import time
import wave
from http.server import ThreadingHTTPServer

from demo_test import ROOT, EXAMPLE, house

sys.path.insert(0, str(ROOT / "addon/service"))
from engine import Engine, prepare_graphs
from server import Server
from wyoming.event import Event, async_read_event, async_write_event


async def exchange(port, events, timeout):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        for event in events:
            await async_write_event(event, writer)
        audio = bytearray()
        while True:
            result = await asyncio.wait_for(async_read_event(reader), timeout)
            if result is None:
                raise RuntimeError("Обрыв соединения")
            if result.type == "error":
                raise ValueError(result.data["text"])
            if result.type == "audio-start":
                if result.data["rate"] != 24000:
                    raise RuntimeError("Неожиданная частота TTS")
            elif result.type == "audio-chunk":
                audio.extend(result.payload)
            elif result.type == "audio-stop":
                return bytes(audio)
            else:
                return result.data["text"]
    finally:
        writer.close()
        await writer.wait_closed()

async def run(args):
    pcm = None
    if args.wav:
        with wave.open(str(args.wav)) as wav:
            if (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) != (16000, 2, 1):
                raise ValueError("Expected 16 kHz, PCM16 mono")
            pcm = wav.readframes(wav.getnframes())
    simulation = house.Handler.house = house.House(EXAMPLE / "virtual_house/houses", "lake_house")
    with ThreadingHTTPServer(("127.0.0.1", 0), house.Handler) as server, tempfile.TemporaryDirectory() as work:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        path = Path(work)
        options = dict(mcp_url=f"http://127.0.0.1:{server.server_port}/api/mcp/assist", diagnostics=True)
        prepare_graphs(args.models, path, "Кухня")
        token = path / "mcp_token"
        token.write_text("virtual-house")
        token.chmod(0o600)
        engine = Engine(args.binary.resolve(), path, path, options, stage_timeout=args.stage_timeout)
        options["voice"] = "male"
        service = Server(engine, "test-only")
        listener = await asyncio.start_server(service.serve, "127.0.0.1", 0)
        port = listener.sockets[0].getsockname()[1]
        timings = {}

        async def request(events):
            return await exchange(port, events, args.stage_timeout + 10)

        async def measured(stage, events):
            start = time.monotonic()
            result = await request(events)
            timings.setdefault(stage, []).append(round((time.monotonic()-start)*1000))
            return result

        async with listener, AsyncExitStack() as cleanup:
            cleanup.push_async_callback(engine.asr.close)
            if args.ha_python:
                test = await asyncio.create_subprocess_exec(args.ha_python, ROOT / "tests/ha_core_check.py",
                                                           "--virtual-port", str(port), "--wav", str(args.wav))
                if await test.wait() or "state: 'off'" not in simulation.call(
                    house.READ_TOOL, {"name": "Свет на кухне"})["result"]:
                    raise RuntimeError("Конвейер клиентов HA Core не выключил виртуальную лампу")
            if pcm is None:
                # The container test needs no microphone or external speech fixture.
                spoken = await request([Event("synthesize", {
                    "text": "Выключи свет на кухне.", "voice": {"name": "voice_1"}})])
                source = array("h", spoken)
                # 24 kHz to 16 kHz with linear interpolation at half-sample positions.
                mono = array("h")
                for i in range(0, len(source) - 2, 3):
                    mono.extend((source[i], (source[i+1] + source[i+2]) // 2))
                pcm = mono.tobytes()
            if args.reconnect:
                healthy = options["mcp_url"]
                options["mcp_url"] = healthy + "/unavailable"
                try:
                    await request([Event("gigaedge-command", {"key": "test-only", "text": "выключи свет"})])
                except ValueError:
                    print("Недоступный MCP вернул ошибку", flush=True)
                else:
                    raise RuntimeError("Ожидалась ошибка MCP")
                finally:
                    options["mcp_url"] = healthy
            if args.check_room:
                simulation.switch("lake_house")
                def lights():
                    return {(d["room"], d["name"]): next(p["value"] for p in d["parameters"] if p["name"] == "on_off")
                            for d in simulation.scene()["devices"] if d["domain"] == "light"}
                before = lights()
                answer = await request([Event("gigaedge-command", {"key": "test-only", "text": "Выключи свет."})])
                after = lights()
                changed = [key for key, initial in before.items() if after[key] != initial]
                if ("Кухня", "Свет на кухне") not in changed or any(room != "Кухня" for room, _ in changed):
                    raise RuntimeError(f"Ошибка выбора комнаты: {answer!r}, изменённые лампы: {changed}")
                print("Команда без названия комнаты:", answer, changed, flush=True)
            fmt = dict(rate=16000, width=2, channels=1)
            started = time.monotonic()
            for index in range(args.repeat):
                simulation.switch("lake_house")
                voice = ["voice_1", "voice_2"][index % 2]
                frames = [Event("transcribe"), Event("audio-start", fmt)]
                frames.extend(Event("audio-chunk", fmt, pcm[pos:pos+1600]) for pos in range(0, len(pcm), 1600))
                frames.append(Event("audio-stop"))
                text = await measured("asr", frames)
                answer = await measured("function_calling", [Event("gigaedge-command", {"key": "test-only", "text": text})])
                state = simulation.call(house.READ_TOOL, {"name": "Свет на кухне"})["result"]
                if "state: 'off'" not in state:
                    raise RuntimeError(f"Лампа не отреагировала: {text} / {answer}")
                audio = await measured("tts", [Event("synthesize", {"text": answer, "voice": {"name": voice}})])
                if not any(audio) or len(audio) % 2:
                    raise RuntimeError("Пустой ответ TTS")
                print(json.dumps({"turn": index+1, "request": text, "answer": answer,
                                  "voice": voice, "audio_s": round(len(audio)/48000, 2),
                                  "stage_ms": {k: v[-1] for k, v in timings.items()}}, ensure_ascii=False), flush=True)
        print(json.dumps({"turns": args.repeat, "elapsed_s": round(time.monotonic()-started, 2),
                          "input_audio_s": round(len(pcm)/32000, 2),
                          "median_ms": {k: statistics.median(v) for k, v in timings.items()},
                          "p95_ms": {k: sorted(v)[math.ceil(len(v)*0.95)-1] for k, v in timings.items()}}))
        server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / ".local/worker/gigaedge_worker")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--reconnect", action="store_true")
    parser.add_argument("--stage-timeout", type=int, default=90, help="Лимит этапа в тесте (секунды)")
    parser.add_argument("--check-room", action="store_true", help="Проверить команду без названия комнаты")
    parser.add_argument("--ha-python", type=Path, help="Дополнительно выполнить цикл штатными клиентами HA Core")
    parser.add_argument("--models", type=Path, default=EXAMPLE / "model")
    parser.add_argument("wav", nargs="?", type=Path)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    if args.stage_timeout < 1:
        parser.error("--stage-timeout must be positive")
    if args.ha_python and not args.wav:
        parser.error("--ha-python requires a command WAV")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    asyncio.run(run(args))
