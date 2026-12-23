"""Run the official demo against a disposable loopback house and verify a lamp."""
import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import wave
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / ".local/src/giga-edge-sdk"
EXAMPLE = SDK / "example/offline_assistant"
sys.path.insert(0, str(EXAMPLE / "virtual_house"))
import house


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav", type=Path, help="16 kHz mono PCM16: Гига Ёж, выключи свет на кухне")
    parser.add_argument("--reply", type=Path, help="Сохранить проверенный звуковой ответ")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    simulation = house.Handler.house = house.House(EXAMPLE / "virtual_house/houses", "lake_house")
    with ThreadingHTTPServer(("127.0.0.1", 0), house.Handler) as server, tempfile.TemporaryDirectory() as work:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/api/mcp/assist"
        env = dict(os.environ, GIGA_EDGE_HA_TOKEN="virtual-house", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        mode = ["--wav", str(args.wav.resolve())] if args.wav else ["--text"]
        command = [str(SDK / "build/offline_assistant/offline_assistant_demo"), *mode, "--mute",
                   "--ha-url", url, "--save-audio", "reply.wav", str(EXAMPLE / "model")]
        logs = ROOT / ".local/demo-stderr.log"
        for index in range(args.repeat):
            simulation.switch("lake_house")
            started = time.monotonic()
            with logs.open("wb") as stream:
                demo = subprocess.run(command, cwd=work, env=env, input="выключи свет на кухне\n",
                                      text=True, stdout=subprocess.PIPE, stderr=stream, timeout=120)
            print(demo.stdout, flush=True)
            if demo.returncode or ">> answer:" not in demo.stdout:
                raise RuntimeError(f"Демо не завершило команду, журнал {logs}")
            state = simulation.call(house.READ_TOOL, {"name": "Свет на кухне", "area": "Кухня"})["result"]
            if "state: 'off'" not in state:
                raise RuntimeError("Виртуальная лампа осталась включённой")
            audio = Path(work) / "reply.wav"
            with wave.open(str(audio)) as wav:
                if wav.getframerate() != 24000 or not wav.getnframes() or not any(wav.readframes(wav.getnframes())):
                    raise RuntimeError("Нет синтезированного ответа PCM 24 кГц")
            if args.reply:
                shutil.copyfile(audio, args.reply)
            audio.unlink()
            print(json.dumps({"iteration": index + 1, "lamp": "off", "wall_s": round(time.monotonic()-started, 2)}))
        server.shutdown()


if __name__ == "__main__":
    main()
