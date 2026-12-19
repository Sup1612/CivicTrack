"""OWNER: M2. Anytime-valid upper confidence bound on false-closure rate (betting confidence sequence).
Only AuditKind.RANDOM outcomes may be passed in."""
from civictrack_contracts.models import AuditCertificate


def upper_bound(n_audits: int, n_false: int, confidence: float = 0.95) -> float:
    raise NotImplementedError("M2")
