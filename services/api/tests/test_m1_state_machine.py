"""M1-V10: Hypothesis RuleBasedStateMachine over the ticket state machine (the exact `apply` the service uses).
Invariants (§5.5): only listed transitions; UNVERIFIED_CLOSED never becomes verified; terminal states are final;
sla_deadline never moves later (reopen keeps the clock); escalation_level only grows (cap 3); exactly one
event row per successful transition; illegal events leave the ticket untouched.
Run:  pytest -m m1 -k state_machine   (1000 examples)"""
import copy
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.domains.ticketing import sla
from app.domains.ticketing.state_machine import (
    TERMINAL,
    TRANSITIONS,
    Ev,
    GuardFailed,
    IllegalTransition,
    apply,
)
from civictrack_contracts import DelayCause
from civictrack_contracts import TicketState as S
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

pytestmark = pytest.mark.m1
T0 = datetime(2026, 12, 18, 6, tzinfo=UTC)
TECHS = [uuid.UUID(int=i + 1) for i in range(3)]


@dataclass
class FakeTicket:
    state: Any = None
    fault_code: str = "PUMP_FAILURE"
    severity: int = 4
    priority: float = 1.0
    opened_at: Any = None
    sla_deadline: Any = None
    stage: str = "triage"
    stage_deadline: Any = None
    escalation_level: int = 0
    overdue: bool = False
    delay_cause: str = "none"
    delay_reason: Any = None
    delay_started_at: Any = None
    paused_h: float = 0.0
    delay_hours_by_cause: dict = field(default_factory=dict)
    assigned_technician_id: Any = None
    claimed_by_technician_id: Any = None
    triaged_at: Any = None
    assigned_at: Any = None
    accepted_at: Any = None
    claimed_at: Any = None
    window_ends_at: Any = None
    closed_at: Any = None


class TicketMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.t = FakeTicket()
        self.now = T0
        apply(self.t, Ev.OPEN, self.now)
        self.events = [(None, S.REPORTED)]
        self.first_deadline = self.t.sla_deadline
        self.max_escalation = 0
        self.ever_unverified = False

    @rule(hours=st.floats(min_value=0, max_value=200, allow_nan=False))
    def tick(self, hours: float) -> None:
        self.now += timedelta(hours=hours)

    @rule(ev=st.sampled_from(list(Ev)), tech=st.sampled_from(TECHS + [None]), cap=st.booleans(),
          photo=st.booleans(), geo=st.booleans())
    def fire(self, ev: Ev, tech: Any, cap: bool, photo: bool, geo: bool) -> None:
        before = copy.deepcopy(self.t)
        frm = S(self.t.state)
        try:
            f, to = apply(self.t, ev, self.now, technician_id=tech, has_capacity=cap, has_photo=photo,
                          has_geotag=geo, window_h=72)
        except (IllegalTransition, GuardFailed):
            assert self.t == before, "a rejected event must not mutate the ticket"
            return
        assert (frm, ev) in TRANSITIONS and TRANSITIONS[(frm, ev)] == to
        assert f == frm
        self.events.append((frm, to))
        if to == S.UNVERIFIED_CLOSED:
            self.ever_unverified = True
        if ev == Ev.CLAIM:
            assert photo and geo
        if ev in (Ev.ASSIGN, Ev.REASSIGN, Ev.REOPEN_ASSIGN):
            assert cap and tech is not None

    @precondition(lambda self: self.t.state == S.IN_REPAIR.value)
    @rule(cause=st.sampled_from(list(DelayCause)))
    def delay(self, cause: DelayCause) -> None:
        sla.set_delay_cause(self.t, cause, "reason" if cause != DelayCause.NONE else None, self.now)

    @invariant()
    def deadline_never_moves(self) -> None:
        assert self.t.sla_deadline == self.first_deadline

    @invariant()
    def escalation_monotone(self) -> None:
        assert 0 <= self.t.escalation_level <= sla.MAX_ESCALATION
        assert self.t.escalation_level >= self.max_escalation
        self.max_escalation = self.t.escalation_level

    @invariant()
    def unverified_is_final(self) -> None:
        if self.ever_unverified:
            assert self.t.state == S.UNVERIFIED_CLOSED.value

    @invariant()
    def terminal_is_final(self) -> None:
        terms = [i for i, (_, to) in enumerate(self.events) if to in TERMINAL]
        if terms:
            assert terms[0] == len(self.events) - 1, "no transition after a terminal state"

    @invariant()
    def history_is_a_path(self) -> None:
        for (_, a), (b, _) in zip(self.events, self.events[1:], strict=False):
            assert a == b

    @invariant()
    def paused_never_negative(self) -> None:
        assert self.t.paused_h >= 0


