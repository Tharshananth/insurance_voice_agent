"""Callback and complaint tickets (mock)."""

from mock_backend import MockBackend


def callback_ticket(backend: MockBackend, call_id: str, slots: dict) -> dict:
    return backend.create_ticket("callback", call_id, slots.get("policy_number", ""), slots.get("ticket_note", ""))


def complaint_ticket(backend: MockBackend, call_id: str, slots: dict) -> dict:
    return backend.create_ticket("complaint", call_id, slots.get("policy_number", ""),
                                 slots.get("complaint_text", ""))
