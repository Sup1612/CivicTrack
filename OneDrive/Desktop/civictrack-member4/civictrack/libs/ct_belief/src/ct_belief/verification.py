"""OWNER: M2. Sequential verification (spec: docs/members/MEMBER_2.md section 5.1).
L = logit(p_claim) + sum_i w_i * log(P(v_i|W)/P(v_i|B)) over EFFECTIVE votes (cluster-deduplicated).
close if sigmoid(L) >= 1-alpha ; reopen if sigmoid(L) <= beta ; else request more."""
from civictrack_contracts.models import VerificationDecision, VerificationInput


def evaluate(inp: VerificationInput) -> VerificationDecision:
    raise NotImplementedError("M2")
