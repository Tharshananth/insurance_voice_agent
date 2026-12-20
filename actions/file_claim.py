"""File a claim. Idempotent (hard rule 6): the same key always returns the same claim."""

from datetime import date

from mock_backend import MockBackend


def idempotency_key(call_id: str, policy_number: str, claim_type: str = "reimbursement") -> str:
    return f"{call_id}|{policy_number}|{claim_type}"


def file_claim(backend: MockBackend, call_id: str, slots: dict) -> dict:
    """Needs a confirmed readback: the caller of this function (the CONFIRM 'yes' action) guarantees that."""
    policy_number = slots["policy_number"]
    bills = list(slots.get("bills") or ())
    record = {
        "policy_number": policy_number,
        "member_id": slots.get("member_id", ""),
        "claim_type": "reimbursement",
        "incident_description": slots.get("incident_description", ""),
        "incident_date": slots.get("incident_date", ""),
        "hospital_id": slots.get("hospital_id"),
        "hospital_name": slots.get("hospital_name", ""),
        "hospital_city": slots.get("hospital_city", ""),
        "claimed_amount": sum(bills),
        "bills": bills,
        "documents_received": list(slots.get("documents") or ()),
        "filed_on": date.today().isoformat(),
        "call_id": call_id,
    }
    return backend.file_claim(idempotency_key(call_id, policy_number), record)
