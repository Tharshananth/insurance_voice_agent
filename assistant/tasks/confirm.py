"""ConfirmTask: the scripted readback is heard in full, then the caller confirms or corrects ONE detail."""

from livekit.agents import AgentTask, RunContext, ToolError, function_tool

from assistant import scripted
from assistant.base import VoiceBehaviour, tracked
from assistant.calldata import CallData
from assistant.claim_fields import FIELDS, LABEL, apply_fields, too_many_attempts
from core.numbers import format_indian

INSTRUCTIONS = (
    "The caller has just heard a read-back of their claim details and was asked if everything is correct. "
    "If they say yes, call confirm_details. If they want to change something, call correct_detail with the field and "
    "their exact new words. Never read the details out yourself and never say the claim is filed. Keep replies to "
    "one short sentence."
)


def readback_text(data: CallData, language: str) -> str:
    """The exact readback sentence, built from CallData only."""
    member = data.member_name or data.holder_name
    text = scripted.line(
        scripted.READBACK, language,
        member=member, hospital=data.hospital_name, city=data.hospital_city,
        date=scripted.spoken_date(data.incident_date, language), incident=data.incident_description,
        amount=format_indian(data.bill_amount or 0),
    )
    data.allow_numbers(text)  # everything in the readback came from CallData
    return text


class ConfirmTask(VoiceBehaviour, AgentTask[str]):
    """Result: 'confirmed' | 'corrected' | 'failed'."""

    def __init__(self, backend, chat_ctx=None) -> None:
        kwargs = {"chat_ctx": chat_ctx} if chat_ctx is not None else {}
        super().__init__(
            instructions=INSTRUCTIONS,
            turn_handling={"endpointing": {"min_delay": 0.4, "max_delay": 2.0}},  # yes/no answers are short
            **kwargs,
        )
        self.backend = backend

    async def on_enter(self) -> None:
        data: CallData = self.session.userdata
        data.task = "confirm"
        data.event("task_start", name="confirm")
        data.readback_heard = False
        data.confirmed = False
        # Hard rule 5: the readback must be heard in full. If the caller talks over it, read it again.
        for _ in range(3):
            handle = self.session.say(readback_text(data, data.language), allow_interruptions=False)
            await handle
            if not handle.interrupted:
                data.readback_heard = True
                data.event("readback_heard")
                return
        data.event("readback_not_heard")
        data.event("gave_up")
        self.complete("failed")

    @function_tool()
    @tracked
    async def confirm_details(self, context: RunContext[CallData]) -> str | None:
        """Call when the caller says everything in the read-back is correct."""
        data = context.userdata
        if not data.readback_heard:
            raise ToolError("the read-back was not heard in full yet: wait")
        data.confirmed = True
        data.event("confirmed")
        self.complete("confirmed")
        return None  # the claim is filed and the claim ID spoken next, by code

    @function_tool()
    @tracked
    async def correct_detail(self, context: RunContext[CallData], field: str, new_value: str) -> str | None:
        """Fix ONE detail. field is one of: incident, incident_date, hospital_name, hospital_city, bill_amount.
        new_value = the caller's exact new words."""
        data = context.userdata
        if field not in FIELDS:
            raise ToolError(f"unknown field: use one of {', '.join(FIELDS)}")
        saved, problems = apply_fields(data, self.backend, {field: new_value})
        if problems:
            if too_many_attempts(data, problems):
                data.event("gave_up")
                self.complete("failed")
                return None
            raise ToolError(f"{LABEL[field]}: {problems[field]}")
        data.confirmed = False
        data.event("corrected", field=field)
        self.complete("corrected")  # the read-back is played again with the new value
        return None
