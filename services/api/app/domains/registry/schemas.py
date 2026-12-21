"""OWNER: M1. Request/response shapes local to the registry. Wire DTOs shared across members come from
civictrack_contracts (AssetOut, TicketOut, ...); these are only M1-route-specific envelopes."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from civictrack_contracts import AssetClass, GeoPoint, Role
from pydantic import BaseModel, ConfigDict, Field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssetIn(_M):
    asset_class: AssetClass
    name: str = Field(min_length=1, max_length=200)
    geom: GeoPoint
    install_date: datetime | None = None
    panchayat_id: str
    source_type: str | None = None
    source_ref: str | None = None


class AssetPatch(_M):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    geom: GeoPoint | None = None
    install_date: datetime | None = None
    panchayat_id: str | None = None
    source_type: str | None = None
    source_ref: str | None = None


class AssetPage(_M):
    items: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


class ImportRowError(_M):
    row: int
    errors: list[str]


class ImportReport(_M):
    dry_run: bool
    rows: int
    valid: int
    inserted: int
    errors: list[ImportRowError]


class QrResolveOut(_M):
    asset_id: uuid.UUID
    short_code: str
    name: str
    asset_class: AssetClass
    panchayat_id: str
    open_ticket_id: uuid.UUID | None = None
    open_ticket_state: str | None = None


class QrBatchIn(_M):
    panchayat_ids: list[str] = Field(min_length=1, max_length=200)


class PassportOut(_M):
    asset: dict[str, Any]
    tickets: list[dict[str, Any]]
    parts: list[str]
    technicians: list[str]
    verification_outcomes: dict[str, int]
    downtime_h: float
    mtbf_h: float | None
    mttr_h: float | None
    recurring_failure: bool
    ledger_proofs: list[dict[str, Any]]
    reliability_source: str


# --------------------------------------------------------------------------------------------- auth
class LoginIn(_M):
    username: str
    password: str


class TokenOut(_M):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    role: Role
    sub: str


class RefreshIn(_M):
    refresh_token: str


class DeviceIn(_M):
    device_key: str = Field(min_length=16, max_length=200, description="random secret generated on first launch")
    panchayat_id: str | None = None
    preferred_lang: str = "kn"


class OtpRequestIn(_M):
    phone: str = Field(min_length=10, max_length=16)


class OtpVerifyIn(_M):
    phone: str = Field(min_length=10, max_length=16)
    otp: str = Field(min_length=4, max_length=8)
    device_key: str | None = Field(default=None, min_length=16, max_length=200)


class ConsentIn(_M):
    purpose: str = Field(pattern="^(report|signal_sample|photo)$")
    text_version: str = Field(min_length=1, max_length=20)


class ConsentOut(_M):
    id: uuid.UUID
    purpose: str
    given_at: datetime
    text_version: str
    revoked_at: datetime | None = None


class MeOut(_M):
    sub: str
    role: Role
    kind: str
    username: str | None = None
    full_name: str | None = None
    panchayat_id: str | None = None
    block_id: str | None = None
    district_id: str | None = None
    technician_id: uuid.UUID | None = None


class UserIn(_M):
    username: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=8, max_length=200)
    role: Role
    full_name: str = ""
    district_id: str | None = None
    block_id: str | None = None
    panchayat_id: str | None = None
    home: GeoPoint | None = None


class TechnicianIn(_M):
    name: str
    skills: list[str] = Field(default_factory=list)
    home: GeoPoint
    capacity: int = Field(default=4, ge=1, le=50)
    block_id: str | None = None
    user_id: uuid.UUID | None = None