TicketMachine.TestCase.settings = settings(max_examples=1000, stateful_step_count=30, deadline=None,
                                           suppress_health_check=[HealthCheck.too_slow])
test_state_machine = TicketMachine.TestCase


def test_state_machine_table_is_exactly_the_spec():
    expected = {
        (None, Ev.OPEN): S.REPORTED, (S.REPORTED, Ev.TRIAGE): S.TRIAGED, (S.TRIAGED, Ev.ASSIGN): S.ASSIGNED,
        (S.ASSIGNED, Ev.ACCEPT): S.IN_REPAIR, (S.ASSIGNED, Ev.REASSIGN): S.ASSIGNED,
        (S.IN_REPAIR, Ev.CLAIM): S.CLAIMED_FIXED, (S.CLAIMED_FIXED, Ev.START_VERIFY): S.VERIFYING,
        (S.VERIFYING, Ev.VERIFY_CLOSE): S.VERIFIED_CLOSED, (S.VERIFYING, Ev.VERIFY_REOPEN): S.REOPENED,
        (S.VERIFYING, Ev.WINDOW_EXPIRE): S.UNVERIFIED_CLOSED, (S.REOPENED, Ev.REOPEN_ASSIGN): S.ASSIGNED,
    }
    assert TRANSITIONS == expected
    assert not any(frm in TERMINAL for frm, _ in TRANSITIONS)


def test_reopen_keeps_clock_and_escalates_v11():
    t = FakeTicket()
    apply(t, Ev.OPEN, T0)
    dl = t.sla_deadline
    for ev, kw in [(Ev.TRIAGE, {}), (Ev.ASSIGN, {"technician_id": TECHS[0]}), (Ev.ACCEPT, {}),
                   (Ev.CLAIM, {"has_photo": True, "has_geotag": True}), (Ev.START_VERIFY, {}),
                   (Ev.VERIFY_REOPEN, {})]:
        apply(t, ev, T0 + timedelta(hours=5), **kw)
    assert t.state == S.REOPENED and t.escalation_level == 1 and t.sla_deadline == dl
    apply(t, Ev.REOPEN_ASSIGN, T0 + timedelta(hours=6), technician_id=TECHS[1])
    assert t.state == S.ASSIGNED and t.sla_deadline == dl


def test_window_expire_guard():
    t = FakeTicket()
    apply(t, Ev.OPEN, T0)
    for ev, kw in [(Ev.TRIAGE, {}), (Ev.ASSIGN, {"technician_id": TECHS[0]}), (Ev.ACCEPT, {}),
                   (Ev.CLAIM, {"has_photo": True, "has_geotag": True}), (Ev.START_VERIFY, {})]:
        apply(t, ev, T0, **kw)
    with pytest.raises(GuardFailed):
        apply(t, Ev.WINDOW_EXPIRE, T0 + timedelta(hours=71))
    apply(t, Ev.WINDOW_EXPIRE, T0 + timedelta(hours=72))
    assert t.state == S.UNVERIFIED_CLOSED
    with pytest.raises(IllegalTransition):
        apply(t, Ev.VERIFY_CLOSE, T0 + timedelta(hours=73))
