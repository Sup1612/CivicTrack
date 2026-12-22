"""OWNER: M1. Domain: registry + identity.
Routes: /v1/auth/*, /v1/me, /v1/consents*, /v1/assets*, /v1/assets/{id}/passport, /v1/qr/*, /v1/districts,
/v1/panchayats, /v1/users, /v1/technicians."""
from __future__ import annotations

import io
import json
import secrets
import uuid
import zipfile
from pathlib import Path
from typing import Any

from civictrack_contracts import AssetClass, AssetOut, Role
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core.config import settings
from app.core.db import get_session, utcnow
from app.core.foreign_reads import asset_contexts
from app.core.redis import get_redis
from app.core.security import (
    OFFICER_ROLES,
    STAFF_ROLES,
    Principal,
    create_token,
    current_principal,
    decode_token,
    hash_password,
    require_roles,
    verify_password,
)
from app.domains.registry import qr as qrmod
from app.domains.registry.importer import import_csv
from app.domains.registry.models import (
    Asset,
    Block,
    Consent,
    Device,
    District,
    MediaObject,
    Panchayat,
    Rater,
    Technician,
    User,
)
from app.domains.registry.schemas import (
    AssetIn,
    AssetPage,
    AssetPatch,
    ConsentIn,
    ConsentOut,
    DeviceIn,
    ImportReport,
    LoginIn,
    MeOut,
    OtpRequestIn,
    OtpVerifyIn,
    PassportOut,
    QrBatchIn,
    QrResolveOut,
    RefreshIn,
    TechnicianIn,
    TokenOut,
    UserIn,
)
from app.domains.registry.service import RegistryError, asset_out, create_asset, passport

router = APIRouter()
auth = APIRouter(prefix="/auth", tags=["auth"])
assets = APIRouter(prefix="/assets", tags=["registry"])
qr = APIRouter(prefix="/qr", tags=["registry"])
admin = APIRouter(tags=["registry"])

require_registry_admin = require_roles(Role.DISTRICT_OFFICER, Role.PANCHAYAT_OFFICER)


# ============================================================================================ auth
def _staff_tokens(u: User) -> TokenOut:
    extra = {"panchayat_id": u.panchayat_id, "block_id": u.block_id, "district_id": u.district_id}
    return TokenOut(access_token=create_token(str(u.id), u.role, extra=extra),
                    refresh_token=create_token(str(u.id), u.role, typ="refresh", extra=extra),
                    role=Role(u.role), sub=str(u.id))


def _citizen_tokens(rater_id: uuid.UUID, device_id: uuid.UUID | None) -> TokenOut:
    extra = {"device_id": str(device_id)} if device_id else {}
    return TokenOut(access_token=create_token(str(rater_id), Role.CITIZEN, kind="citizen", extra=extra),
                    refresh_token=create_token(str(rater_id), Role.CITIZEN, typ="refresh", kind="citizen", extra=extra),
                    role=Role.CITIZEN, sub=str(rater_id))


