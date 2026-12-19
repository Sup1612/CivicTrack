"""EVENT CONTRACT. One Redis Stream `ct.events`; each message has fields: name, payload(json), event_id, occurred_at, trace_id.
Consumer groups: cg.m1 cg.m2 cg.m3 (M4 consumes via SSE from the API, not directly).
Naming: <aggregate>.<past_tense_verb>. Never add an event without updating EVENT_CONTRACT and docs/02_CONTRACTS.md."""
from enum import StrEnum

from .enums import Member


class EventName(StrEnum):
    REPORT_RECEIVED = "report.received"
    EVIDENCE_ADDED = "evidence.added"
    TICKET_OPENED = "ticket.opened"
    TICKET_STATE_CHANGED = "ticket.state_changed"
    TICKET_CLAIMED_FIXED = "ticket.claimed_fixed"
    TICKET_REASSIGNED = "ticket.reassigned"
    VERIFICATION_DECIDED = "verification.decided"
    SOLICITATION_RANKED = "solicitation.ranked"
    BELIEF_UPDATED = "belief.updated"
    AUDIT_SAMPLED = "audit.sampled"
    AUDIT_RECORDED = "audit.recorded"
    CERTIFICATE_PUBLISHED = "certificate.published"
    REACHABILITY_UPDATED = "reachability.updated"
    DECISION_CREATED = "decision.created"
    VOI_TASKS_PROPOSED = "voi.tasks_proposed"
    VOLUNTEER_TASK_COMPLETED = "volunteer_task.completed"


# name -> (producer, consumers, required payload keys)
EVENT_CONTRACT: dict[EventName, tuple[Member, tuple[Member, ...], tuple[str, ...]]] = {
    EventName.REPORT_RECEIVED: (Member.M1, (Member.M2, Member.M3), ("evidence_id", "asset_id", "channel")),
    EventName.EVIDENCE_ADDED: (Member.M1, (Member.M2, Member.M3), ("evidence_id", "kind", "target_kind", "target_id")),
    EventName.TICKET_OPENED: (Member.M1, (Member.M3,), ("ticket_id", "asset_id")),
    EventName.TICKET_STATE_CHANGED: (Member.M1, (Member.M2, Member.M3), ("ticket_id", "from_state", "to_state")),
    EventName.TICKET_CLAIMED_FIXED: (Member.M1, (Member.M2,), ("ticket_id", "asset_id", "technician_id", "window_ends_at")),
    EventName.TICKET_REASSIGNED: (Member.M1, (), ("ticket_id", "from_technician_id", "to_technician_id")),
    EventName.VERIFICATION_DECIDED: (Member.M2, (Member.M1,), ("ticket_id", "action", "p_good", "n_effective_votes")),
    EventName.SOLICITATION_RANKED: (Member.M2, (Member.M1,), ("ticket_id", "targets")),
    EventName.BELIEF_UPDATED: (Member.M2, (Member.M3,), ("object_kind", "object_id", "p_good")),
    EventName.AUDIT_SAMPLED: (Member.M2, (Member.M1,), ("audit_id", "ticket_id", "stratum")),
    EventName.AUDIT_RECORDED: (Member.M1, (Member.M2,), ("audit_id", "ticket_id", "still_broken")),
    EventName.CERTIFICATE_PUBLISHED: (Member.M2, (Member.M1,), ("scope", "upper_bound", "n_audits", "ledger_ref")),
    EventName.REACHABILITY_UPDATED: (Member.M3, (Member.M1,), ("asset_ids",)),
    EventName.DECISION_CREATED: (Member.M3, (Member.M1,), ("decision_id", "module", "ledger_ref")),
    EventName.VOI_TASKS_PROPOSED: (Member.M3, (Member.M1,), ("decision_id", "tasks")),
    EventName.VOLUNTEER_TASK_COMPLETED: (Member.M1, (Member.M2, Member.M3), ("task_id", "kind", "target_kind", "target_id")),
}
