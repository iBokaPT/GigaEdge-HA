"""Measure isolated SDK stages and check their effects in the official virtual house."""
import argparse
import asyncio
import json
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


async def run(args):
    with wave.open(str(args.wav)) as wav:
        if (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) != (16000, 2, 1):
            raise ValueError("Требуется WAV PCM16, моно, 16000 Гц")
        pcm = wav.readframes(wav.getnframes())
    simulation = house.Handler.house = house.House(EXAMPLE / "virtual_house/houses", "lake_house")
    with ThreadingHTTPServer(("127.0.0.1", 0), house.Handler) as server, tempfile.TemporaryDirectory() as work:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        path = Path(work)
        options = dict(mcp_url=f"http://127.0.0.1:{server.server_port}/api/mcp/assist", diagnostics=True)
        prepare_graphs(EXAMPLE / "model", path, "Кухня")
        token = path / "mcp_token"
        token.write_text("virtual-house")
        token.chmod(0o600)
        engine = Engine(args.binary.resolve(), path, path, options)
        timings = {}
        async def measured(stage, data, voice):
            start = time.monotonic()
            result = await engine.run(stage, data, voice)
            timings.setdefault(stage, []).append(round((time.monotonic()-start)*1000))
            return result
        for index in range(args.repeat):
            simulation.switch("lake_house")
            voice = ["voice_1", "voice_2"][index % 2]
            text = await measured("asr", pcm, voice)
            answer = await measured("function_calling", text, voice)
            state = simulation.call(house.READ_TOOL, {"name": "Свет на кухне"})["result"]
            if "state: 'off'" not in state:
                raise RuntimeError(f"Лампа не отреагировала: {text.decode()} / {answer.decode()}")
            audio = await measured("tts", answer, voice)
            if not any(audio) or len(audio) % 2:
                raise RuntimeError("Пустой ответ TTS")
            print(json.dumps({"turn": index+1, "request": text.decode(), "answer": answer.decode(),
                              "voice": voice, "audio_s": round(len(audio)/48000, 2),
                              "stage_ms": {k: v[-1] for k, v in timings.items()}}, ensure_ascii=False), flush=True)
        print(json.dumps({"median_ms": {k: statistics.median(v) for k, v in timings.items()}}))
        server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / ".local/worker/gigaedge_worker")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("wav", type=Path)
    asyncio.run(run(parser.parse_args()))
