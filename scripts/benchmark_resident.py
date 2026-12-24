"""Measure resident GigaAM against the previous release, then exercise memory eviction."""
import asyncio
import audioop
import json
from pathlib import Path
import platform
import signal
import statistics
import tempfile
import time
from unittest.mock import patch

from benchmark_asr import PHRASES, run_worker
import engine
from engine import Engine, mem_kib, prepare_graphs


async def time_asr(service, pcm):
    start = time.monotonic()
    text = await service.run("asr", pcm, "voice_1")
    return text.decode().strip(), time.monotonic() - start


async def benchmark(folder):
    prepare_graphs(Path("/opt/models"), folder, "")
    resident = Engine(Path("/opt/bin/gigaedge_worker"), folder, folder, {"diagnostics": True})
    baseline = Engine(Path("/check/cold-worker"), folder, folder,
                      {"keep_asr_loaded": False, "diagnostics": False})
    inputs = []
    for phrase, voice in PHRASES:
        _, audio = run_worker("tts", folder, phrase.encode(), voice)
        pcm, _ = audioop.ratecv(audio, 2, 1, 24000, 16000, None)
        inputs.append(pcm)
    inputs.append(bytes(32000))
    cold, warm = [], []
    try:
        # Populate the filesystem cache and load the persistent worker before measuring reuse.
        first_text, startup = await time_asr(resident, inputs[0])
        assert first_text == (await time_asr(baseline, inputs[0]))[0]
        first_process = resident.asr.process
        for iteration in range(4):
            for i, pcm in enumerate(inputs):
                services = [baseline, resident] if (iteration+i) % 2 == 0 else [resident, baseline]
                values = {s: await time_asr(s, pcm) for s in services}
                transcript, seconds = values[resident]
                assert transcript == values[baseline][0] and bool(transcript) == (i != 3)
                assert resident.asr.process is first_process
                if i != 3:
                    cold.append(values[baseline][1])
                    warm.append(seconds)
                print(json.dumps(dict(index=i, transcript=transcript,
                                      cold_s=values[baseline][1], resident_s=seconds),
                                 ensure_ascii=False), flush=True)
        rss = mem_kib(Path(f"/proc/{first_process.pid}/status"), "VmRSS")
        print(json.dumps(dict(median_cold_s=statistics.median(cold),
                              median_resident_s=statistics.median(warm),
                              first_request_s=startup, idle_rss_kib=rss)), flush=True)
        assert statistics.median(warm) < statistics.median(cold)
        # Drive the actual production monitor with simulated host readings, without stressing the host.
        with patch.object(engine, "available_kib", return_value=950*1024):
            await asyncio.wait_for(first_process.wait(), 4)
            assert resident.asr.pressure
        with patch.object(engine, "available_kib", return_value=600*1024):
            try:
                await time_asr(resident, inputs[0])
            except ValueError as exc:
                assert "памяти" in str(exc)
            else:
                raise AssertionError("Low-memory startup was not refused")
        recovered, _ = await time_asr(resident, inputs[0])
        assert recovered == first_text and resident.asr.process.pid != first_process.pid
        # An interrupted in-flight request must discard the worker and any partial reply.
        interrupted = resident.asr.process
        interrupted.send_signal(signal.SIGSTOP)
        task = asyncio.create_task(time_asr(resident, inputs[1]))
        await asyncio.sleep(0.1)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert interrupted.returncode is not None and resident.asr.process is None
        assert (await time_asr(resident, inputs[0]))[0] == first_text
        print("Memory monitor evicted the idle worker; low-memory startup refused; ASR recovered.", flush=True)
    finally:
        await resident.asr.close()


if __name__ == "__main__":
    assert platform.machine() == "aarch64"
    with tempfile.TemporaryDirectory() as work:
        asyncio.run(benchmark(Path(work)))
