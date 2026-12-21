"""OWNER: M1. Evidence Pack = ZIP with manifest.json, decision_card.json (if any), ledger_slice.jsonl (base64
payload_bytes per line), data_versions.json, verify.py (stdlib-only, = scripts/verify_pack.py) and README.txt.
The slice runs from seq 0 to the target entry so the chain verifies from genesis without trusting us."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import uuid
import zipfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import utcnow
from app.core.foreign import decision_cards
from app.core.ledger_repo import DbLedger
from app.core.models import DataVersion, EvidencePack, LedgerEntryRow

README = """CivicTrack Evidence Pack
========================
ref_id: {ref_id}
generated_at: {generated_at}
ledger entries: {from_seq}..{to_seq}

Verify offline (Python 3.8+, no dependencies):
    python verify.py <this zip>        or, after unzipping:  python verify.py .
Expected output: VALID

What is checked: every ledger entry's payload hash, the hash chain from genesis, the file digests in manifest.json.
decision_card.json is the card as stored by the decision engine; its ledger entry is seq {to_seq}.
"""


class PackNotFound(LookupError):
    pass


def _verifier_source() -> str:
    for p in Path(__file__).resolve().parents:
        f = p / "scripts" / "verify_pack.py"
        if f.is_file():
            return f.read_text(encoding="utf-8")
    raise RuntimeError("scripts/verify_pack.py not found")


async def _target(s: AsyncSession, ref_id: str) -> tuple[int, dict[str, Any] | None]:
    card = None
    try:
        did = uuid.UUID(ref_id)
        r = (await s.execute(select(decision_cards).where(decision_cards.c.decision_id == did))).mappings().first()
        if r is not None:
            card = dict(r["card"] or {})
            if r["ledger_entry_seq"] is not None:
                return int(r["ledger_entry_seq"]), card
    except ValueError:
        pass
    e = (await s.execute(select(LedgerEntryRow).where(LedgerEntryRow.ref_id == ref_id)
                         .order_by(LedgerEntryRow.seq.desc()).limit(1))).scalar_one_or_none()
    if e is None:
        raise PackNotFound(ref_id)
    return e.seq, card


async def build_pack(s: AsyncSession, ref_id: str, created_by: str | None = None) -> tuple[bytes, EvidencePack]:
    to_seq, card = await _target(s, ref_id)
    rows = await DbLedger(s).entries(0, to_seq)
    if not rows or rows[-1].seq != to_seq:
        raise PackNotFound(f"ledger entry {to_seq} missing")
    slice_lines = "\n".join(json.dumps({
        "seq": r.seq, "kind": r.kind, "ref_id": r.ref_id,
        "payload_b64": base64.b64encode(bytes(r.payload_bytes)).decode(), "payload_hash": r.payload_hash,
        "prev_hash": r.prev_hash, "hash": r.hash, "created_at": r.created_at.isoformat()}, sort_keys=True)
        for r in rows) + "\n"
    dvs = [{"dataset": d.dataset, "version": d.version, "licence": d.licence, "source_url": d.source_url,
            "sha256": d.sha256, "fetched_at": d.fetched_at.isoformat(), "ledger_seq": d.ledger_seq}
           for d in (await s.execute(select(DataVersion).order_by(DataVersion.fetched_at))).scalars()]
    now = utcnow()
    files: dict[str, bytes] = {
        "ledger_slice.jsonl": slice_lines.encode(),
        "data_versions.json": json.dumps(dvs, indent=2, sort_keys=True).encode(),
        "verify.py": _verifier_source().encode(),
        "README.txt": README.format(ref_id=ref_id, generated_at=now.isoformat(), from_seq=0, to_seq=to_seq).encode(),
    }
    if card is not None:
        files["decision_card.json"] = json.dumps(card, indent=2, sort_keys=True, ensure_ascii=False).encode()
    target = rows[-1]
    manifest = {"ref_id": ref_id, "generated_at": now.isoformat(), "ledger_from_seq": 0, "ledger_to_seq": to_seq,
                "target": {"seq": target.seq, "kind": target.kind, "hash": target.hash},
                "head_hash": target.hash, "spec": "app/core/ledger.py v1",
                "files": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(files.items())}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
        for k, v in files.items():
            z.writestr(k, v)
    data = buf.getvalue()
    row = EvidencePack(ref_id=ref_id, ledger_from_seq=0, ledger_to_seq=to_seq,
                       sha256=hashlib.sha256(data).hexdigest(), created_by=created_by)
    s.add(row)
    await s.flush()
    return data, row
