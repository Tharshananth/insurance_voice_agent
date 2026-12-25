"""ClaimsAssistant: the main agent. Persona + routing tools + the flows (identity, filing, status, questions)."""

import logging

from livekit.agents import Agent, RunContext, ToolError, function_tool

from actions.file_claim import file_claim
from answers.faq import faq_answer, faq_english, load_faq
from core.numbers import format_indian, parse_spoken_digits, spell_out
from core.validators import match_faq, parse_policy_number
from mock_backend import MockBackend

from . import scripted
from .base import VoiceBehaviour, tracked
from .calldata import CallData
from .persona import PERSONA
from .tasks.claim_details import ClaimDetailsTask
from .tasks.confirm import ConfirmTask
from .tasks.identity import VerifyIdentityTask

logger = logging.getLogger("claims-agent")

REASONS = ("file_claim", "claim_status", "question", "complaint", "other")
NEXT_STEP = {
    "file_claim": "Now call start_claim_filing.",
    "claim_status": "Now call verify_caller, then check_claim_status.",
    "complaint": "Now call verify_caller, then register_complaint.",
    "question": "Answer with lookup_faq (or check_network_hospital for a hospital). No identity needed.",
    "other": "Say kindly you can help with claims, claim status, questions and complaints, and ask what they need.",
}
MAX_CORRECTION_ROUNDS = 3


