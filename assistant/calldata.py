"""CallData: everything we know about the call. Lives in session.userdata. Only code (through tools) writes here."""

import time
import uuid
from dataclasses import dataclass, field


@dataclass
class CallData:
    call_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    language: str = "en"  # language of the caller's last utterance: en | hi | ta | mixed (Hinglish)
    stt_tag: str = ""  # raw language tag of the last transcript, e.g. "ta-IN"
    voice_language: str = "en"  # language the TTS voice is set to
    actions_done: set = field(default_factory=set)  # what tools really did: callback, ticket, ... (guardrail B)
    reason: str = ""  # file_claim | claim_status | question | complaint | other
    task: str = "main"  # which task is speaking now (tags logs)
    verified: bool = False
    policy_number: str = ""
    holder_name: str = ""
    member_name: str = ""
    member_relation: str = ""
    incident_description: str = ""
    incident_date: str = ""
    hospital_name: str = ""
    hospital_city: str = ""
    hospital_network: bool | None = None
    bill_amount: int | None = None
    attempts: dict = field(default_factory=dict)  # field name -> failed tries
    readback_heard: bool = False
    confirmed: bool = False
    claim_id: str = ""
    # Numbers the agent may say: filled by tools from real data. 112 is the emergency number.
    allowed_numbers: set = field(default_factory=lambda: {112})
    tickets: list = field(default_factory=list)
    events: list = field(default_factory=list)  # for the live actions panel later
    guardrail_log: list = field(default_factory=list)  # every replaced sentence
    started: float = field(default_factory=time.time)

    def event(self, kind: str, **info) -> None:
        self.events.append({"t": round(time.time() - self.started, 2), "kind": kind, "task": self.task, **info})
