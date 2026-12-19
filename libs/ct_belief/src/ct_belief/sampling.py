"""OWNER: M2. Implements BeliefSampler (contracts/interfaces.py). Called by M3 for scenario worlds."""
import numpy as np
from civictrack_contracts.models import BeliefState


def draw(beliefs: list[BeliefState], n: int, seed: int) -> np.ndarray:
    """bool array (n, len(beliefs)). Beta(p*n_eff+1,(1-p)*n_eff+1) draw per object, then Bernoulli."""
    raise NotImplementedError("M2")
