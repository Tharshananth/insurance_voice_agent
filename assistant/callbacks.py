"""Callback tickets created by code (hard rule 8: no endless loops) and the consent check for the LLM tool."""

from core.validators import parse_yes_no

from .calldata import CallData

_HUMAN_WORDS = ("human", "real person", "agent", "executive", "representative", "call me", "callback", "call back",
                "talk to someone", "speak to someone", "insaan", "आदमी", "इंसान", "कॉलबैक", "மனிதர்", "நபர்",
                "கால்பேக்", "கால் பேக்", "திரும்ப அழை")


def make_callback(data: CallData, backend, reason: str) -> str:
    """Idempotent: the same call and reason give the same ticket."""
    ticket = backend.create_ticket("callback", data.call_id, data.policy_number, (reason or "")[:200])
    if ticket["ticket_id"] not in data.tickets:
        data.tickets.append(ticket["ticket_id"])
    data.actions_done.update({"callback", "ticket"})
    data.allow_numbers(ticket["ticket_id"])
    data.event("ticket", ticket=ticket["ticket_id"])
    return ticket["ticket_id"]


def caller_consented(text: str) -> bool:
    """Code decides whether the caller agreed to a callback: a short yes, or they asked for a person themselves.
    "Yeah, my policy number is ..." is not consent."""
    low = (text or "").lower()
    if any(w in low for w in _HUMAN_WORDS):
        return True
    words = low.split()
    if len(words) <= 4:
        return parse_yes_no(text) == "yes"
    # a longer answer ("Aama, please arrange the callback ...") counts when it opens with a yes and carries no ID
    return (len(words) <= 16 and parse_yes_no(" ".join(words[:2])) == "yes"
            and not any(c.isdigit() for c in low) and "policy" not in low and "பாலிசி" not in low)
