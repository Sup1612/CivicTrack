"""OWNER: M2. Paper figures (matplotlib, Agg)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

COL = {"protocol": "#1C7A66", "majority_unweighted": "#C98700", "single_reporter": "#BF3F2B", "claim_closes": "#8A97A6", "protocol_ds": "#2D7396"}


def verification_tradeoff(res: dict[str, Any], out: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    for pol in ("protocol", "majority_unweighted"):
        pts = [c for c in res["curve"] if c["policy"] == pol and c["false_close_among_verified"] is not None]
        ax.plot([p["verified_close_share"] for p in pts], [p["false_close_among_verified"] for p in pts], "-o", color=COL[pol], label=pol)
    for pol in ("single_reporter", "claim_closes"):
        p = [c for c in res["curve"] if c["policy"] == pol][0]
        ax.plot([p["verified_close_share"]], [p["false_close_among_verified"]], "s", ms=9, color=COL[pol], label=pol)
    ax.set_xlabel("share of claims reaching a verified closure"); ax.set_ylabel("false closures among verified")
    ax.set_title("Verification: false closures vs coverage"); ax.legend(frameon=False); ax.grid(alpha=.25)
    fig.tight_layout(); fig.savefig(out, dpi=150); plt.close(fig)


def certificate_tightness(curve: dict[str, Any], out: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    ax.plot(curve["n"], curve["anytime"], color="#1C7A66", label="anytime-valid betting bound")
    ax.plot(curve["n"], curve["clopper_pearson"], "--", color="#2D7396", label="exact bound, fixed n (not anytime-valid)")
    ax.plot(curve["n"], curve["running_rate"], ":", color="#8A97A6", label="observed rate")
    ax.axhline(curve["true_rate"], color="#BF3F2B", lw=1, label="true false-closure rate")
    ax.set_ylim(0, 0.6); ax.set_xlabel("audits (n)"); ax.set_ylabel("95% upper bound"); ax.set_title("Audit certificate tightens as audits accumulate")
    ax.legend(frameon=False, fontsize=8); ax.grid(alpha=.25); fig.tight_layout(); fig.savefig(out, dpi=150); plt.close(fig)


def collusion(cert_base: dict[str, Any], cert_coll: dict[str, Any], out: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    names = ["baseline", "collusion"]
    true = [c["populations"]["verified_closures"]["mean_true_false_closure_rate"] for c in (cert_base, cert_coll)]
    ub = [c["populations"]["verified_closures"]["mean_upper_bound"] for c in (cert_base, cert_coll)]
    x = range(2)
    ax.bar([i - .18 for i in x], true, .36, color="#BF3F2B", label="true false-closure rate (verified closures)")
    ax.bar([i + .18 for i in x], ub, .36, color="#1C7A66", label="certificate upper bound (mean)")
    ax.axhline(0.05, color="k", ls=":", lw=1, label="alpha = 0.05 design target")
    ax.set_xticks(list(x)); ax.set_xticklabels(names); ax.set_title("Collusion fools the posterior, not the certificate")
    ax.legend(frameon=False, fontsize=8); fig.tight_layout(); fig.savefig(out, dpi=150); plt.close(fig)


def bars(d: dict[str, dict[str, float]], key: str, title: str, ylabel: str, out: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    names = list(d); ax.bar(names, [d[n][key] for n in names], color="#2D7396")
    ax.set_title(title); ax.set_ylabel(ylabel); ax.grid(axis="y", alpha=.25); fig.tight_layout(); fig.savefig(out, dpi=150); plt.close(fig)
