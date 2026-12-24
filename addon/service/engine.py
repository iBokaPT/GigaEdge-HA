"""Private SDK graphs and one memory-bounded inference job at a time."""
import asyncio
import json
import logging
import os
from pathlib import Path
import stat
import tempfile
import time

import yaml


def secret(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), encoding="utf-8") as handle:
        mode = os.fstat(handle.fileno()).st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise ValueError(f"Файлу {path.name} требуются права 0600")
        value = handle.read(4097).strip()
    if not value or len(value) > 4096 or not value.isascii() or any(ch.isspace() for ch in value):
        raise ValueError(f"Проверьте содержимое {path.name}")
    return value


def prepare_graphs(models, working, room):
    def config(path):
        # Keep scalar spellings in the source graphs for yaml-cpp, including map keys.
        return yaml.load(path.read_text(), Loader=yaml.BaseLoader)

    for stage in ("asr", "tts", "function_calling"):
        source = models / stage / "model"
        graph = config(source / "config.yaml")
        graph["num_threads"] = 2
        if stage == "asr":
            graph["model_environments"]["asr_env"]["onnx"]["num_intra_threads"] = 2
            # Each request starts a new worker. Skip ONNX graph rewrites on model load.
            encoder = next(node for node in graph["nodes"] if node["name"] == "asr")
            encoder["params"]["interpreter"]["onnx"]["optimization_level"] = "disable"
        if stage == "function_calling":
            graph["model_environments"]["mcp"] = config(models / "core/config.yaml")["model_environments"]["mcp"]
            for node in graph["nodes"]:
                params = node.get("params", {})
                if node["type"] == "ha_catalog":
                    params["current_room"] = room
                if "local_debug_enabled" in params:
                    params["local_debug_enabled"] = False
                if node["type"] == "llm_generate":
                    params["llm_interpreter_params"].update(n_threads=2, n_threads_batch=2)
        dest = working / stage
        dest.mkdir()
        (dest / "meta.json").write_text(json.dumps({"core": ".", "parts": {}}))
        # JSON is a YAML subset. Escaped newlines preserve the LLM's two-newline
        # stop sequence verbatim in yaml-cpp, including at the end of a scalar.
        (dest / "config.yaml").write_text(json.dumps(graph, ensure_ascii=False, indent=2))
        for path in source.iterdir():
            if path.name != "config.yaml":
                (dest / path.name).symlink_to(path.resolve(), target_is_directory=path.is_dir())


def mem_kib(path, field):
    try:
        for line in path.read_text().splitlines():
            if line.startswith(field + ":"):
                return int(line.split()[1])
    except FileNotFoundError:
        pass
    return None


async def watch_memory(pid, metrics):
    while True:
        available = mem_kib(Path("/proc/meminfo"), "MemAvailable")
        rss = mem_kib(Path(f"/proc/{pid}/status"), "VmRSS")
        if rss is not None:
            metrics["peak_kib"] = max(metrics["peak_kib"] or 0, rss)
        if (available is not None and available < 640 * 1024) or (rss is not None and rss > 1400 * 1024):
            raise ValueError("Недостаточно свободной памяти для безопасного продолжения.")
        await asyncio.sleep(0.2)


class Engine:
    def __init__(self, binary, graphs, secrets, options, *, stage_timeout=90):
        self.binary = binary
        self.graphs = graphs
        self.secrets = secrets
        self.options = options
        self.stage_timeout = stage_timeout
        self.lock = asyncio.Lock()

    async def run(self, stage, data, voice):
        if self.lock.locked():
            raise ValueError("Помощник занят. Повторите запрос позже.")
        async with self.lock:
            env = dict(os.environ, NO_PROXY="*", no_proxy="*", OMP_NUM_THREADS="2")
            env.pop("SUPERVISOR_TOKEN", None)
            env.pop("GIGA_EDGE_HA_TOKEN", None)
            if stage == "function_calling":
                env["GIGA_EDGE_HA_URL"] = self.options["mcp_url"]
                env["GIGA_EDGE_HA_TOKEN"] = secret(self.secrets / "mcp_token")
            start = time.monotonic()
            with tempfile.TemporaryDirectory(dir=self.graphs) as work:
                output = Path(work) / "result"
                process = await asyncio.create_subprocess_exec(
                    self.binary, stage, self.graphs / stage, voice, output, env=env,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL)
                metrics = {"peak_kib": None}
                communication = asyncio.create_task(process.communicate(data))
                monitor = asyncio.create_task(watch_memory(process.pid, metrics))
                try:
                    finished, _ = await asyncio.wait((monitor, communication), timeout=self.stage_timeout,
                                                     return_when=asyncio.FIRST_COMPLETED)
                    if not finished:
                        raise asyncio.TimeoutError
                    for task in finished:
                        task.result()
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()
                    monitor.cancel()
                    await asyncio.gather(monitor, communication, return_exceptions=True)
                    if self.options["diagnostics"]:
                        logging.info("stage=%s wall_ms=%d peak_rss_kib=%s exit=%s", stage,
                                     (time.monotonic()-start)*1000, metrics["peak_kib"] or "n/a", process.returncode)
                if process.returncode or not output.is_file() or output.stat().st_size > 16_000_000:
                    raise ValueError(f"Ошибка этапа {stage}. Проверьте конфигурацию и доступность сервера.")
                result = output.read_bytes()
                if not result and stage != "asr":
                    raise ValueError("Модель вернула пустой результат.")
                return result
