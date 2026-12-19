"""OWNER: M1. CSV bulk import of assets with a validation report.

Columns: name, asset_class, lon, lat, panchayat_id, [install_date (YYYY-MM-DD)], [source_type], [source_ref], [id]
dry_run=True validates everything and inserts nothing. Otherwise valid rows are inserted and errors reported per
row (1-based, header = row 1). Re-importing a row with an existing id is reported as a duplicate, never updated."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime

from civictrack_contracts import AssetClass
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.registry.models import Asset, Panchayat
from app.domains.registry.schemas import ImportReport, ImportRowError
from app.domains.registry.service import create_asset

REQUIRED = ("name", "asset_class", "lon", "lat", "panchayat_id")
MAX_ROWS = 50_000


async def import_csv(s: AsyncSession, data: bytes, *, dry_run: bool = True) -> ImportReport:
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        return ImportReport(dry_run=dry_run, rows=0, valid=0, inserted=0,
                            errors=[ImportRowError(row=1, errors=[f"missing columns: {', '.join(missing)}"])])
    panchayats = set((await s.execute(select(Panchayat.id))).scalars())
    errors: list[ImportRowError] = []
    valid_rows: list[dict[str, object]] = []
    seen_ids: set[uuid.UUID] = set()
    n = 0
    for i, raw in enumerate(reader, start=2):
        n += 1
        if n > MAX_ROWS:
            errors.append(ImportRowError(row=i, errors=[f"more than {MAX_ROWS} rows; split the file"]))
            break
        row = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        errs: list[str] = []
        for c in REQUIRED:
            if not row.get(c):
                errs.append(f"{c} is required")
        try:
            ac = AssetClass(row.get("asset_class", "").lower())
        except ValueError:
            errs.append(f"asset_class must be one of {[a.value for a in AssetClass]}")
            ac = None
        lon = lat = None
        try:
            lon, lat = float(row.get("lon", "")), float(row.get("lat", ""))
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                errs.append("lon/lat out of range")
        except ValueError:
            errs.append("lon/lat must be numbers (EPSG:4326, lon first)")
        if row.get("panchayat_id") and row["panchayat_id"] not in panchayats:
            errs.append(f"unknown panchayat_id {row['panchayat_id']}")
        inst = None
        if row.get("install_date"):
            try:
                inst = datetime.strptime(row["install_date"], "%Y-%m-%d").replace(tzinfo=UTC)
            except ValueError:
                errs.append("install_date must be YYYY-MM-DD")
        aid = None
        if row.get("id"):
            try:
                aid = uuid.UUID(row["id"])
                if aid in seen_ids or await s.get(Asset, aid) is not None:
                    errs.append(f"duplicate id {aid}")
                seen_ids.add(aid)
            except ValueError:
                errs.append("id must be a UUID")
        if errs:
            errors.append(ImportRowError(row=i, errors=errs))
            continue
        valid_rows.append(dict(asset_class=ac.value if ac else "", name=row["name"], lon=lon, lat=lat,
                               panchayat_id=row["panchayat_id"], install_date=inst,
                               source_type=row.get("source_type") or None, source_ref=row.get("source_ref") or None,
                               asset_id=aid))
    inserted = 0
    if not dry_run:
        taken: set[str] = set()
        for v in valid_rows:
            await create_asset(s, taken_codes=taken, **v)  # type: ignore[arg-type]
            inserted += 1
        await s.flush()
    return ImportReport(dry_run=dry_run, rows=n, valid=len(valid_rows), inserted=inserted, errors=errors)
