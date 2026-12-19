"""OWNER: M1. Domain: ticketing. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/tickets", tags=["ticketing"])

@router.get("/{ticket_id}")
async def get_ticket(ticket_id: str):  # TODO(M1): real lookup; returns TicketOut
    return stub_fixture("ticket.claimed_fixed.json")

