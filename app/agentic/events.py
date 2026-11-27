"""
Events streamed to the browser over SSE. Both pipelines use the same types
so the UI can show them side by side:

status, memory, plan, action, observation, thought, sources, token, done, error
"""

import asyncio
import json
from dataclasses import dataclass, field


@dataclass
class Event:
    type: str
    data: dict = field(default_factory=dict)

    def to_dict(self):
        return {"type": self.type, **self.data}

    def to_sse(self):
        return f"data: {json.dumps(self.to_dict(), ensure_ascii=False, default=str)}\n\n"


async def run_with_events(producer):
    """Run producer(emit) in the background and yield events as they come in.

    This way sub-agents running in parallel can just call emit(...) instead of
    every function having to be an async generator.
    """
    queue = asyncio.Queue()

    async def emit(event):
        await queue.put(event)

    async def runner():
        try:
            await producer(emit)
        except Exception as e:
            await queue.put(Event("error", {"message": f"{type(e).__name__}: {e}"}))
        finally:
            await queue.put(None)  # tells the loop below we're done

    task = asyncio.create_task(runner())
    try:
        while True:
            event = await queue.get()
            if event is None:
                break
            yield event
    finally:
        if not task.done():
            task.cancel()
