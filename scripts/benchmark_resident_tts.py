"""Measure resident synthesis on ARM64 and test pressure with both speech workers loaded."""
import asyncio
import audioop
from array import array
import json
from pathlib import Path
import platform
import signal
import statistics
import tempfile
import time
from unittest.mock import patch

from engine import Engine, mem_kib, prepare_graphs


async def synth(service, phrase, voice):
    start = time.monotonic()
    pcm = await service.run("tts", phrase.encode(), voice)
    elapsed = time.monotonic() - start
    assert len(pcm) % 2 == 0 and audioop.rms(pcm, 2) > 20
    return pcm, elapsed


def pitch_hz(pcm):
    """Median fundamental in strongly periodic windows, for comparison to the released voices."""
    down, _ = audioop.ratecv(pcm, 2, 1, 24000, 4000, None)
    audio = array("h", down)
    pitches = []
    for pos in range(0, len(audio) - 200, 200):
        window = audio[pos:pos+200]
        prefix = window[:140]
        e = sum(x*x for x in prefix)
        if e < 140*100**2:
            continue
        scores = []
        for lag in range(9, 58):
            other = window[lag:lag+140]
            norm = (e * sum(x*x for x in other))**0.5
            scores.append(sum(x*y for x, y in zip(prefix, other))/norm if norm else 0)
        peaks = [i for i in range(1,len(scores)-1)
                 if scores[i-1] < scores[i] >= scores[i+1] and scores[i] >= max(0.75, max(scores)-0.07)]
        if peaks:
            pitches.append(4000/(9+peaks[0]))
    assert pitches, "no periodic speech found"
    return statistics.median(pitches)


async def bench(folder):
    prepare_graphs(Path("/opt/models"), folder, "")
    prod = Engine(Path("/opt/bin/gigaedge_worker"), folder, folder, {"diagnostics": True})
    old = Engine(Path("/check/cold-worker"), folder, folder, {"diagnostics": False, "keep_tts_loaded": False})
    phrases = [("Выключи свет на кухне.", "кухне"), ("Дверь закрыта.", "двер")]
    fallback = Engine(Path("/opt/bin/gigaedge_worker"), folder, folder, {"diagnostics": False, "keep_tts_loaded": False})
    elapsed = {"cold": [], "resident": []}
    pitch = {mode: {"voice_1": [], "voice_2": []} for mode in elapsed}
    try:
        phrase = phrases[0][0]
        pcm, _ = await synth(old, phrase, "voice_1")
        async def transcribe(audio):
            recording, _ = audioop.ratecv(audio, 2, 1, 24000, 16000, None)
            return (await prod.run("asr", recording, "voice_1")).decode().lower()
        assert "кухне" in await transcribe(pcm)
        for voice in ("voice_1", "voice_2"):
            audio, _ = await synth(fallback, phrase, voice)
            assert "кухне" in await transcribe(audio) and fallback.tts.process is None
        _, startup = await synth(prod, phrase, "voice_1")
        tts_process, asr_process = prod.tts.process, prod.asr.process
        for repeat in range(3):
            for i, (phrase, word) in enumerate(phrases):
                for v, voice in enumerate(("voice_1", "voice_2")):
                    order = [("cold", old), ("resident", prod)]
                    if (repeat+i+v) % 2:
                        order.reverse()
                    for mode, service in order:
                        pcm, seconds = await synth(service, phrase, voice)
                        assert word in await transcribe(pcm), (mode, voice, phrase)
                        elapsed[mode].append(seconds)
                        pitch[mode][voice].append(pitch_hz(pcm))
                        print(json.dumps(dict(mode=mode,voice=voice,phrase=i,seconds=seconds,
                                              audio_s=len(pcm)/48000)), flush=True)
                    assert tts_process is prod.tts.process and asr_process is prod.asr.process
        med = {mode: statistics.median(values) for mode, values in elapsed.items()}
        voices = {m: {v: statistics.median(f) for v, f in bank.items()} for m, bank in pitch.items()}
        for voice, other in [("voice_1","voice_2"),("voice_2","voice_1")]:
            f = voices["resident"][voice]
            assert abs(f - voices["cold"][voice]) < abs(f - voices["cold"][other]), voices
        print(json.dumps(dict(tts_medians_s=med, first_tts_s=startup, voice_pitch_hz=voices,
                              rss_kib={s.stage:mem_kib(Path(f"/proc/{s.process.pid}/status"),"VmRSS")
                                       for s in (prod.asr,prod.tts)})), flush=True)
        assert med["resident"] < med["cold"], "no measured TTS speedup"
        with patch("engine.available_kib",return_value=950*1024):
            await asyncio.wait_for(asyncio.gather(asr_process.wait(),tts_process.wait()), 5)
            assert prod.asr.pressure and prod.tts.pressure
        with patch("engine.available_kib",return_value=600*1024):
            try:
                await synth(prod, phrase, "voice_1")
            except ValueError as exc:
                assert "памяти" in str(exc)
            else:
                raise AssertionError("Low-memory startup allowed")
        pcm, _ = await synth(prod, phrase, "voice_2")
        assert "двер" in await transcribe(pcm)
        proc = prod.tts.process
        proc.send_signal(signal.SIGSTOP)
        task = asyncio.create_task(synth(prod, phrase, "voice_1"))
        await asyncio.sleep(.1)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert proc.returncode is not None
        pcm, _ = await synth(prod, phrases[0][0], "voice_1")
        assert "кухне" in await transcribe(pcm)
        print("Both idle workers evicted; low memory blocked startup; speech recovered after eviction and cancellation.", flush=True)
    finally:
        await prod.close()
        await old.close()
        await fallback.close()


if __name__ == "__main__":
    assert platform.machine() == "aarch64"
    with tempfile.TemporaryDirectory() as working:
        asyncio.run(bench(Path(working)))
