"""Exercise the image entry point with disposable Supervisor directories."""
import asyncio
import json
import os
from pathlib import Path
import sys

from wyoming.event import Event, async_read_event, async_write_event


async def main():
    os.umask(0o077)
    options = dict(mcp_url="http://127.0.0.1:8123/api/mcp/assist",
                   voice="female", current_room="Кухня", diagnostics=False)
    Path("/data/options.json").write_text(json.dumps(options))
    incoming = Path("/config/mcp_token")
    incoming.write_text("test-only")
    process = await asyncio.create_subprocess_exec(sys.executable, "/opt/service/server.py")
    try:
        for _ in range(150):
            if process.returncode is not None:
                raise RuntimeError(f"Дополнение завершилось с кодом {process.returncode}")
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", 10350)
                break
            except ConnectionRefusedError:
                await asyncio.sleep(0.2)
        else:
            raise TimeoutError("Сервис не открыл порт")
        try:
            await async_write_event(Event("describe"), writer)
            info = await asyncio.wait_for(async_read_event(reader), 5)
            assert info.type == "info" and info.data["tts"][0]["voices"][0]["name"] == "voice_1"
            key = Path("/config/agent_key").read_text().strip()
            assert len(bytes.fromhex(key)) == 32
            await async_write_event(Event("gigaedge-auth", {"key": key}), writer)
            assert (await asyncio.wait_for(async_read_event(reader), 5)).type == "gigaedge-ready"
            token = Path("/data/mcp_token")
            assert not incoming.exists() and token.read_text() == "test-only" and token.stat().st_mode & 0o077 == 0
        finally:
            writer.close()
            await writer.wait_closed()
        print("Запуск дополнения, импорт токена и сопряжение прошли.")
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()


asyncio.run(main())