@auth.post("/login", response_model=TokenOut)
async def login(body: LoginIn, s: AsyncSession = Depends(get_session)) -> TokenOut:
    u = (await s.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if u is None or not u.is_active or not verify_password(body.password, u.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad credentials")
    return _staff_tokens(u)


@auth.post("/refresh", response_model=TokenOut)
async def refresh(body: RefreshIn, s: AsyncSession = Depends(get_session)) -> TokenOut:
    c = decode_token(body.refresh_token, typ="refresh")
    if c.get("kind") == "citizen":
        return _citizen_tokens(uuid.UUID(c["sub"]), uuid.UUID(c["device_id"]) if c.get("device_id") else None)
    u = await s.get(User, uuid.UUID(c["sub"]))
    if u is None or not u.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user disabled")
    return _staff_tokens(u)


async def _device(s: AsyncSession, device_key: str, panchayat_id: str | None = None,
                  lang: str = "kn") -> tuple[Device, Rater]:
    kh = crypto.sha256_hex(device_key)
    d = (await s.execute(select(Device).where(Device.device_key_hash == kh))).scalar_one_or_none()
    if d is not None and d.rater_id is not None:
        r = await s.get(Rater, d.rater_id)
        assert r is not None
        r.last_seen_at = utcnow()
        return d, r
    r = Rater(id=uuid.uuid4(), panchayat_id=panchayat_id, preferred_lang=lang)
    s.add(r)
    await s.flush()
    if d is None:
        d = Device(id=uuid.uuid4(), device_key_hash=kh, rater_id=r.id)
        s.add(d)
    else:
        d.rater_id = r.id
    await s.flush()
    return d, r


@auth.post("/device", response_model=TokenOut, summary="Pseudonymous citizen identity from a device secret")
async def device_login(body: DeviceIn, s: AsyncSession = Depends(get_session)) -> TokenOut:
    if body.panchayat_id and await s.get(Panchayat, body.panchayat_id) is None:
        raise HTTPException(422, "unknown panchayat_id")
    d, r = await _device(s, body.device_key, body.panchayat_id, body.preferred_lang)
    await s.commit()
    return _citizen_tokens(r.id, d.id)


@auth.post("/otp/request")
async def otp_request(body: OtpRequestIn) -> dict[str, Any]:
    ph = crypto.phone_hash(body.phone)
    r = get_redis()
    if not await r.set(f"ct:otp:cool:{ph}", "1", ex=30, nx=True):
        raise HTTPException(429, "wait 30 seconds before requesting another OTP")
    otp = f"{secrets.randbelow(10**6):06d}"
    await r.set(f"ct:otp:{ph}", f"{otp}:0", ex=300)
    out: dict[str, Any] = {"sent": True, "expires_in_s": 300}
    if settings.env != "prod":
        out["dev_otp"] = otp  # sandbox only
    else:  # pragma: no cover
        from app.domains.channels.sms import get_gateway

        await get_gateway().send(body.phone, f"CivicTrack OTP {otp}")
    return out


@auth.post("/otp/verify", response_model=TokenOut)
async def otp_verify(body: OtpVerifyIn, s: AsyncSession = Depends(get_session)) -> TokenOut:
    ph = crypto.phone_hash(body.phone)
    r = get_redis()
    raw = await r.get(f"ct:otp:{ph}")
    raw = raw.decode() if isinstance(raw, bytes) else raw
    if not raw:
        raise HTTPException(401, "OTP expired")
    otp, tries = raw.split(":")
    if int(tries) >= 5:
        await r.delete(f"ct:otp:{ph}")
        raise HTTPException(401, "too many attempts")
    if not secrets.compare_digest(otp, body.otp):
        await r.set(f"ct:otp:{ph}", f"{otp}:{int(tries) + 1}", keepttl=True)
        raise HTTPException(401, "wrong OTP")
    await r.delete(f"ct:otp:{ph}")
    from app.domains.channels.service import rater_for_phone

    rater = await rater_for_phone(s, body.phone)
    dev_id = None
    if body.device_key:
        d, _ = await _device(s, body.device_key)
        d.rater_id = rater.id
        dev_id = d.id
    await s.commit()
    return _citizen_tokens(rater.id, dev_id)


@router.get("/me", response_model=MeOut, tags=["auth"])
async def me(p: Principal = Depends(current_principal), s: AsyncSession = Depends(get_session)) -> MeOut:
    if p.kind == "citizen":
        return MeOut(sub=p.sub, role=p.role, kind=p.kind)
    u = await s.get(User, p.id)
    tech = (await s.execute(select(Technician.id).where(Technician.user_id == p.id))).scalar_one_or_none()
    return MeOut(sub=p.sub, role=p.role, kind=p.kind, username=u.username if u else None,
                 full_name=u.full_name if u else None, panchayat_id=u.panchayat_id if u else p.panchayat_id,
                 block_id=u.block_id if u else p.block_id, district_id=u.district_id if u else p.district_id,
                 technician_id=tech)


# ============================================================================================ consents
def _consent_out(c: Consent) -> ConsentOut:
    return ConsentOut(id=c.id, purpose=c.purpose, given_at=c.given_at, text_version=c.text_version,
                      revoked_at=c.revoked_at)


@router.post("/consents", response_model=ConsentOut, status_code=201, tags=["auth"])
async def give_consent(body: ConsentIn, p: Principal = Depends(current_principal),
                       s: AsyncSession = Depends(get_session)) -> ConsentOut:
    if p.kind != "citizen":
        raise HTTPException(403, "consents are given by citizens")
    c = Consent(id=uuid.uuid4(), rater_id=p.id, device_id=uuid.UUID(p.device_id) if p.device_id else None,
                purpose=body.purpose, text_version=body.text_version)
    s.add(c)
    await s.commit()
    return _consent_out(c)


@router.get("/consents", response_model=list[ConsentOut], tags=["auth"])
async def my_consents(p: Principal = Depends(current_principal),
                      s: AsyncSession = Depends(get_session)) -> list[ConsentOut]:
    rows = (await s.execute(select(Consent).where(Consent.rater_id == p.id))).scalars().all()
    return [_consent_out(c) for c in rows]


@router.post("/consents/{consent_id}/revoke", response_model=ConsentOut, tags=["auth"])
async def revoke_consent(consent_id: uuid.UUID, p: Principal = Depends(current_principal),
                         s: AsyncSession = Depends(get_session)) -> ConsentOut:
    """Revocation deletes media under this consent and nulls location on signal-sample evidence.
    M3's signal_samples rows are cleared by M3 (DELETE /v1/reach/signal-samples?consent_id=, Issue needs:m3)."""
    from app.core.storage import get_storage
    from app.domains.channels.models import Evidence

    c = await s.get(Consent, consent_id)
    if c is None or (c.rater_id != p.id and p.role != Role.ADMIN):
        raise HTTPException(404, "consent not found")
    if c.revoked_at is None:
        c.revoked_at = utcnow()
        st = get_storage()
        for m in (await s.execute(select(MediaObject).where(MediaObject.consent_id == c.id))).scalars():
            for k in (m.original_key, m.object_key, m.thumb_key):
                if k:
                    st.delete(k)
            m.status, m.original_key, m.object_key, m.thumb_key = "deleted", None, None, None
        rows = (await s.execute(select(Evidence).where(Evidence.kind == "signal_sample",
                                                       Evidence.rater_id == c.rater_id))).scalars().all()
        for e in rows:
            if str((e.value or {}).get("consent_id")) == str(c.id):
                e.lon = e.lat = None  # evidence hash stays: it attests what was received, location now erased
        await s.commit()
    return _consent_out(c)


# ============================================================================================ assets
def _asset_dict(a: Asset) -> dict[str, Any]:
    return asset_out(a).model_dump(mode="json") | {"short_code": a.short_code}


@assets.get("", response_model=AssetPage)
async def list_assets(panchayat_id: str | None = None, block_id: str | None = None, district_id: str | None = None,
                      asset_class: AssetClass | None = None,
                      bbox: str | None = Query(None, description="minLon,minLat,maxLon,maxLat"),
                      q: str | None = Query(None, max_length=100), limit: int = Query(100, ge=1, le=1000),
                      offset: int = Query(0, ge=0), _: Principal = Depends(current_principal),
                      s: AsyncSession = Depends(get_session)) -> AssetPage:
    stmt = select(Asset)
    if panchayat_id:
        stmt = stmt.where(Asset.panchayat_id == panchayat_id)
    if block_id:
        stmt = stmt.where(Asset.block_id == block_id)
    if district_id:
        stmt = stmt.where(Asset.district_id == district_id)
    if asset_class:
        stmt = stmt.where(Asset.asset_class == asset_class.value)
    if q:
        stmt = stmt.where((Asset.name.ilike(f"%{q}%")) | (Asset.short_code == q.upper()))
    if bbox:
        try:
            x1, y1, x2, y2 = (float(v) for v in bbox.split(","))
        except ValueError as e:
            raise HTTPException(422, "bbox must be minLon,minLat,maxLon,maxLat") from e
        stmt = stmt.where(Asset.lon.between(x1, x2), Asset.lat.between(y1, y2))
    total = (await s.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
    rows = (await s.execute(stmt.order_by(Asset.name, Asset.id).limit(limit).offset(offset))).scalars().all()
    return AssetPage(items=[_asset_dict(a) for a in rows], total=int(total), limit=limit, offset=offset)


@assets.post("", response_model=AssetOut, status_code=201)
async def create(body: AssetIn, _: Principal = Depends(require_registry_admin),
                 s: AsyncSession = Depends(get_session)) -> AssetOut:
    try:
        a = await create_asset(s, asset_class=body.asset_class, name=body.name, lon=body.geom.lon, lat=body.geom.lat,
                               panchayat_id=body.panchayat_id, install_date=body.install_date,
                               source_type=body.source_type, source_ref=body.source_ref)
    except RegistryError as e:
        raise HTTPException(422, str(e)) from e
    await s.commit()
    return asset_out(a)


@assets.post("/import", response_model=ImportReport)
async def bulk_import(file: UploadFile = File(...), dry_run: bool = True,
                      _: Principal = Depends(require_registry_admin),
                      s: AsyncSession = Depends(get_session)) -> ImportReport:
    data = await file.read(settings.max_body_bytes * 10 + 1)
    if len(data) > settings.max_body_bytes * 10:
        raise HTTPException(413, "CSV too large")
    rep = await import_csv(s, data, dry_run=dry_run)
    if not dry_run:
        await s.commit()
    return rep


async def _asset_or_404(s: AsyncSession, asset_id: uuid.UUID) -> Asset:
    a = await s.get(Asset, asset_id)
    if a is None:
        raise HTTPException(404, "asset not found")
    return a


@assets.get("/{asset_id}", response_model=AssetOut)
async def get_asset(asset_id: uuid.UUID, _: Principal = Depends(current_principal),
                    s: AsyncSession = Depends(get_session)) -> AssetOut:
    return asset_out(await _asset_or_404(s, asset_id))


@assets.patch("/{asset_id}", response_model=AssetOut)
async def patch_asset(asset_id: uuid.UUID, body: AssetPatch, _: Principal = Depends(require_registry_admin),
                      s: AsyncSession = Depends(get_session)) -> AssetOut:
    a = await _asset_or_404(s, asset_id)
    data = body.model_dump(exclude_unset=True)
    if "geom" in data and data["geom"]:
        a.lon, a.lat = data["geom"]["lon"], data["geom"]["lat"]
    if data.get("panchayat_id"):
        p = await s.get(Panchayat, data["panchayat_id"])
        if p is None:
            raise HTTPException(422, "unknown panchayat_id")
        a.panchayat_id, a.block_id, a.district_id = p.id, p.block_id, p.district_id
    for k in ("name", "install_date", "source_type", "source_ref"):
        if k in data:
            setattr(a, k, data[k])
    await s.commit()
    return asset_out(a)


@assets.delete("/{asset_id}", status_code=204)
async def delete_asset(asset_id: uuid.UUID, _: Principal = Depends(require_roles(Role.DISTRICT_OFFICER)),
                       s: AsyncSession = Depends(get_session)) -> Response:
    from app.domains.ticketing.models import Ticket

    a = await _asset_or_404(s, asset_id)
    if (await s.execute(select(Ticket.id).where(Ticket.asset_id == a.id).limit(1))).first():
        raise HTTPException(409, "asset has ticket history; it cannot be deleted")
    await s.delete(a)
    await s.commit()
    return Response(status_code=204)


@assets.get("/{asset_id}/passport", response_model=PassportOut)
async def asset_passport(asset_id: uuid.UUID, _: Principal = Depends(require_roles(*STAFF_ROLES)),
                         s: AsyncSession = Depends(get_session)) -> PassportOut:
    return PassportOut(**await passport(s, await _asset_or_404(s, asset_id)))


# ============================================================================================ QR
async def _sticker(s: AsyncSession, a: Asset, ctx: Any = None) -> qrmod.StickerData:
    p = await s.get(Panchayat, a.panchayat_id)
    low = ctx is not None and ctx.reporting_reachability is not None and \
        ctx.reporting_reachability < settings.reachability_threshold
    return qrmod.StickerData(asset_id=a.id, name=a.name, asset_class=a.asset_class, short_code=a.short_code,
                             panchayat_name=p.name if p else a.panchayat_id, low_reachability=low,
                             spot_distance_m=ctx.spot_distance_m if ctx else None,
                             spot_lon=ctx.spot_lon if ctx else None, spot_lat=ctx.spot_lat if ctx else None)


@qr.get("/resolve/{token}", response_model=QrResolveOut, summary="PWA /r/<token> lookup (no auth needed)")
async def resolve(token: str, s: AsyncSession = Depends(get_session)) -> QrResolveOut:
    from app.domains.ticketing.service import open_ticket_for_asset

    try:
        aid = qrmod.parse_token(token)
    except qrmod.BadToken as e:
        raise HTTPException(404, "unknown QR code") from e
    a = await _asset_or_404(s, aid)
    t = await open_ticket_for_asset(s, a.id)
    return QrResolveOut(asset_id=a.id, short_code=a.short_code, name=a.name, asset_class=AssetClass(a.asset_class),
                        panchayat_id=a.panchayat_id, open_ticket_id=t.id if t else None,
                        open_ticket_state=t.state if t else None)


@qr.get("/code/{short_code}", response_model=QrResolveOut, summary="Lookup by 6-char short code")
async def by_code(short_code: str, s: AsyncSession = Depends(get_session)) -> QrResolveOut:
    a = (await s.execute(select(Asset).where(Asset.short_code == qrmod.normalise_short_code(short_code)))
         ).scalar_one_or_none()
    if a is None:
        raise HTTPException(404, "unknown code")
    return await resolve(qrmod.make_token(a.id), s)


@qr.post("/batch", summary="One A4 sticker PDF per panchayat (12 per page); zip if several panchayats")
async def batch(body: QrBatchIn, _: Principal = Depends(require_roles(*OFFICER_ROLES)),
                s: AsyncSession = Depends(get_session)) -> Response:
    pdfs: dict[str, bytes] = {}
    for pid in body.panchayat_ids:
        rows = (await s.execute(select(Asset).where(Asset.panchayat_id == pid).order_by(Asset.name))).scalars().all()
        if not rows:
            continue
        ctxs = await asset_contexts(s, [a.id for a in rows])
        pdfs[pid] = qrmod.sheet_pdf([await _sticker(s, a, ctxs.get(a.id)) for a in rows], title=f"Stickers {pid}")
    if not pdfs:
        raise HTTPException(404, "no assets in these panchayats")
    if len(pdfs) == 1:
        pid, pdf = next(iter(pdfs.items()))
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="stickers-{pid}.pdf"'})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for pid, pdf in pdfs.items():
            z.writestr(f"stickers-{pid}.pdf", pdf)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="stickers.zip"'})


@qr.get("/{asset_id}/link", summary="The signed URL a sticker's QR code carries (for rendering a QR image)")
async def qr_link(asset_id: uuid.UUID, _: Principal = Depends(require_roles(*STAFF_ROLES)),
                  s: AsyncSession = Depends(get_session)) -> dict[str, str]:
    a = await _asset_or_404(s, asset_id)
    return {"asset_id": str(a.id), "short_code": a.short_code, "token": qrmod.make_token(a.id),
            "url": qrmod.qr_url(a.id)}


@qr.get("/{asset_id}.pdf", summary="Single sticker PDF")
async def sticker(asset_id: uuid.UUID, _: Principal = Depends(require_roles(*STAFF_ROLES)),
                  s: AsyncSession = Depends(get_session)) -> Response:
    a = await _asset_or_404(s, asset_id)
    ctx = (await asset_contexts(s, [a.id])).get(a.id)
    return Response(qrmod.sticker_pdf(await _sticker(s, a, ctx)), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="sticker-{a.short_code}.pdf"'})


# ============================================================================================ geography / admin
REGION_FILE = Path(__file__).resolve().parents[5] / "config" / "region.json"


@admin.get("/region", summary="The deployment's region: name, map centre and boundary (no auth; used by both apps)")
async def region() -> dict[str, Any]:
    if not REGION_FILE.is_file():
        raise HTTPException(404, "no config/region.json")
    data: dict[str, Any] = json.loads(REGION_FILE.read_text(encoding="utf-8"))
    return data


@admin.get("/districts")
async def districts(_: Principal = Depends(current_principal),
                    s: AsyncSession = Depends(get_session)) -> list[dict[str, str]]:
    return [{"id": d.id, "name": d.name} for d in (await s.execute(select(District).order_by(District.name))).scalars()]


@admin.get("/panchayats")
async def panchayats(block_id: str | None = None, district_id: str | None = None,
                     _: Principal = Depends(current_principal),
                     s: AsyncSession = Depends(get_session)) -> list[dict[str, str]]:
    q = select(Panchayat)
    if block_id:
        q = q.where(Panchayat.block_id == block_id)
    if district_id:
        q = q.where(Panchayat.district_id == district_id)
    return [{"id": p.id, "name": p.name, "block_id": p.block_id, "district_id": p.district_id}
            for p in (await s.execute(q.order_by(Panchayat.name))).scalars()]


@admin.get("/blocks")
async def blocks(district_id: str | None = None, _: Principal = Depends(current_principal),
                 s: AsyncSession = Depends(get_session)) -> list[dict[str, str]]:
    q = select(Block) if not district_id else select(Block).where(Block.district_id == district_id)
    return [{"id": b.id, "name": b.name, "district_id": b.district_id} for b in (await s.execute(q)).scalars()]


@admin.post("/users", status_code=201)
async def create_user(body: UserIn, _: Principal = Depends(require_roles(Role.ADMIN)),
                      s: AsyncSession = Depends(get_session)) -> dict[str, str]:
    if (await s.execute(select(User.id).where(User.username == body.username))).first():
        raise HTTPException(409, "username taken")
    u = User(id=uuid.uuid4(), username=body.username, password_hash=hash_password(body.password),
             role=body.role.value, full_name=body.full_name, district_id=body.district_id, block_id=body.block_id,
             panchayat_id=body.panchayat_id, home_lon=body.home.lon if body.home else None,
             home_lat=body.home.lat if body.home else None)
    s.add(u)
    await s.commit()
    return {"id": str(u.id), "username": u.username, "role": u.role}


@admin.post("/technicians", status_code=201)
async def create_technician(body: TechnicianIn, _: Principal = Depends(require_roles(Role.DISTRICT_OFFICER,
                                                                                     Role.DISPATCHER)),
                            s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    t = Technician(id=uuid.uuid4(), name=body.name, skills=body.skills, home_lon=body.home.lon,
                   home_lat=body.home.lat, capacity=body.capacity, block_id=body.block_id, user_id=body.user_id)
    s.add(t)
    await s.commit()
    return {"id": str(t.id), "name": t.name}


@admin.get("/technicians")
async def list_technicians(_: Principal = Depends(require_roles(*STAFF_ROLES)),
                           s: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    from app.domains.ticketing.service import open_jobs

    out = []
    for t in (await s.execute(select(Technician).order_by(Technician.name))).scalars():
        out.append({"id": str(t.id), "name": t.name, "skills": t.skills, "capacity": t.capacity,
                    "open_jobs": await open_jobs(s, t.id), "home": {"lon": t.home_lon, "lat": t.home_lat},
                    "active": t.active, "block_id": t.block_id,
                    "user_id": str(t.user_id) if t.user_id else None})
    return out


router.include_router(auth)
router.include_router(assets)
router.include_router(qr)
router.include_router(admin)
