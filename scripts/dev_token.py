"""OWNER: M1. Print a JWT for local work:  make dev-token ROLE=technician   (or: python scripts/dev_token.py dispatcher)
Staff tokens use a stable per-role UUID; seed users with the same ids exist after `make seed`.
Optional: --sub <uuid> --panchayat <id> --hours 12. Refuses to run with CT_ENV=prod."""
import argparse
import sys
import uuid
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from app.core.config import settings  # noqa: E402
from app.core.security import create_token  # noqa: E402
from civictrack_contracts import Role  # noqa: E402

SEED_USERNAME = {"admin": "admin", "dispatcher": "dispatcher", "district_officer": "district",
                 "panchayat_officer": "panchayat", "auditor": "auditor", "water_mitra": "mitra"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("role", nargs="?", default="dispatcher", choices=[r.value for r in Role])
    ap.add_argument("--sub")
    ap.add_argument("--panchayat")
    ap.add_argument("--hours", type=float, default=12)
    a = ap.parse_args()
    if settings.env == "prod":
        raise SystemExit("dev tokens are disabled in prod")
    role = Role(a.role)
    kind = "citizen" if role == Role.CITIZEN else "staff"
    sub = a.sub or str(uuid.uuid5(uuid.NAMESPACE_DNS, f"civictrack-{SEED_USERNAME.get(role.value, role.value)}"))
    extra = {"panchayat_id": a.panchayat} if a.panchayat else {}
    print(create_token(sub, role, kind=kind, extra=extra, ttl=timedelta(hours=a.hours)))


if __name__ == "__main__":
    main()
