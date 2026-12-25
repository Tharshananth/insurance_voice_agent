"""VerifyIdentityTask: policy number + policyholder date of birth, then (if asked) the family member."""

from dataclasses import dataclass
from datetime import date

from livekit.agents import AgentTask, RunContext, ToolError, function_tool

from assistant.base import VoiceBehaviour, tracked
from assistant.calldata import CallData
from core.validators import match_member, parse_date, parse_policy_number

MAX_ATTEMPTS = 3

INSTRUCTIONS = (
    "You verify the caller's identity on a phone call: policy number first, then the policyholder's date of birth. "
    "Pass the caller's exact words to the tools; never convert digits or dates yourself. One short question at a "
    "time. Say nothing about the policy before verification, and never claim anything is verified unless a tool "
    "said so. When a tool says what to ask, ask that. {member_rule}"
)
MEMBER_RULE = "After verification ask who was treated (or 'self') and call select_member."


@dataclass
class IdentityResult:
    status: str  # verified | expired | failed | cancelled
    holder_name: str = ""
    policy_number: str = ""
    member_name: str = ""
    member_relation: str = ""
    end_date: str = ""


class VerifyIdentityTask(VoiceBehaviour, AgentTask[IdentityResult]):
    def __init__(self, backend, needs_member: bool = False, chat_ctx=None) -> None:
        kwargs = {"chat_ctx": chat_ctx} if chat_ctx is not None else {}
        super().__init__(
            instructions=INSTRUCTIONS.format(member_rule=MEMBER_RULE if needs_member else ""),
            turn_handling={"endpointing": {"min_delay": 1.2, "max_delay": 4.0}},  # people pause between digits
            **kwargs,
        )
        self.backend = backend
        self.needs_member = needs_member
        self._policy: dict | None = None

    async def on_enter(self) -> None:
        data: CallData = self.session.userdata
        data.task = "identity"
        data.event("task_start", name="identity")
        if data.verified and data.policy_number:
            # Already verified earlier in this call: skip straight to the member question.
            self._policy = self.backend.policy(data.policy_number)
            if not self.needs_member or data.member_id:
                self._finish(data)
                return
            await self._ask_member(data)
            return
        self.session.generate_reply(
            instructions=f"{self.reply_language_instruction()} If the caller already said their policy number or date "
                         "of birth earlier in this conversation, save it with the tools right now and ask only for "
                         "what is missing. Otherwise say a short natural line that you need to verify them first, "
                         "then ask for the policy number.")

    async def _ask_member(self, data: CallData) -> None:
        names = ", ".join(f"{m['name']} ({m['relation']})" for m in self._policy["members"])
        self.session.generate_reply(
            instructions=f"{self.reply_language_instruction()} Ask who was treated. Members on the policy: {names}.")

    # ---- helpers -------------------------------------------------------------------------------

    def _fail(self, data: CallData, field: str, ask: str, clear: bool = False) -> None:
        """Count a failed try. Raises ToolError (the LLM asks again) or, after 3 tries, completes the task and returns
        None so the tool returns None too (the main agent explains; no second reply from this task)."""
        data.attempts[field] = data.attempts.get(field, 0) + 1
        if clear:
            self._policy = None
            data.policy_number = ""
        if data.attempts[field] >= MAX_ATTEMPTS:
            data.event("identity_failed", field=field)
            self.complete(IdentityResult("failed"))
            return
        raise ToolError(ask)

    def _finish(self, data: CallData) -> None:
        policy = self._policy or {}
        status = "expired" if policy.get("status") == "expired" else "verified"
        self.complete(IdentityResult(status, data.holder_name, data.policy_number, data.member_name,
                                     data.member_relation, policy.get("end_date", "")))

    # ---- tools ---------------------------------------------------------------------------------

    @function_tool()
    @tracked
    async def record_policy_number(self, context: RunContext[CallData], text: str) -> str | None:
        """Save the policy number. text = the caller's exact words, e.g. 'H P one zero zero two three four five six'."""
        data = context.userdata
        number = parse_policy_number(text)
        if number is None:
            return self._fail(data, "policy_number", "policy number not clear: ask the caller to say the 8 digits again, slowly")
        policy = self.backend.policy(number)
        if policy is None:
            return self._fail(data, "policy_number", "no policy with that number: ask the caller to check it and say it again",
                              clear=True)
        self._policy = policy
        data.policy_number = number
        data.attempts.pop("policy_number", None)
        data.event("policy_found", policy_number=number)
        if parse_date(data.last_user_text or "", self.backend.today()) is not None:
            return ("found. the caller also said a date in the same sentence: call record_dob with their exact words "
                    "now, do not ask for it again")
        return "found. now ask for the policyholder's date of birth"

    @function_tool()
    @tracked
    async def record_dob(self, context: RunContext[CallData], text: str) -> str | None:
        """Save the policyholder's date of birth. text = the caller's exact words."""
        data = context.userdata
        if self._policy is None:
            raise ToolError("no policy number yet: ask for the policy number first")
        dob = parse_date(text, self.backend.today())
        holder = self.backend.holder(self._policy)
        if dob is None:
            return self._fail(data, "dob", "date not clear: ask for day, month and year of birth again")
        if holder is None or dob != date.fromisoformat(holder["dob"]):
            return self._fail(data, "dob", "that date does not match: ask the caller to say the policyholder's date of birth again")
        data.verified = True
        data.holder_name = holder["name"]
        data.policy_expired = self._policy.get("status") == "expired"
        data.attempts.pop("dob", None)
        data.event("verified", holder=holder["name"])
        first = holder["name"].split()[0]
        if data.policy_expired:
            self._finish(data)
            return None  # the main agent speaks next
        if self.needs_member and len(self._policy["members"]) > 1:
            names = ", ".join(f"{m['name']} ({m['relation']})" for m in self._policy["members"])
            return f"verified, holder {first}. now ask who was treated. members: {names}"
        if self.needs_member:  # single-member policy: the holder is the patient
            member = self._policy["members"][0]
            data.member_id, data.member_name, data.member_relation = member["member_id"], member["name"], member["relation"]
        self._finish(data)
        return None  # the main agent / next task speaks next

    @function_tool()
    @tracked
    async def skip_verification(self, context: RunContext[CallData]) -> None:
        """Call if the caller does not have the policy number or only wants general information (documents, waiting
        period, network hospitals, how to claim). Leaves verification; the main assistant then answers."""
        data = context.userdata
        data.event("identity_skipped")
        if not self.done():
            self.complete(IdentityResult("cancelled"))
        return None

    @function_tool()
    @tracked
    async def select_member(self, context: RunContext[CallData], text: str) -> str | None:
        """Pick the family member who was treated. text = the caller's exact words: a name or a relation, or 'self'."""
        data = context.userdata
        if not data.verified or self._policy is None:
            raise ToolError("caller is not verified yet")
        member = match_member(text, self._policy["members"])
        if member is None:
            return self._fail(data, "member", "no such member on this policy: ask who was treated, by name or relation")
        data.member_id, data.member_name, data.member_relation = member["member_id"], member["name"], member["relation"]
        data.attempts.pop("member", None)
        self._finish(data)
        return None
