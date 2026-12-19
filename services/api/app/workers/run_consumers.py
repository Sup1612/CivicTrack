"""OWNER: M1. Usage: python -m app.workers.run_consumers m1|m2|m3 [consumer-name]
One process per member group. Auto-imports app.domains.*.consumer so nobody edits this file.
The m1 process also runs the outbox relay (every 200 ms)."""
from __future__ import annotations

import asyncio
import importlib
import os
import pkgutil
import socket
import sys

import structlog

from app import domains
from app.core.events import consume_forever, handlers_for, relay_outbox
from app.core.telemetry import configure_logging

log = structlog.get_logger("consumers")


def load_consumers() -> None:
    for m in pkgutil.iter_modules(domains.__path__):
        try:
            importlib.import_module(f"app.domains.{m.name}.consumer")
        except ModuleNotFoundError as e:
            if e.name != f"app.domains.{m.name}.consumer":
                raise


async def relay_forever(interval_s: float = 0.2) -> None:
    while True:
        try:
            await relay_outbox()
        except Exception as e:  # DB/Redis blip: keep going, rows stay unpublished
            log.warning("relay_error", error=str(e))
            await asyncio.sleep(2.0)
        await asyncio.sleep(interval_s)


async def main(group: str, consumer: str) -> None:
    load_consumers()
    log.info("consumers_started", group=group, events=sorted(str(e) for e in handlers_for(group)))
    tasks = [consume_forever(group, consumer)]
    if group == "m1":
        tasks.append(relay_forever())
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    configure_logging()
    grp = sys.argv[1] if len(sys.argv) > 1 else "m1"
    name = sys.argv[2] if len(sys.argv) > 2 else os.getenv("HOSTNAME", socket.gethostname())
    asyncio.run(main(grp, name))
