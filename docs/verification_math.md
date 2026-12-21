# Verification and audit math (M2)

## Belief updates and votes

Votes are mapped from evidence through `libs/ct_belief/src/ct_belief/evidence_map.py`. The verification protocol combines vote likelihoods using the configured rater reliability and integrity weights, then compares the posterior probability that the repair is sound (`p_good`) with the configured close/reopen thresholds. A minimum effective-vote requirement prevents one person from closing a ticket. Silence is not a positive vote; unanswered solicitations are tracked separately and can trigger additional solicitation rather than being treated as evidence.

The posterior is conditional on the rater and evidence model being adequate. It is not a model-free guarantee of the district's actual false-closure rate. Audit certificates provide that separate population-level check.

## Dawid–Skene reliability

The Dawid–Skene EM fit estimates each rater's true-positive and false-positive rates from repeated labels, with priors and optional audited-label clamps. A label-switch guard keeps the useful class orientation (`tpr > fpr`). An estimated gap `tpr - fpr < 0.25` marks a rater uninformative. In the measured synthetic setup this catches all always-works raters and flags about 2% of honest raters. Recovery RMSE below 0.05 needs roughly 200 votes per rater; compare fitted estimates against an oracle on the same sample size rather than expecting a fixed RMSE at tiny samples.

## Audit sampling and anytime-valid certificate

Only randomly sampled audits (`audit_kind=random`) enter a certificate. Targeted or value-of-information audits are stored but excluded because their selection is informative. The sampler selects each eligible closure with a recorded Bernoulli fraction and records the seed, pool size, selection count, time, and ledger reference in `audit_sample_runs`.

For audited closure `i`, let `X_i=1` when it is still broken and `0` otherwise. The certificate reports an anytime-valid 95% upper confidence sequence bound for the false-closure rate `mu=P(X_i=1)`, using the betting confidence-sequence method implemented in `ct_belief.audit`. It remains valid under optional stopping: looking after each audit does not invalidate the stated coverage, provided the audit sample follows the recorded random design. At `n=0`, the bound is 1.0. The bound is not expected to equal a fixed-sample Clopper–Pearson interval; the anytime-valid bound is wider to account for repeated looks.

In the 10,000-run simulation with checks at every stopping time up to 300, the bound crossed below the true rate in 0%, 2.3%, and 3.5% of runs for true rates 1%, 5%, and 20%, respectively. All are below the 5% error budget. With 2 false closures in 84 audits, the exact fixed-sample upper bound is about 7.3%, while the anytime-valid bound is about 9.9%. Under collusion, the posterior's false-verified rate rose to about 7.3%; the certificate remained calibrated and its bound rose accordingly.

Certificates are separate for each scope, population, and sequence. A rolling time window must start a distinct sequence; do not splice it into an existing sequence. Only `verified_closures`, `unverified_closures`, or `all_closures` population members explicitly selected by the endpoint are counted.

## Belief sampling and shrinkage

For a belief mean `p` and effective sample size `n_eff`, scenario draws use a mean-preserving Beta distribution with `kappa=n_eff+2`, `alpha=p*kappa`, and `beta=(1-p)*kappa`. Thus `E[p_draw]=p`, while uncertainty narrows as effective evidence grows. Optional Gaussian-copula correlation groups share a latent factor for related objects.

Technician scores shrink toward the block mean with prior strength `S=10`. At sample size `n`, the remaining fraction of the unshrunk deviation is `n/(n+S)`; small samples are therefore explicitly uncertain rather than treated as precise rankings.

## Failure-model target

The Weibull AFT failure model is evaluated by held-out concordance against the generator's true Weibull scale ranking. The generator oracle achieved 0.584 concordance, so the acceptance target is at least 0.55 and within 0.05 of that oracle, not an unattainable universal 0.65 threshold.
