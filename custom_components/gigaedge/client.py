"""One local connection per turn. Never replay a command after a disconnect."""
import asyncio

from wyoming.event import Event, async_read_event, async_write_event


async def request(settings, text=None):
    async with asyncio.timeout(100 if text is not None else 5):
        reader, writer = await asyncio.open_connection(settings["host"], settings["port"])
        try:
            data = {"key": settings["agent_key"]}
            if text is not None:
                data["text"] = text
            kind = "gigaedge-command" if text is not None else "gigaedge-auth"
            await async_write_event(Event(kind, data), writer)
            event = await async_read_event(reader)
            if event is None:
                raise ConnectionError
            if event.type == "error":
                raise ValueError(event.data.get("text", "Ошибка помощника"))
            expected = "gigaedge-answer" if text is not None else "gigaedge-ready"
            if event.type != expected:
                raise ConnectionError
            return event.data.get("text", "")
        finally:
            writer.close()
            await writer.wait_closed()
