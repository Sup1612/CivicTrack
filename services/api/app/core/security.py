"""OWNER: M1. JWT (access 15 min / refresh 7 d), argon2 passwords, role guards.
Token claims: sub (user id | rater id), role (Role enum), typ (access|refresh), kind (staff|citizen), device_id?"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from civictrack_contracts import Role
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError as JWTError

from app.core.config import settings

ALGO = "HS256"
_ph = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)

STAFF_ROLES = frozenset(r for r in Role if r not in (Role.CITIZEN,))
OFFICER_ROLES = (Role.DISPATCHER, Role.PANCHAYAT_OFFICER, Role.DISTRICT_OFFICER, Role.ADMIN)


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return _ph.verify(hashed, pw)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def create_token(sub: str, role: Role | str, *, typ: str = "access", kind: str = "staff",
                 extra: dict[str, Any] | None = None, ttl: timedelta | None = None) -> str:
    now = datetime.now(UTC)
    if ttl is None:
        ttl = timedelta(minutes=settings.jwt_access_min) if typ == "access" else timedelta(days=settings.jwt_refresh_days)
    claims: dict[str, Any] = {"sub": sub, "role": str(role), "typ": typ, "kind": kind,
                              "iat": int(now.timestamp()), "exp": int((now + ttl).timestamp()),
                              "jti": uuid.uuid4().hex}
    claims.update(extra or {})
    token: str = jwt.encode(claims, settings.jwt_secret, algorithm=ALGO)
    return token


def decode_token(token: str, typ: str = "access") -> dict[str, Any]:
    try:
        claims: dict[str, Any] = jwt.decode(token, settings.jwt_secret, algorithms=[ALGO])
    except JWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from e
    if claims.get("typ") != typ:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong token type")
    return claims


@dataclass(frozen=True)
class Principal:
    sub: str
    role: Role
    kind: str  # staff | citizen
    device_id: str | None = None
    panchayat_id: str | None = None
    block_id: str | None = None
    district_id: str | None = None

    @property
    def id(self) -> uuid.UUID:
        return uuid.UUID(self.sub)

    @property
    def is_staff(self) -> bool:
        return self.kind == "staff"

    @property
    def actor(self) -> str:
        return f"{self.role}:{self.sub}"


async def current_principal(request: Request,
                            cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    token = cred.credentials if cred else request.query_params.get("access_token")  # SSE (EventSource) fallback
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token",
                            headers={"WWW-Authenticate": "Bearer"})
    c = decode_token(token)
    try:
        role = Role(c["role"])
    except ValueError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unknown role") from e
    p = Principal(sub=c["sub"], role=role, kind=c.get("kind", "staff"), device_id=c.get("device_id"),
                  panchayat_id=c.get("panchayat_id"), block_id=c.get("block_id"), district_id=c.get("district_id"))
    request.state.principal = p
    return p


def require_roles(*roles: Role) -> Callable[..., Coroutine[Any, Any, Principal]]:
    """Dependency factory. ADMIN always passes."""
    allowed = set(roles) | {Role.ADMIN}

    async def guard(p: Principal = Depends(current_principal)) -> Principal:
        if p.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"role {p.role} not allowed")
        return p

    return guard


require_staff = require_roles(*STAFF_ROLES)
require_officer = require_roles(*OFFICER_ROLES)
