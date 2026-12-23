"""ClaimDetailsTask: collect what happened, admission date, hospital (name + city) and bill amount."""

from dataclasses import dataclass

from livekit.agents import AgentTask, RunContext, ToolError, function_tool

from assistant.base import VoiceBehaviour, tracked
from assistant.calldata import CallData
from assistant.claim_fields import LABEL, apply_fields, missing_fields, too_many_attempts

INSTRUCTIONS = (
    "You collect reimbursement claim details on a phone call: why the patient was treated, date of admission, "
    "hospital name and city, total bill amount. Save whatever the caller says with record_claim_details, passing "
    "their exact words (never convert numbers or dates yourself). Ask only for what is still missing, one or two "
    "items at a time. If they are worried, one line of empathy first. Never say a claim will be paid or approved."
)


@dataclass
class ClaimDetailsResult:
    status: str  # complete | failed


class ClaimDetailsTask(VoiceBehaviour, AgentTask[ClaimDetailsResult]):
    def __init__(self, backend, chat_ctx=None) -> None:
        kwargs = {"chat_ctx": chat_ctx} if chat_ctx is not None else {}
        super().__init__(
            instructions=INSTRUCTIONS,
            turn_handling={"endpointing": {"min_delay": 1.2, "max_delay": 4.0}},  # amounts and dates (CLAUDE.md 6.6)
            **kwargs,
        )
        self.backend = backend

    async def on_enter(self) -> None:
        data: CallData = self.session.userdata
        data.task = "claim_details"
        data.event("task_start", name="claim_details")
        if not missing_fields(data):
            self.complete(ClaimDetailsResult("complete"))
            return
        self.session.generate_reply(
            instructions=f"{self.reply_language_instruction()} In one short sentence say you will take the claim "
                         "details, then ask what happened and when the patient was admitted.")

    @function_tool()
    @tracked
    async def record_claim_details(
        self, context: RunContext[CallData], incident: str = "", incident_date: str = "",
        hospital_name: str = "", hospital_city: str = "", bill_amount: str = "",
    ) -> str | None:
        """Save any of the claim details the caller just gave, each as their exact words. Leave the others empty.
        incident = only why the patient was treated (illness or accident), not the date or hospital."""
        data = context.userdata
        raw = {"incident": incident, "incident_date": incident_date, "hospital_name": hospital_name,
               "hospital_city": hospital_city, "bill_amount": bill_amount}
        saved, problems = apply_fields(data, self.backend, raw)
        data.event("claim_details", saved=saved, problems=list(problems))
        if problems and too_many_attempts(data, problems):
            data.event("gave_up")
            self.complete(ClaimDetailsResult("failed"))
            return None  # the main agent explains
        missing = missing_fields(data)
        if not problems and not missing:
            self.complete(ClaimDetailsResult("complete"))
            return None  # the readback (scripted) comes next
        parts = []
        if saved:
            parts.append("saved " + ", ".join(LABEL[f] for f in saved))
        for f, ask in problems.items():
            parts.append(f"{LABEL[f]}: {ask}")
        if missing:
            parts.append("still missing: " + ", ".join(LABEL[f] for f in missing))
        message = ". ".join(parts)
        if problems:
            raise ToolError(message)
        return message
