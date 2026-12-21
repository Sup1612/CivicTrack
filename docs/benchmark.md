# M2 benchmark results

Reproduce the five-seed benchmark from the repository root with `PYTHONPATH=contracts/python:libs/ct_belief/src:libs/ct_synth/src python -m ct_synth.eval run --seed 42 --seeds 5 --out results`. The checked-in summary is `results/summary.json`; generated values are synthetic and are not estimates for a real district.

## Acceptance outcomes

- Protocol false-closure rate among verified tickets: 2.58% (95% interval 1.89–3.52%); median votes: 2.
- Claim-closes baseline: 21.3% (19.9–22.7%); protocol upper confidence limit is below its lower limit.
- Single-reporter baseline: 7.0% (5.9–8.0%); protocol upper limit is below its lower limit.
- Unweighted majority: protocol is no worse by more than 0.005 in any tested scenario and is significantly better under remote spam (protocol 3.86%, 2.90–4.82%; majority 7.53%, 6.43–8.62%). Under collusion both can be fooled; the protocol does not claim to solve collusion by voting alone.
- Certificate coverage passed the ≥95% target for each reported baseline/collusion closure population. In the 10,000-run anytime-valid simulation, the true rate was covered at every stopping time in 100%, 97.7%, and 96.5% of runs for rates 1%, 5%, and 20%.
- Failure-model concordance was 0.578 against a synthetic oracle ceiling of 0.584.

## Interpretation and limits

The benchmark supports superiority over claim-closes and single-reporter baselines in the evaluated synthetic setup. It does not support the original claim of a 1.5× improvement over majority voting on clean data: the protocol ties majority there. Its measured gains are fewer false reopens overall and a clear improvement under remote spam. Collusion can still fool both methods, so the independently sampled audit certificate is required to quantify the resulting error.

These measurements depend on the synthetic world, its calibrated rater behavior, and the listed five seeds. They are implementation acceptance results, not field validation. The checked-in JSON and figures are the source for precise per-scenario values.
