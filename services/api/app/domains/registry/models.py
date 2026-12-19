"""OWNER: M1. Registry + identity tables: districts, blocks, panchayats, users, devices, raters, consents, assets,
technicians, media_objects. Geometry: lon/lat floats here; PostGIS `geom` is a generated column (see migration)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Bytes, StrList, UtcDateTime, utcnow


class District(Base):
    __tablename__ = "districts"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))


class Block(Base):
    __tablename__ = "blocks"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    district_id: Mapped[str] = mapped_column(ForeignKey("districts.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))


class Panchayat(Base):
    __tablename__ = "panchayats"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    block_id: Mapped[str] = mapped_column(ForeignKey("blocks.id"), index=True)
    district_id: Mapped[str] = mapped_column(ForeignKey("districts.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))


class User(Base):
    """Staff accounts only (citizens are raters)."""

    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(120), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(String(40), index=True)
    full_name: Mapped[str] = mapped_column(String(200), default="")
    district_id: Mapped[str | None] = mapped_column(ForeignKey("districts.id"), nullable=True)
    block_id: Mapped[str | None] = mapped_column(ForeignKey("blocks.id"), nullable=True)
    panchayat_id: Mapped[str | None] = mapped_column(ForeignKey("panchayats.id"), nullable=True)
    home_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    home_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Rater(Base):
    """Pseudonymous citizen. Raw phone is AES-GCM encrypted (IVR callback); phone_hash is an epoch-salted HMAC."""

    __tablename__ = "raters"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    rater_class: Mapped[str] = mapped_column(String(40), default="citizen")  # citizen | water_mitra | ...
    phone_enc: Mapped[bytes | None] = mapped_column(Bytes, nullable=True)
    phone_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    phone_prefix: Mapped[str | None] = mapped_column(String(6), nullable=True)
    panchayat_id: Mapped[str | None] = mapped_column(ForeignKey("panchayats.id"), nullable=True)
    preferred_lang: Mapped[str] = mapped_column(String(5), default="kn")
    consent_publish: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    device_key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    rater_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("raters.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Consent(Base):
    __tablename__ = "consents"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    rater_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("raters.id"), nullable=True, index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id"), nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # report | signal_sample | photo
    given_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    text_version: Mapped[str] = mapped_column(String(20))
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    asset_class: Mapped[str] = mapped_column(String(30), index=True)
    name: Mapped[str] = mapped_column(String(200))
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    install_date: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    district_id: Mapped[str] = mapped_column(ForeignKey("districts.id"), index=True)
    block_id: Mapped[str] = mapped_column(ForeignKey("blocks.id"), index=True)
    panchayat_id: Mapped[str] = mapped_column(ForeignKey("panchayats.id"), index=True)
    source_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    short_code: Mapped[str] = mapped_column(String(6), unique=True)
    ivr_digits: Mapped[str] = mapped_column(String(6), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, onupdate=utcnow)


class Technician(Base):
    __tablename__ = "technicians"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    skills: Mapped[list[str]] = mapped_column(StrList, default=list)  # fault codes / asset classes
    home_lon: Mapped[float] = mapped_column(Float)
    home_lat: Mapped[float] = mapped_column(Float)
    capacity: Mapped[int] = mapped_column(Integer, default=4)
    block_id: Mapped[str | None] = mapped_column(ForeignKey("blocks.id"), nullable=True)
    spare_part_wait_h: Mapped[float] = mapped_column(Float, default=0.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class MediaObject(Base):
    __tablename__ = "media_objects"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | ready | rejected | deleted
    original_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    object_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    thumb_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    blurred: Mapped[bool] = mapped_column(Boolean, default=False)
    faces_blurred: Mapped[int] = mapped_column(Integer, default=0)
    exif_stripped: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("consents.id"), nullable=True, index=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
