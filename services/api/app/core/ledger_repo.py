"""OWNER: M1. DB-backed implementation of the `Ledger` Protocol (civictrack_contracts.interfaces.Ledger).

append(): transaction-scoped advisory lock -> seq = max+1 -> payload_bytes = canonical JSON (core/ledger.py, spec
frozen) -> hashes -> INSERT. Append-only is enforced by a DB trigger on PostgreSQL (migration m1 core).

Usage from M2/M3:
    async with ledger_session() as led:            # own transaction, commits on exit
        entry = await led.append("decision_card", str(decision_id), card.model_dump(mode="json"))
or inside an existing session: `DbLedger(session).append(...)` (caller commits)."""
from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from civictrack_contracts.models import LedgerEntry
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import is_postgres, sessionmaker
from app.core.ledger import GENESIS, compute_hash, payload_to_bytes, verify_entries
from app.core.models import DataVersion, LedgerEntryRow

ADVISORY_KEY = 0x0C71_ED6E  # arbitrary constant: "CT LEDGer"


def to_contract(r: LedgerEntryRow) -> LedgerEntry:
    return LedgerEntry(seq=r.seq, kind=r.kind, ref_id=r.ref_id, payload_hash=r.payload_hash,
                       prev_hash=r.prev_hash, hash=r.hash, created_at=r.created_at)


def to_dict(r: LedgerEntryRow) -> dict[str, Any]:
    return dict(seq=r.seq, kind=r.kind, ref_id=r.ref_id, payload_bytes=bytes(r.payload_bytes),
                payload_hash=r.payload_hash, prev_hash=r.prev_hash, hash=r.hash)


class DbLedger:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def append(self, kind: str, ref_id: str, payload: dict[str, Any]) -> LedgerEntry:
        if is_postgres(self.s):
            await self.s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": ADVISORY_KEY})
        last = (await self.s.execute(select(LedgerEntryRow).order_by(LedgerEntryRow.seq.desc()).limit(1))
                ).scalar_one_or_none()
        seq = 0 if last is None else last.seq + 1
        prev = GENESIS if last is None else last.hash
        pb = payload_to_bytes(payload)
        ph = hashlib.sha256(pb).hexdigest()
        row = LedgerEntryRow(seq=seq, kind=kind, ref_id=str(ref_id), payload_bytes=pb, payload_hash=ph,
                             prev_hash=prev, hash=compute_hash(prev, kind, str(ref_id), ph))
        self.s.add(row)
        await self.s.flush()
        return to_contract(row)

    async def entries(self, start_seq: int = 0, end_seq: int | None = None) -> list[LedgerEntryRow]:
        q = select(LedgerEntryRow).where(LedgerEntryRow.seq >= start_seq)
        if end_seq is not None:
            q = q.where(LedgerEntryRow.seq <= end_seq)
        return list((await self.s.execute(q.order_by(LedgerEntryRow.seq))).scalars().all())

    async def first_bad_seq(self, start_seq: int = 0, end_seq: int | None = None) -> int | None:
        rows = await self.entries(start_seq, end_seq)
        anchor: str | None = None
        if start_seq > 0:
            prev = await self.s.get(LedgerEntryRow, start_seq - 1)
            anchor = prev.hash if prev else None
        prev_hash = anchor
        expected = start_seq
        for r in rows:
            d = to_dict(r)
            if r.seq != expected:
                return expected
            if hashlib.sha256(d["payload_bytes"]).hexdigest() != d["payload_hash"]:
                return r.seq
            if prev_hash is None and r.seq == 0 and d["prev_hash"] != GENESIS:
                return r.seq
            if prev_hash is not None and d["prev_hash"] != prev_hash:
                return r.seq
            if compute_hash(d["prev_hash"], d["kind"], d["ref_id"], d["payload_hash"]) != d["hash"]:
                return r.seq
            prev_hash = d["hash"]
            expected += 1
        return None

    async def verify_chain(self, start_seq: int = 0, end_seq: int | None = None) -> bool:
        return await self.first_bad_seq(start_seq, end_seq) is None

    async def head(self) -> int | None:
        return (await self.s.execute(select(func.max(LedgerEntryRow.seq)))).scalar()


@asynccontextmanager
async def ledger_session() -> AsyncIterator[DbLedger]:
    async with sessionmaker()() as s:
        yield DbLedger(s)
        await s.commit()


async def register_data_version(session: AsyncSession, dataset: str, version: str, sha256: str, *,
                                licence: str | None = None, source_url: str | None = None) -> DataVersion:
    """Any module registers an input dataset; idempotent on (dataset, version). Also appended to the ledger."""
    existing = (await session.execute(select(DataVersion).where(DataVersion.dataset == dataset,
                                                                DataVersion.version == version))).scalar_one_or_none()
    if existing:
        return existing
    dv = DataVersion(dataset=dataset, version=version, sha256=sha256, licence=licence, source_url=source_url)
    session.add(dv)
    e = await DbLedger(session).append("data_version", f"{dataset}@{version}",
                                       {"dataset": dataset, "version": version, "sha256": sha256,
                                        "licence": licence, "source_url": source_url})
    dv.ledger_seq = e.seq
    await session.flush()
    return dv


__all__ = ["DbLedger", "ledger_session", "register_data_version", "verify_entries"]
