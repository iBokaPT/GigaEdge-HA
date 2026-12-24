"""Compare the released and candidate GigaAM graph on identical PCM inputs."""
import audioop
import json
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import time

from engine import prepare_graphs

WORKER = "/opt/bin/gigaedge_worker"
PHRASES = [
    ("Выключи свет на кухне.", "voice_1"),
    ("Включи торшер.", "voice_2"),
    ("Какая температура в гостиной?", "voice_1"),
]


def run_worker(stage, graphs, data, voice):
    output = graphs / "result"
    start = time.monotonic()
    subprocess.run([WORKER, stage, graphs / stage, voice, output],
                   input=data, check=True, timeout=90)
    return time.monotonic() - start, output.read_bytes()


def compare(graphs):
    prepare_graphs(Path("/opt/models"), graphs, "")
    config = graphs / "asr/config.yaml"
    graph = json.loads(config.read_text())
    onnx = next(n for n in graph["nodes"] if n["name"] == "asr")["params"]["interpreter"]["onnx"]
    levels = ("all", "disable")
    totals = {level: [] for level in levels}
    for words, voice in PHRASES:
        _, audio = run_worker("tts", graphs, words.encode(), voice)
        pcm, _ = audioop.ratecv(audio, 2, 1, 24000, 16000, None)
        samples = {level: [] for level in levels}
        texts = set()
        for repeat in range(5):  # First pair warms the filesystem cache.
            for level in (levels if repeat % 2 == 0 else reversed(levels)):
                onnx["optimization_level"] = level
                config.write_text(json.dumps(graph))
                duration, transcript = run_worker("asr", graphs, pcm, voice)
                texts.add(transcript.decode().strip())
                if repeat:
                    samples[level].append(duration)
        if "" in texts or len(texts) != 1:
            raise RuntimeError(f"Different or empty transcripts for {words}: {texts}")
        print(json.dumps(dict(phrase=words, transcript=texts.pop(), seconds=samples),
                         ensure_ascii=False), flush=True)
        for level in levels:
            totals[level].extend(samples[level])
    medians = {k: statistics.median(v) for k, v in totals.items()}
    print(json.dumps(dict(median_seconds=medians)), flush=True)
    if medians["disable"] >= medians["all"]:
        raise SystemExit("Disabling ONNX graph optimization did not improve median latency")


if __name__ == "__main__":
    if platform.machine() != "aarch64":
        raise RuntimeError("Run on native aarch64 Linux")
    with tempfile.TemporaryDirectory() as working:
        compare(Path(working))
