"""OWNER: M3. Repairs whose benefits depend on each other (spec 6.A, "Cascade repairs").

Clearing one culvert can be worth nothing while the next one is blocked, so F is not submodular and greedy has no
guarantee. Up to 14 candidates every combination is simulated and the best one is exact. Above that, CP-SAT solves a
simplified problem (single effects plus extra effects of known bundles) and the result is not proven to be the best.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray
from ortools.sat.python import cp_model

from ct_engine.exact import ExactResult, add_limits
from ct_engine.optimiser import Constraints, _check_inputs
from ct_engine.scenarios import TAIL, risk_adjusted

Floats = NDArray[np.float64]
Evaluate = Callable[[NDArray[np.bool_]], Floats]
"""(combinations x candidates) yes/no matrix -> benefit per (combination, scenario) compared with doing nothing."""
ENUMERATION_LIMIT = 14
_VALUE_TOTAL = 10**9


@dataclass
class _Store:
    """Simulated combinations, shared by all views of one objective. Key: bit i set = candidate i repaired."""

    evaluate: Evaluate
    n: int
    known: dict[int, Floats] = field(default_factory=dict)

    def ensure(self, keys: Iterable[int]) -> None:
        missing = sorted({k for k in keys if k not in self.known})
        if missing:
            values = self.evaluate(_to_rows(missing, self.n))
            self.known.update(zip(missing, np.asarray(values, dtype=np.float64), strict=True))


def _to_rows(keys: Sequence[int], n: int) -> NDArray[np.bool_]:
    return np.array([[k >> i & 1 for i in range(n)] for k in keys], dtype=bool).reshape(len(keys), n)


class CascadeObjective:
    """Supplies F(S) by simulation. Gains may be zero or negative, for example when water floods the next village."""

    submodular = False

    def __init__(
        self,
        candidate_ids: Sequence[str],
        evaluate: Evaluate,
        n_scenarios: int,
        bundles: Iterable[frozenset[str]] = (),
        rho: float = 0.0,
    ) -> None:
        """bundles: sets of candidates along one downstream path (see ct_flow.bundles)."""
        self.candidate_ids = tuple(candidate_ids)
        self.rho = rho
        self._index = {j: i for i, j in enumerate(self.candidate_ids)}
        self._store = _Store(evaluate, len(self.candidate_ids))
        self._store.known[0] = np.zeros(n_scenarios)
        self._columns: slice | None = slice(None)  # None = average over all scenarios
        self.bundles = sorted({self.key(b) for b in bundles}, key=lambda k: (k.bit_count(), k))
        self.enumerable = len(self.candidate_ids) <= ENUMERATION_LIMIT

    @property
    def n_scenarios(self) -> int:
        return len(self.values(0))

    def key(self, selected: Iterable[str]) -> int:
        return sum(1 << self._index[j] for j in set(selected))

    def values(self, key: int) -> Floats:
        if key not in self._store.known:
            self._store.ensure([key])
        all_scenarios = self._store.known[key]
        return all_scenarios.mean(keepdims=True) if self._columns is None else all_scenarios[self._columns]

    def prepare(self, keys: Iterable[int]) -> None:
        """Simulate many combinations in one go, which is much faster than one by one."""
        self._store.ensure(keys)

    def scenario_gain(self, selected: frozenset[str], candidate: str) -> Floats:
        base = self.key(selected)
        if base | 1 << self._index[candidate] not in self._store.known:
            # The optimiser is about to ask for every other candidate too.
            self.prepare([base, *(base | 1 << i for i in range(len(self.candidate_ids)))])
        return self.values(base | 1 << self._index[candidate]) - self.values(base)

    def gain(self, selected: frozenset[str], candidate: str) -> float:
        if self.rho == 0:
            return float(self.scenario_gain(selected, candidate).mean())
        before = self.benefit_by_scenario(tuple(selected))
        return risk_adjusted(before + self.scenario_gain(selected, candidate), self.rho) - risk_adjusted(
            before, self.rho
        )

    def benefit_by_scenario(self, selected: Sequence[str]) -> Floats:
        return self.values(self.key(selected))

    def solo_gains(self) -> Floats:
        self.prepare(1 << i for i in range(len(self.candidate_ids)))
        rows = [self.values(1 << i) for i in range(len(self.candidate_ids))]
        return np.array(rows).reshape(len(rows), self.n_scenarios)

    def for_scenario(self, z: int) -> "CascadeObjective":
        return self._view(slice(z, z + 1))

    def averaged(self) -> "CascadeObjective":
        return self._view(None)

    def _view(self, columns: slice | None) -> "CascadeObjective":
        view = CascadeObjective.__new__(CascadeObjective)
        view.__dict__.update(self.__dict__)
        view._columns, view.rho = columns, 0.0
        return view

    # ------------------------------------------------------------ solving
    def solve(self, cost: Mapping[str, float], limits: Constraints) -> ExactResult:
        _check_inputs(self.candidate_ids, cost, limits)
        if limits.min_spacing_m > 0:
            raise ValueError("spacing has no meaning for repairs")
        return self._solve_all(cost, limits) if self.enumerable else self._solve_bundles(cost, limits)

    def _solve_all(self, cost: Mapping[str, float], limits: Constraints) -> ExactResult:
        n = len(self.candidate_ids)
        bits = (np.arange(1 << n)[:, None] >> np.arange(n) & 1).astype(np.float64)
        price = bits @ np.array([cost[j] for j in self.candidate_ids], dtype=np.float64)
        allowed = price <= limits.budget
        if limits.max_items is not None:
            allowed &= bits.sum(axis=1) <= limits.max_items
        if limits.harm_cap is not None:
            harm = bits @ np.array([limits.harm.get(j, 0.0) for j in self.candidate_ids], dtype=np.float64)
            allowed &= harm <= limits.harm_cap + 1e-9
        keys = np.flatnonzero(allowed)
        self.prepare(keys.tolist())
        score = self._scores(keys)
        # Among equally good plans take the cheapest, so that no useless repair is bought.
        tied = keys[score >= score.max() - 1e-9 * max(1.0, abs(score.max()))]
        best = int(tied[np.lexsort((tied, price[tied]))[0]])
        value = risk_adjusted(self.values(best), self.rho)
        return ExactResult(self._names(best), value, value, True)

    def _scores(self, keys: NDArray[np.int64]) -> Floats:
        table = np.array([self.values(int(k)) for k in keys])
        mean = table.mean(axis=1)
        if self.rho == 0:
            return np.asarray(mean)
        count = max(1, int(np.ceil(round(TAIL * table.shape[1], 9))))
        worst = np.partition(table, count - 1, axis=1)[:, :count].mean(axis=1)
        return np.asarray(mean + self.rho * worst)

    def _solve_bundles(self, cost: Mapping[str, float], limits: Constraints) -> ExactResult:
        singles = [1 << i for i in range(len(self.candidate_ids))]
        self.prepare([*singles, *self.bundles])
        terms: dict[int, float] = {}
        for k in [*singles, *self.bundles]:  # smaller sets first: keep only what the bundle adds to its parts
            inside = sum(v for part, v in terms.items() if part & k == part)
            terms[k] = risk_adjusted(self.values(k), self.rho) - inside

        model = cp_model.CpModel()
        chosen = [model.new_bool_var(j) for j in self.candidate_ids]
        add_limits(model, chosen, self.candidate_ids, cost, limits)
        scale = _VALUE_TOTAL / max(sum(abs(v) for v in terms.values()), 1e-12)
        objective = []
        for k, v in terms.items():
            members = [x for i, x in enumerate(chosen) if k >> i & 1]
            if len(members) == 1:
                both = members[0]
            else:
                both = model.new_bool_var(f"bundle{k}")
                for x in members:
                    model.add(both <= x)
                model.add(both >= sum(members) - len(members) + 1)
            objective.append(round(v * scale) * both)
        model.maximize(sum(objective))
        solver = cp_model.CpSolver()
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 0
        solver.parameters.max_deterministic_time = 1.0
        status = solver.solve(model)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return ExactResult((), 0.0, float("inf"), False)
        best = sum(1 << i for i, x in enumerate(chosen) if solver.value(x))
        return ExactResult(self._names(best), risk_adjusted(self.values(best), self.rho), float("inf"), False)

    def _names(self, key: int) -> tuple[str, ...]:
        return tuple(j for i, j in enumerate(self.candidate_ids) if key >> i & 1)

    def shared_gains(self, selected: Sequence[str]) -> dict[str, Floats]:
        """Split the total benefit fairly: average gain over every rotation of the repair order.

        In a chain where all repairs are needed, the last one would otherwise get all the credit.
        """
        order = list(selected)
        total = {j: np.zeros(self.n_scenarios) for j in order}
        for start in range(len(order)):
            done: frozenset[str] = frozenset()
            for j in order[start:] + order[:start]:
                total[j] += self.scenario_gain(done, j) / len(order)
                done |= {j}
        return total
