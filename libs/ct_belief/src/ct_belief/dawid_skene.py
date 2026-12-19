"""OWNER: M2. Binary Dawid-Skene EM with hierarchical priors. Returns per-rater (tpr, fpr)."""
from collections.abc import Sequence


def fit(votes: Sequence[tuple[str, str, int]], prior_tpr: float = 0.8, prior_fpr: float = 0.25,
        prior_strength: float = 10.0, max_iter: int = 100) -> dict[str, tuple[float, float]]:
    """votes: (ticket_id, rater_id, v) with v=1 for 'works'."""
    raise NotImplementedError("M2")
