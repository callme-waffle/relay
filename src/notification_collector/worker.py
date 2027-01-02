"""Shared background tasks for the combined server and standalone worker."""

import asyncio
import signal
from contextlib import asynccontextmanager

from .database import initialize
from .delivery import sender
from .processing import worker
from .retention import cleanup, periodic


@asynccontextmanager
async def background(path):
    await asyncio.to_thread(cleanup, path)
    stop = asyncio.Event()
    async with asyncio.TaskGroup() as tasks:
        for run in (periodic, worker, sender, sender):
            tasks.create_task(run(path, stop))
        try:
            yield
        finally:
            stop.set()


async def serve(path):
    shutdown = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, shutdown.set)
    await asyncio.to_thread(initialize, path)
    async with background(path):
        await shutdown.wait()
