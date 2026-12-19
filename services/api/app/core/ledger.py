"""OWNER: M1. Hash-chained ledger primitives (pure functions; DB append lives in ledger_repo.py, M1).
SPEC (also re-implemented in TypeScript by M4 for in-browser verification):
  payload_bytes = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                  -- produced ONCE, stored verbatim, exported verbatim. Verifiers hash the stored bytes, never re-serialise.
  payload_hash  = sha256(payload_bytes).hexdigest()
  hash          = sha256(f"{prev_hash}|{kind}|{ref_id}|{payload_hash}".encode()).hexdigest()
  genesis prev_hash = "0" * 64"""
import hashlib
import json
from collections.abc import Iterable
from typing import Any

GENESIS = "0" * 64


def payload_to_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_hash(prev_hash: str, kind: str, ref_id: str, payload_hash: str) -> str:
    return hashlib.sha256(f"{prev_hash}|{kind}|{ref_id}|{payload_hash}".encode()).hexdigest()


def verify_entries(entries: Iterable[dict[str, Any]]) -> bool:
    """entries: dicts with seq, kind, ref_id, payload_bytes(bytes), payload_hash, prev_hash, hash in seq order."""
    prev = None
    for e in entries:
        if hashlib.sha256(e["payload_bytes"]).hexdigest() != e["payload_hash"]:
            return False
        if e["prev_hash"] != (GENESIS if prev is None else prev):
            return False
        if compute_hash(e["prev_hash"], e["kind"], e["ref_id"], e["payload_hash"]) != e["hash"]:
            return False
        prev = e["hash"]
    return True
