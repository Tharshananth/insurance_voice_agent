"""Run the actions a committed Proposal asked for. Returns slot updates to merge into the state."""

import logging

from mock_backend import MockBackend

from .file_claim import file_claim
from .tickets import callback_ticket, complaint_ticket

logger = logging.getLogger("claims-agent")


def run_actions(backend: MockBackend, call_id: str, slots: dict, actions: tuple) -> dict:
    updates: dict = {}
    for action in actions:
        try:
            if action == "file_claim":
                claim = file_claim(backend, call_id, slots)
                updates["claim_id"] = claim["claim_id"]
                backend.log_sms(call_id, slots["policy_number"], claim["claim_id"],
                                f"Your claim {claim['claim_id']} was registered. Final decision is made when it is assessed.")
            elif action == "callback_ticket":
                updates["ticket_id"] = callback_ticket(backend, call_id, slots)["ticket_id"]
            elif action == "complaint_ticket":
                updates["ticket_id"] = complaint_ticket(backend, call_id, slots)["ticket_id"]
            else:
                logger.warning("unknown action %s", action)
        except Exception:
            logger.exception("action %s failed", action)
    return updates
