"""OWNER: M2. Discrete-event simulation of failures, tickets, technicians, citizens and verification (with ground truth).

Per asset (independent RNG stream, so results do not depend on iteration order elsewhere):
  Weibull failures -> delayed reports -> triage -> assignment -> repair (maybe fraudulent) -> CLAIMED_FIXED -> VERIFYING
  -> votes by heterogeneous raters (honest / always-works / spammers / bribed colluders) -> the REAL verification protocol
  (ct_belief, cold-start class priors, never the truth_* reliabilities) -> VERIFIED_CLOSED | REOPENED | UNVERIFIED_CLOSED.
`truth_*` fields exist for evaluation only and are never read by production code.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from civictrack_contracts.enums import VerificationAction, Vote
from civictrack_contracts.models import VerificationInput, VoteIn
from ct_belief.config import verification_config
from ct_belief.verification import evaluate

from .geography import Ids, r6

FAULTS = {"borewell": ["PUMP_FAILURE", "POWER_FAILURE", "SOURCE_DRY", "PAYMENT_MODULE"],
          "tank": ["SOURCE_DRY", "LEAK", "FILTER_RO", "PAYMENT_MODULE"],
          "pipeline": ["LEAK", "PUMP_FAILURE", "FILTER_RO", "VANDALISM"]}
SEVERITY = {"PUMP_FAILURE": 4, "POWER_FAILURE": 3, "PAYMENT_MODULE": 2, "FILTER_RO": 3, "SOURCE_DRY": 5, "LEAK": 3,
            "VANDALISM": 4, "OTHER": 2}
SLA_H = {5: 24, 4: 48, 3: 72, 2: 120, 1: 168}
SRC_FACTOR = {"borewell": 0.8, "tank": 1.2, "pipeline": 1.0}
START_DT = datetime(2026, 6, 1, tzinfo=UTC)


def iso(start: datetime, hours: float) -> str:
    return (start + timedelta(seconds=int(round(hours * 3600)))).strftime("%Y-%m-%dT%H:%M:%SZ")


def dist_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians((lat1 + lat2) / 2)); dy = (lat2 - lat1) * 110_540
    return math.hypot(dx, dy)


def _hash_row(row: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class _Sim:
    def __init__(self, cfg: dict[str, Any], seed: int, ids: Ids, static: dict[str, Any]):
        self.cfg, self.seed, self.ids, self.st = cfg, seed, ids, static
        self.start = datetime.fromisoformat(cfg["start"].replace("Z", "+00:00"))
        self.horizon_h = cfg["days"] * 24.0
        self.raters = static["raters"]; self.by_pan = static["raters_by_panchayat"]
        self.techs = static["technicians"]
        self.priors = verification_config().rater_class_priors
        self.tickets: list[dict[str, Any]] = []; self.evidence: list[dict[str, Any]] = []
        self.cycles: list[dict[str, Any]] = []; self.timelines: dict[str, list[dict[str, Any]]] = {}

    # ---------------------------------------------------------------- evidence helper
    def ev(self, key: str, kind: str, t_h: float, ticket_id: str, *, rater: dict | None, channel: str, geom: dict | None,
           vote: str | None, value: dict, integrity: float = 1.0, flags: list[str] | None = None,
           cluster: str | None = None) -> dict[str, Any]:
        row = dict(id=self.ids("evd", key), client_event_id=f"synth-{self.seed}-{key}", kind=kind, ticket_id=ticket_id,
                   asset_id=None, edge_id=None, cell_id=None, rater_id=rater["id"] if rater else None, channel=channel,
                   geom=geom, gps_accuracy_m=(15.0 if geom else None), t=iso(self.start, t_h), vote=vote, value=value,
                   media_ids=[], received_at=iso(self.start, t_h + 0.002), integrity_weight=r6(integrity),
                   flags=sorted(flags or []), cluster_key=cluster)
        row["hash"] = _hash_row(row)
        self.evidence.append(row)
        return row

    # ---------------------------------------------------------------- votes
    def gen_votes(self, rng, asset, reporter, tech, claim_t, truth_working: bool, scale: float) -> tuple[list[dict], int]:
        cfg = self.cfg
        pool = [i for i in self.by_pan[asset["panchayat_id"]] if self.raters[i]["id"] != reporter["id"]]
        mitras = [i for i in pool if self.raters[i]["cls"] == "water_mitra"]
        cands: list[tuple[dict, float, float, str]] = [(reporter, cfg["p_resp_reporter"], 10.0, "reporter")]
        for i in (rng.choice(pool, size=min(cfg["n_neighbours"], len(pool)), replace=False) if pool else []):
            cands.append((self.raters[int(i)], cfg["p_resp_neighbour"], 20.0, "neighbour"))
        if mitras:
            cands.append((self.raters[int(rng.choice(mitras))], cfg["p_resp_mitra"], 14.0, "mitra"))
        solicited = len(cands)
        out: list[dict] = []
        anger = 1.3 if not truth_working else 0.8
        for r, p0, mean_h, role in cands:
            if rng.random() >= min(p0 * cfg["response_scale"] * anger, 0.95):
                continue
            dt = rng.exponential(mean_h)
            if dt > cfg["window_h"]:
                continue
            kind = r["truth_kind"]
            if kind == "always_works":
                works = True
            elif kind == "spammer":
                works = bool(rng.random() < 0.5)
            else:
                works = bool(rng.random() < (r["truth_tpr"] if truth_working else r["truth_fpr"]))
            flags: list[str] = []; w = 1.0
            if rng.random() < cfg["p_remote"]:
                flags.append("remote_origin"); w = 0.3
            if role == "neighbour" and r["cluster_key"] == reporter["cluster_key"]:
                flags.append("reporter_linked")
            out.append(dict(rater=r, t=claim_t + dt, works=works, flags=flags, w=w, role=role))
        if cfg["collusion"] and tech["truth_colluding"]:
            used = {o["rater"]["id"] for o in out} | {reporter["id"]}
            free = [i for i in pool if self.raters[i]["id"] not in used]
            for _ in range(cfg["collusion_votes"]):
                if free and rng.random() < cfg["collusion_prob"]:
                    i = free.pop(int(rng.integers(len(free))))
                    out.append(dict(rater=self.raters[i], t=claim_t + rng.uniform(1, 12), works=True, flags=[], w=1.0, role="colluder"))
        if cfg["remote_spam"] and rng.random() < 0.5:
            for _ in range(2):
                r = self.raters[int(rng.integers(len(self.raters)))]
                out.append(dict(rater=r, t=claim_t + rng.uniform(1, 24), works=True, flags=["remote_origin"], w=0.3, role="spam"))
        out.sort(key=lambda o: (o["t"], o["rater"]["id"]))
        seen: set[str] = set(); uniq = []
        for o in out:
            if o["rater"]["id"] not in seen:
                seen.add(o["rater"]["id"]); uniq.append(o)
        return uniq, solicited

    # ---------------------------------------------------------------- one ticket (possibly several repair cycles)
    def run_ticket(self, rng, ai: int, k: int, asset: dict, fault: str, report_t: float, scale: float,
                   already_working: bool = False) -> tuple[dict[str, Any], float | None, float]:
        cfg = self.cfg
        tid = self.ids("ticket", f"{ai}-{k}")
        pan_r = self.by_pan[asset["panchayat_id"]] or list(range(len(self.raters)))
        reporter = self.raters[int(rng.choice(pan_r))]
        reach = asset["truth_reach"]
        chan_p = [0.15, 0.50, 0.35] if reach < 0.4 else [0.65, 0.20, 0.15]
        channel = str(rng.choice(["qr_pwa", "sms", "ivr"], p=chan_p))
        remote = rng.random() < cfg["p_remote"]
        geom = dict(lon=r6(asset["lon"] + rng.normal(0, 0.0003)), lat=r6(asset["lat"] + rng.normal(0, 0.0003)))
        key = f"{ai}-{k}"
        self.ev(f"{key}-rep", "citizen_report", report_t, tid, rater=reporter, channel=channel, geom=geom, vote=None,
                value=dict(fault_code=fault), integrity=0.3 if remote else 1.0, flags=["remote_origin"] if remote else [],
                cluster=reporter["cluster_key"])
        sev = SEVERITY[fault]
        history = [dict(state="REPORTED", at=iso(self.start, report_t))]
        t = report_t + rng.uniform(0.5, 2.0); history.append(dict(state="TRIAGED", at=iso(self.start, t)))
        near = sorted(self.techs, key=lambda x: dist_m(asset["lon"], asset["lat"], x["home"]["lon"], x["home"]["lat"]))[:3]
        tech = near[int(rng.integers(len(near)))]
        d_m = dist_m(asset["lon"], asset["lat"], tech["home"]["lon"], tech["home"]["lat"])
        t += rng.exponential(6.0); history.append(dict(state="ASSIGNED", at=iso(self.start, t)))
        escalation = 0; cycle = 0; paused = {"parts": 0.0, "budget": 0.0, "access": 0.0, "power": 0.0}
        working_now = already_working; restored_t: float | None = None; service_h = 0.0; work_total = 0.0; final_state = "UNVERIFIED_CLOSED"
        false_close: bool | None = None; closed_t = t
        while True:
            t += rng.exponential(2.0); history.append(dict(state="IN_REPAIR", at=iso(self.start, t)))
            work = rng.exponential(5.0) + d_m / 25_000.0
            u = rng.random(); delay = 0.0
            if u < 0.20: delay = rng.exponential(48.0); paused["parts"] += delay
            elif u < 0.25: delay = rng.exponential(72.0); paused["budget"] += delay
            elif u < 0.30: delay = rng.exponential(10.0); paused["access"] += delay
            elif u < 0.35: delay = rng.exponential(10.0); paused["power"] += delay
            service_h += work + delay; work_total += work
            claim_t = t + work + delay
            if not working_now:
                fraud = rng.random() < cfg["p_fraud"]
                working_now = (not fraud) and bool(rng.random() < cfg["p_fix"])
                if working_now:
                    restored_t = claim_t
            history.append(dict(state="CLAIMED_FIXED", at=iso(self.start, claim_t)))
            history.append(dict(state="VERIFYING", at=iso(self.start, claim_t)))
            self.ev(f"{key}-proof{cycle}", "technician_proof", claim_t, tid, rater=None, channel="api", geom=geom, vote=None,
                    value=dict(cycle=cycle, photo=True, parts=[] if delay < 1 else ["pump_seal"]), cluster=None)
            window_end = claim_t + cfg["window_h"]
            votes, solicited = self.gen_votes(rng, asset, reporter, tech, claim_t, working_now, 1.0)
            decision = "unverified"; decided_t = window_end
            cast: list[VoteIn] = []
            for vi, o in enumerate(votes):
                r = o["rater"]; tpr, fpr = self.priors[r["cls"]]
                self.ev(f"{key}-c{cycle}-v{vi}", "citizen_confirmation", o["t"], tid, rater=r, channel="qr_pwa", geom=geom,
                        vote="works" if o["works"] else "broken", value=dict(cycle=cycle), integrity=o["w"], flags=o["flags"],
                        cluster=r["cluster_key"])
                cast.append(VoteIn(rater_id=r["id"], value=Vote.WORKS if o["works"] else Vote.BROKEN, tpr=tpr, fpr=fpr,
                                   cluster_key=r["cluster_key"], integrity_weight=o["w"], flags=o["flags"],
                                   t=self.start + timedelta(hours=o["t"])))
                d = evaluate(VerificationInput(ticket_id=tid, p_claim=0.7, votes=cast, window_ends_at=self.start + timedelta(hours=window_end),
                                               now=self.start + timedelta(hours=o["t"])))
                if d.action == VerificationAction.CLOSE_VERIFIED:
                    decision, decided_t = "verified", o["t"]; break
                if d.action == VerificationAction.REOPEN_ESCALATE:
                    decision, decided_t = "reopen", o["t"]; break
            self.cycles.append(dict(ticket_id=tid, cycle=cycle, technician_id=tech["id"], claim_at=iso(self.start, claim_t),
                                    claim_h=r6(claim_t), window_end_h=r6(window_end), truth_working=working_now, p_claim=0.7,
                                    n_solicited=solicited, n_votes=len(votes), n_unanswered=solicited - len(votes),
                                    decision=decision, decided_h=r6(decided_t)))
            if decision == "reopen" and cycle < cfg["max_reopens"]:
                escalation += 1; cycle += 1
                history.append(dict(state="REOPENED", at=iso(self.start, decided_t)))
                t = decided_t + rng.exponential(4.0); history.append(dict(state="ASSIGNED", at=iso(self.start, t)))
                continue
            if decision == "verified":
                final_state = "VERIFIED_CLOSED"; closed_t = decided_t
            else:
                final_state = "UNVERIFIED_CLOSED"; closed_t = window_end if decision == "unverified" else decided_t
            history.append(dict(state=final_state, at=iso(self.start, closed_t)))
            false_close = not working_now
            break
        dominant = max(paused, key=lambda c: paused[c]); dc = dominant if paused[dominant] > 0 else "none"
        row = dict(id=tid, asset_id=asset["id"], fault_code=fault, severity=sev, opened_at=iso(self.start, report_t),
                   sla_deadline=iso(self.start, report_t + SLA_H[sev]), history=history, final_state=final_state,
                   escalation_level=escalation, delay_cause=dc, delay_hours={c: r6(v) for c, v in paused.items()},
                   technician_id=tech["id"], panchayat_id=asset["panchayat_id"], block_id=asset["block_id"],
                   distance_m=r6(d_m), service_h=r6(service_h), work_h=r6(work_total), pop_served=asset["hab_pop"], opened_h=r6(report_t),
                   closed_h=r6(closed_t), truth_false_close=false_close, truth_working_at_close=working_now)
        self.tickets.append(row)
        return row, (restored_t if working_now else None), closed_t

    # ---------------------------------------------------------------- one asset
    def run_asset(self, ai: int) -> None:
        cfg = self.cfg; a = self.st["assets"][ai]
        rng = np.random.default_rng([self.seed, 100 + ai])
        scale = cfg["failure_scale_days"] * SRC_FACTOR[a["source_type"]] * math.exp(-0.08 * a["age_years"]) * float(rng.normal(1, 0.08))
        reach = a["truth_reach"]; t_ok = 0.0; k = 0; tl: list[dict[str, Any]] = []
        while True:
            fail_t = t_ok + float(rng.weibull(cfg["failure_shape"])) * scale * 24.0
            if fail_t > self.horizon_h:
                break
            fault = str(rng.choice(FAULTS[a["source_type"]]))
            report_t = fail_t + min(float(rng.exponential(10.0 / reach)), 480.0)
            restored: float | None = None
            already = False
            while restored is None:
                row, restored, closed_t = self.run_ticket(rng, ai, k, a, fault, report_t, scale, already_working=already)
                k += 1
                if restored is None:
                    report_t = closed_t + min(float(rng.exponential(72.0 / reach)), 600.0)
                    if report_t > self.horizon_h + 14 * 24:
                        break
            tl.append(dict(fail_h=r6(fail_t), restored_h=(r6(restored) if restored is not None else None)))
            if restored is None:
                break
            t_ok = restored
        self.timelines[a["id"]] = tl


def simulate(cfg: dict[str, Any], seed: int, ids: Ids, static: dict[str, Any]) -> dict[str, Any]:
    s = _Sim(cfg, seed, ids, static)
    for ai in range(len(static["assets"])):
        s.run_asset(ai)
    s.tickets.sort(key=lambda r: (r["opened_h"], r["id"]))
    s.evidence.sort(key=lambda r: (r["t"], r["id"]))
    s.cycles.sort(key=lambda r: (r["claim_h"], r["ticket_id"], r["cycle"]))
    return dict(tickets=s.tickets, evidence=s.evidence, cycles=s.cycles, timelines=s.timelines)
