"""OWNER: M2. Full anytime-validity simulation for the audit certificate (M2-V11, paper figure).
10 000 runs per true false-closure rate mu; the bound is checked at EVERY stopping time n <= 300.
Valid <=> fraction of runs in which the bound EVER falls below mu is <= 5%."""
import json
import sys
import time

import numpy as np
from ct_belief.audit import bound_sequence_batch

RUNS, T = int(sys.argv[1]) if len(sys.argv) > 1 else 10_000, 300
out = {}
for mu in (0.01, 0.05, 0.20):
    t0 = time.time(); rng = np.random.default_rng(int(mu * 1000) + 7); violated = 0; widths = []
    for chunk in range(0, RUNS, 1000):
        x = (rng.random((min(1000, RUNS - chunk), T)) < mu).astype(float)
        ub = bound_sequence_batch(x)
        violated += int((ub < mu).any(axis=1).sum())
        widths.append(ub[:, [29, 99, 299]].mean(axis=0))
    w = np.mean(widths, axis=0)
    out[str(mu)] = dict(runs=RUNS, violation_rate=violated / RUNS, mean_bound_at_n30=float(w[0]), mean_bound_at_n100=float(w[1]),
                        mean_bound_at_n300=float(w[2]), seconds=round(time.time() - t0, 1))
    print(mu, out[str(mu)], flush=True)
json.dump(out, open("results/audit_coverage_full.json", "w"), indent=2)