class ClaimsAssistant(VoiceBehaviour, Agent):
    def __init__(self, backend: MockBackend | None = None) -> None:
        super().__init__(instructions=PERSONA)
        self.backend = backend or MockBackend()

    @property
    def company(self) -> str:
        return self.backend.company["display_name"]

    def _task_ctx(self):
        """A small slice of the conversation for a task (latency rule 2)."""
        try:
            return self.session.history.copy(exclude_instructions=True, exclude_function_call=True).truncate(max_items=6)
        except Exception:  # pragma: no cover - older/newer API: the task simply starts without history
            return None

    # ---- routing ---------------------------------------------------------------------------------

    @function_tool()
    @tracked
    async def route_caller(self, context: RunContext[CallData], reason: str) -> str:
        """Call once you know why the caller is calling. reason is one of: file_claim, claim_status, question, complaint, other."""
        data = context.userdata
        reason = reason if reason in REASONS else "other"
        data.reason = reason
        data.actions_done.add("routed")
        data.event("route", reason=reason)
        return f"Noted: {reason}. {NEXT_STEP[reason]}"

    # ---- identity ----------------------------------------------------------------------------------

    def _last_user_words(self, data: CallData) -> str:
        try:
            for item in reversed(self.session.history.items):
                if getattr(item, "type", "") == "message" and item.role == "user":
                    return item.text_content or ""
        except Exception:  # no running session (unit tests): use what the turn hook saved
            pass
        return data.last_user_text

    def _reset_if_new_policy(self, data: CallData) -> None:
        """Code, not the LLM, decides: a different policy number in the caller's last words means a new person to
        verify. Without this, someone verified as policy A could read the claims of policy B."""
        words = self._last_user_words(data)
        said = parse_policy_number(words)
        low = words.lower()
        other = any(p in low for p in ("other policy", "another policy", "different policy", "second policy",
                                       "mother's policy", "father's policy", "wife's policy", "husband's policy"))
        if data.verified and ((said and said != data.policy_number) or other):
            data.event("identity_reset", previous=data.policy_number)
            data.verified, data.policy_expired = False, False
            data.policy_number = data.holder_name = ""
            data.member_id = data.member_name = data.member_relation = ""
            data.attempts.clear()

    @function_tool()
    @tracked
    async def verify_caller(self, context: RunContext[CallData]) -> str:
        """Verify the caller's identity (policy number + date of birth). Needed before claim status or a complaint."""
        data = context.userdata
        self._reset_if_new_policy(data)
        result = await VerifyIdentityTask(self.backend, needs_member=False, chat_ctx=self._task_ctx())
        data.task = "main"
        return self._identity_message(data, result)

    def _identity_message(self, data: CallData, result) -> str:
        if result.status == "failed":
            return ("Verification failed after 3 tries. Tell the caller kindly, share no policy information, and ask if "
                    "they would like a callback from our team. Call request_human only after they say yes.")
        if result.status == "cancelled":
            return ("The caller chose not to verify now. Answer general questions with lookup_faq or "
                    "check_network_hospital (no identity needed), or offer a callback. Do not ask for the policy number again.")
        if result.status == "expired":
            data.allow_numbers(result.end_date)
            return (f"Verified, holder {result.holder_name.split()[0]}. The policy expired on {result.end_date}. "
                    "A claim cannot be filed. Explain renewal briefly (do not promise anything) and offer a callback.")
        return f"Verified, holder {result.holder_name.split()[0]}. Continue with what they need."

    # ---- claim filing ------------------------------------------------------------------------------

    @function_tool()
    @tracked
    async def start_claim_filing(self, context: RunContext[CallData]) -> str | None:
        """Start filing a NEW reimbursement claim, only if the caller clearly wants to file one (if unsure whether they
        mean a claim or a complaint, ask first). Verifies identity, collects details, reads them back, files the claim."""
        data = context.userdata
        if data.claim_id:
            return (f"A claim was already filed in this call ({data.claim_id}). Do not file another. A filed claim cannot "
                    "be changed here: offer a callback so a claims executive can review the change.")
        self._reset_if_new_policy(data)
        ident = await VerifyIdentityTask(self.backend, needs_member=True, chat_ctx=self._task_ctx())
        if ident.status != "verified":
            data.task = "main"
            return self._identity_message(data, ident)
        details = await ClaimDetailsTask(self.backend, chat_ctx=self._task_ctx())
        if details.status != "complete":
            data.task = "main"
            return ("The details could not be captured after 3 tries. Tell the caller kindly and ask if they would like "
                    "a callback from our team. Call request_human only after they say yes.")
        for _ in range(MAX_CORRECTION_ROUNDS):
            outcome = await ConfirmTask(self.backend, chat_ctx=self._task_ctx())
            if outcome == "confirmed":
                break
            if outcome != "corrected":
                data.task = "main"
                return ("Confirmation could not be completed. Tell the caller kindly and ask if they would like a callback "
                        "from our team. Call request_human only after they say yes.")
        else:
            data.task = "main"
            return ("The details were corrected several times. Tell the caller kindly and ask if they would like a "
                    "callback from our team. Call request_human only after they say yes.")
        data.task = "main"
        self._file(context)
        return None  # the scripted claim ID line already asks "anything else?": no second reply

    def _file(self, context: RunContext[CallData]) -> None:
        data = context.userdata
        if not (data.confirmed and data.readback_heard):  # hard rule 6: only after a confirmed, fully heard readback
            raise ToolError("The caller has not confirmed a full read-back: do not file.")
        claim = file_claim(self.backend, data.call_id, {
            "policy_number": data.policy_number, "member_id": data.member_id,
            "incident_description": data.incident_description, "incident_date": data.incident_date,
            "hospital_id": data.hospital_id or None, "hospital_name": data.hospital_name,
            "hospital_city": data.hospital_city, "bills": [data.bill_amount or 0], "documents": [],
        })
        data.claim_id = claim["claim_id"]
        data.actions_done.add("claim_filed")
        data.allow_numbers(claim["claim_id"])
        data.event("claim_filed", claim_id=claim["claim_id"])
        context.session.say(scripted.line(scripted.CLAIM_FILED, data.language, claim_id=spell_out(claim["claim_id"])),
                            allow_interruptions=False)

    @function_tool()
    @tracked
    async def repeat_claim_id(self, context: RunContext[CallData]) -> None:
        """Call when the caller asks to hear the claim ID again, or says it was too fast."""
        data = context.userdata
        if not data.claim_id:
            raise ToolError("No claim has been filed in this call yet.")
        slow = ", ".join(spell_out(data.claim_id).split())  # commas make the voice pause between characters
        context.session.say(scripted.line(scripted.CLAIM_ID_SLOW, data.language, claim_id=slow), allow_interruptions=False)
        return None

    # ---- claim status ------------------------------------------------------------------------------

    @function_tool()
    @tracked
    async def check_claim_status(self, context: RunContext[CallData], claim_id: str = "") -> str:
        """Get the status of the caller's claim (they must be verified). claim_id = their exact words if they gave one."""
        data = context.userdata
        if not data.verified:
            raise ToolError("The caller is not verified: call verify_caller first.")
        claims = self.backend.claims_for_policy(data.policy_number)
        if not claims:
            if data.policy_expired:
                return ("There are no claims on this policy and the policy has expired, so a claim cannot be filed. "
                        "Explain renewal briefly (do not promise anything) and offer a callback.")
            return "There are no claims on this policy. Say so and offer to help file one."
        claim = None
        digits = "".join(ch for ch in parse_spoken_digits(claim_id or ""))
        if digits:
            claim = next((c for c in claims if c["claim_id"].replace("-", "").endswith(digits[-4:])), None)
            if claim is None:
                raise ToolError("No claim with that ID on this policy: ask them to say it again.")
        elif len(claims) == 1:
            claim = claims[0]
        else:
            claim = sorted(claims, key=lambda c: c["status_date"])[-1]
        others = [c for c in claims if c is not claim]
        return self._status_facts(data, claim, len(claims), others)

    def _status_facts(self, data: CallData, claim: dict, total: int, others: list | None = None) -> str:
        status = {"submitted": "registered", "under_review": "being assessed", "documents_pending": "waiting for documents",
                  "query_raised": "waiting for an answer to a query", "settled": "settled"}.get(claim["status"], claim["status"])
        parts = [f"Claim {claim['claim_id']} for {claim['reason'] if 'reason' in claim else claim.get('incident_description', 'the treatment')}",
                 f"status: {status} (updated {scripted.spoken_date(claim['status_date'], 'en')})"]
        if claim.get("claimed_amount"):
            parts.append(f"claimed {format_indian(claim['claimed_amount'])} rupees")
        if claim.get("settled_amount"):
            parts.append(f"settled {format_indian(claim['settled_amount'])} rupees")
        if claim.get("pending_documents"):
            parts.append("still needed: " + ", ".join(claim["pending_documents"]))
        if claim.get("query"):
            parts.append("query from our team: " + claim["query"])
        if claim.get("status_note"):
            parts.append(claim["status_note"])
        received = self.backend.documents(claim["claim_id"])
        if received:
            parts.append("documents received from the caller: " +
                         ", ".join(sorted({d["doc_type"].replace("_", " ") for d in received})))
        facts = ". ".join(parts)
        data.allow_numbers(facts)
        data.allow_numbers(claim["claim_id"])
        extra = ""
        if total > 1:
            listed = "; ".join(f"{c['claim_id']} ({c.get('reason') or c.get('incident_description', 'treatment')})"
                               for c in (others or []))
            for c in others or []:
                data.allow_numbers(c["claim_id"])
            extra = (f" The caller has {total} claims; tell about this one, then say the others are {listed} and ask which "
                     "they want. To get another, call check_claim_status again with its claim_id.")
        return f"{facts}.{extra} Say it in 2 short sentences, then ask if they want more detail."

    # ---- documents ---------------------------------------------------------------------------------

    @function_tool()
    @tracked
    async def share_upload_link(self, context: RunContext[CallData], claim_id: str = "") -> str:
        """Share a secure link where the caller can upload claim documents (bills, discharge summary, prescriptions).
        Call when they ask how to send documents, or say yes after you offer it. claim_id = their exact words, if any."""
        data = context.userdata
        if not data.verified:
            raise ToolError("The caller is not verified: call verify_caller first.")
        claims = self.backend.claims_for_policy(data.policy_number)
        digits = "".join(parse_spoken_digits(claim_id or ""))
        if digits:
            claim = next((c for c in claims if c["claim_id"].replace("-", "").endswith(digits[-4:])), None)
        elif data.claim_id:
            claim = next((c for c in claims if c["claim_id"] == data.claim_id), None)
        else:
            open_claims = [c for c in claims if c["status"] != "settled"]
            claim = sorted(open_claims, key=lambda c: c["status_date"])[-1] if open_claims else None
        if claim is None:
            raise ToolError("No open claim found for that. Ask which claim the documents are for, or offer to file one.")
        link = self.backend.create_upload_link(claim["claim_id"], data.call_id, data.policy_number)
        data.actions_done.update({"upload_link", "message_sent"})
        data.allow_numbers(claim["claim_id"])
        data.event("upload_link", claim_id=claim["claim_id"], token=link["token"])
        return (f"Upload link for {claim['claim_id']} is now shown on the caller's call screen. Tell them to open it and "
                "upload photos or PDFs. Do not say it was texted or emailed.")

    # ---- questions ---------------------------------------------------------------------------------

    @function_tool()
    @tracked
    async def lookup_faq(self, context: RunContext[CallData], question: str, faq_id: str = "") -> str:
        """Answer a general question about claims, documents, timelines, waiting periods, complaints. question = the
        caller's words. faq_id only if a previous result asked you to pick one."""
        data = context.userdata
        faqs = load_faq()
        chosen = faq_id if faq_id in faqs else match_faq(question)
        if chosen is None:
            titles = "; ".join(f"{k}: {v['title']}" for k, v in faqs.items())
            return ("No keyword match. If one of these fits, call lookup_faq again with its faq_id: " + titles +
                    ". If none fits, say honestly you do not have that information and offer a callback.")
        if chosen == "FAQ-06":
            return "Ask for the hospital name and city, then call check_network_hospital."
        language = "hi" if data.language == "mixed" else data.language
        text = faq_answer(chosen, language)
        note = ""
        if text is None:  # Tamil: phrase the English answer in Tamil, numbers unchanged
            text = faq_english(chosen) or ""
            note = " Say this in Tamil, keeping every number the same and adding nothing."
        data.allow_numbers(faq_english(chosen) or "", text)
        data.event("faq", faq_id=chosen)
        return text + note

    @function_tool()
    @tracked
    async def check_network_hospital(self, context: RunContext[CallData], name: str, city: str = "") -> str:
        """Check whether a hospital is in our network list. name and city = the caller's words."""
        found = self.backend.find_hospital(name, city)
        if found and found["network"]:
            return f"Yes: {found['name']} in {found['city']} is in our network list."
        return ("I do not find that hospital in our network list. Say that, and that they can still claim reimbursement "
                "afterwards. Do not say anything about coverage.")

    # ---- complaints --------------------------------------------------------------------------------

    @function_tool()
    @tracked
    async def register_complaint(self, context: RunContext[CallData], summary: str) -> str:
        """Register a complaint ticket (the caller must be verified). summary = what they are unhappy about.
        If they gave no reason yet, ask for one short reason first. Never add details they did not say."""
        data = context.userdata
        if not data.verified:
            raise ToolError("The caller is not verified: call verify_caller first.")
        if not data.complaint_ticket:
            ticket = self.backend.create_ticket("complaint", data.call_id, data.policy_number, "complaint")
            data.complaint_ticket = ticket["ticket_id"]
            data.tickets.append(ticket["ticket_id"])
            data.actions_done.update({"ticket", "complaint"})
            data.allow_numbers(ticket["ticket_id"])
            data.event("complaint", ticket=ticket["ticket_id"], summary=(summary or "")[:150])
        return (f"Complaint ticket {data.complaint_ticket} registered. Tell them our team will look into it; "
                "do not promise an outcome or a time.")
