"""OWNER: M1. Usage: python -m app.workers.run_consumers m2   (one process per member group).
Auto-imports app.domains.*.consumer so nobody edits this file. TODO(M1): XREADGROUP loop, ack, retry, dead-letter stream ct.events.dlq."""
import importlib
import pkgutil
import sys

from app import domains


def load_consumers() -> None:
    for m in pkgutil.iter_modules(domains.__path__):
        try:
            importlib.import_module(f"app.domains.{m.name}.consumer")
        except ModuleNotFoundError as e:
            if e.name != f"app.domains.{m.name}.consumer":
                raise


if __name__ == "__main__":
    load_consumers()
    group = sys.argv[1] if len(sys.argv) > 1 else "m1"
    raise SystemExit(f"TODO(M1): implement stream loop for consumer group cg.{group}")
