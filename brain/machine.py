"""ClaimsBrain: the state machine that decides every reply (hard rule 1).

propose() is PURE: it reads the state and the caller's words and returns a Proposal. It never changes
anything, so LiveKit may call it early and throw the result away (hard rule 3).
commit() returns the new state and is called only after the reply was really heard (hard rule 4).

When the plain parsers cannot understand a turn, propose() returns a provisional Proposal with `needs` set
("extract" = ask the LLM to extract the slots, "rag" = look the answer up in the docs). The agent fetches that
help, then calls propose() again with it as `aux`. The same inputs always give the same Proposal.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import date

from answers.faq import faq_answer
from mock_backend import MockBackend

from . import prompts
from .extractor import Extraction
from .keywords import detect_reason
from .languages import detect_language, detect_language_request
from .numbers import parse_amount
from .spec import StateSpec
from .state import CallState
from .states import (
    ANYTHING_ELSE, BILL_AMOUNT, CALL_REASON, CONFIRM, CORRECTION_FIELD, DOCUMENTS, ENDED, FILE, GENERAL_QUESTION,
    GREETING, HOSPITAL, IDENTITY_DOB, IDENTITY_MEMBER, IDENTITY_POLICY_NUMBER, INCIDENT, MORE_BILLS, NETWORK_CHECK,
    OFFER_CALLBACK, POLICY_QUESTION, COMPLAINT_TEXT, STATES,
)
from .validators import (
    REQUIRED_DOCUMENTS, check_bill_amount, check_incident_date, is_goodbye, is_repeat_request, match_faq,
    match_member, match_policy_fact, parse_correction_field, parse_date, parse_documents, parse_policy_number,
    parse_yes_no,
)

__all__ = ["ClaimsBrain", "Proposal", "Aux", "detect_language", "detect_reason"]

# States where the LLM extractor may help when the plain parsers fail.
EXTRACT_STATES = {
    CALL_REASON, IDENTITY_POLICY_NUMBER, IDENTITY_DOB, IDENTITY_MEMBER, INCIDENT, HOSPITAL, BILL_AMOUNT,
    DOCUMENTS, CONFIRM, CORRECTION_FIELD, ANYTHING_ELSE, NETWORK_CHECK,
}

# Slots cleared when a new claim is started (also for a second claim in the same call).
_NEW_CLAIM = {
    "member_id": None, "incident_description": None, "incident_date": None, "hospital_name": None,
    "hospital_city": None, "hospital_id": None, "hospital_network": None, "bills": None, "documents": None,
    "claim_id": None, "_fix": None,
}

_FIX_STATE = {
    "incident_date": INCIDENT, "incident": INCIDENT, "hospital": HOSPITAL, "bill_amount": BILL_AMOUNT,
    "member": IDENTITY_MEMBER, "documents": DOCUMENTS,
}


@dataclass(frozen=True)
class Aux:
    """Help fetched by the agent before the second propose() call. `extraction` None = the LLM was tried and failed."""

    extraction: Extraction | None = None
    answer: object | None = None  # answers.rag.Answer


@dataclass(frozen=True)
class Proposal:
    reply_text: str
    next_state: str
    slot_updates: dict = field(default_factory=dict)  # a value of None removes that slot
    actions: tuple = ()  # run AFTER the reply is heard: "file_claim", "callback_ticket", "complaint_ticket"
    language: str = "en"
    language_locked: bool = False
    failed: bool = False  # True when the caller was not understood (counts as an attempt)
    verified: bool = False  # identity was proven by this turn
    interruptible: bool | None = None  # None = the state's default; False for readbacks
    needs: str | None = None  # "extract" | "rag": provisional reply, ask for help and propose again


@dataclass(frozen=True)
class _Turn:
    state: CallState
    text: str
    language: str  # the caller's language
    explicit: bool
    ack: str
    locked: bool
    aux: Aux | None

    def t(self, key: str, **kw) -> str:
        return prompts.t(key, self.language, **kw)

    @property
    def extraction(self) -> Extraction | None:
        return self.aux.extraction if self.aux else None

    def slot_from_llm(self, name: str) -> str:
        e = self.extraction
        return e.slot(name) if e else ""


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_DATE_FILLER = {"on", "in", "the", "of", "was", "it", "at", "th", "st", "nd", "rd", "tarikh", "ko", "ka", "ki",
                "date", "from", "since", "around", "about"}


def _has_more_than_date(text: str) -> bool:
    """True if the sentence says something besides the date (so it also describes the incident)."""
    from .validators import _MONTHS
    left = [w for w in re.findall(r"[^\W\d_]+", text.lower())
            if w not in _MONTHS and w not in _DATE_FILLER]
    return len(left) >= 1


def _merged(slots: dict, updates: dict) -> dict:
    return {k: v for k, v in {**slots, **updates}.items() if v is not None}


class ClaimsBrain:
    def __init__(self, backend: MockBackend | None = None, today: date | None = None) -> None:
        self.backend = backend or MockBackend(today=today)
        self._today = today

    def today(self) -> date:
        return self._today or date.today()

    def spec(self, state: CallState) -> StateSpec:
        return STATES[state.name]

    # ---- language --------------------------------------------------------------

    def reply_language(self, state: CallState, transcript: str, stt_language: str | None = None) -> tuple[str, bool]:
        """Pure. Which language the caller wants, and whether they asked for it by name.

        1. "speak in Tamil" wins and locks the language. 2. A locked language ignores STT guesses.
        3. Otherwise follow what the caller is speaking.
        """
        requested = detect_language_request(transcript)
        if requested:
            return requested, True
        if state.language_locked:
            return state.language, False
        return detect_language(transcript, state.language, stt_language), False

    def voice_language(self, state: CallState, transcript: str, stt_language: str | None = None) -> str:
        """Language the TTS voice must use for the coming reply (English when we have no lines for the caller's)."""
        return prompts.speech_language(self.reply_language(state, transcript, stt_language)[0])

    # ---- propose -----------------------------------------------------------------

    def propose(self, state: CallState, transcript: str, stt_language: str | None = None,
                aux: Aux | None = None) -> Proposal:
        transcript = transcript or ""
        if state.name == GREETING:
            return Proposal(prompts.greeting(), CALL_REASON, language=state.language,
                            language_locked=state.language_locked)
        if state.name == FILE:
            return self._file(state)

        language, explicit = self.reply_language(state, transcript, stt_language)
        changed = explicit or language != state.language
        ack = prompts.t("switched" if language in prompts.FLOW else "lang_unavailable", language) if changed else ""
        turn = _Turn(state, transcript, language, explicit, ack, state.language_locked or explicit, aux)

        if state.name == ENDED:
            return self._p(turn, turn.t("goodbye", company=prompts.spoken_company_name()), ENDED)
        if explicit and state.name != CALL_REASON:
            return self._p(turn, self._ask(turn), state.name)  # a language request is not an answer
        if is_repeat_request(transcript):
            return self._p(turn, self._ask(turn), state.name, interruptible=self._ask_interruptible(turn))
        return self._HANDLERS[state.name](self, turn)

    def commit(self, state: CallState, proposal: Proposal, heard_text: str) -> CallState:
        """Return the new state, but only if the caller really heard the reply (hard rule 4)."""
        if not (heard_text or "").strip():
            return state
        slots = _merged(state.slots, proposal.slot_updates)
        if proposal.failed and "callback_ticket" not in proposal.actions:
            attempts = state.attempts + 1
        else:
            attempts = 0  # understood, or escalated to a callback: start fresh
        return replace(
            state,
            name=proposal.next_state,
            slots=slots,
            attempts=attempts,
            language=proposal.language,
            language_locked=proposal.language_locked,
            identity_verified=state.identity_verified or proposal.verified,
        )

    def apply_results(self, state: CallState, updates: dict) -> CallState:
        """Merge what an action returned (e.g. the claim ID) into the state."""
        return replace(state, slots=_merged(state.slots, updates))

    # ---- building blocks -----------------------------------------------------------

    def _p(self, turn: _Turn, reply: str, next_state: str, **kw) -> Proposal:
        return Proposal(
            reply_text=_tidy(f"{turn.ack} {reply}"), next_state=next_state, language=turn.language,
            language_locked=turn.locked, **kw,
        )

    def _policy(self, slots: dict) -> dict | None:
        return self.backend.policy(slots.get("policy_number", ""))

    def _fail(self, turn: _Turn, ask: str, example: str | None = None, lead: str | None = None,
              clear: dict | None = None, keep: dict | None = None, retry_llm: bool = True,
              clear_now: dict | None = None) -> Proposal:
        """Not understood: reprompt (with an example on the second try), then a callback ticket after max_attempts."""
        spec = self.spec(turn.state)
        if turn.state.attempts + 1 >= spec.max_attempts:
            return self._escalate(turn, clear)
        body = example if (example and turn.state.attempts >= 1) else ask
        needs = "extract" if (retry_llm and turn.aux is None and turn.state.name in EXTRACT_STATES) else None
        return self._p(turn, f"{lead or turn.t('again')} {body}", turn.state.name,
                       slot_updates={**(clear_now or {}), **(keep or {})}, failed=True, needs=needs)

    def _escalate(self, turn: _Turn, clear: dict | None = None) -> Proposal:
        if turn.state.name == ANYTHING_ELSE:
            return self._goodbye(turn)
        su = {**(clear or {}), "ticket_note": f"could not complete step {turn.state.name}", "_fix": None}
        return self._p(turn, f"{turn.t('callback_arranged')} {turn.t('anything_else')}", ANYTHING_ELSE,
                       slot_updates=su, actions=("callback_ticket",), failed=True)

    def _goodbye(self, turn: _Turn) -> Proposal:
        return self._p(turn, turn.t("goodbye", company=prompts.spoken_company_name()), ENDED)

    # ---- the question each state asks (also used for "repeat" and language requests) ----------

    def _ask(self, turn: _Turn) -> str:
        s, slots = turn.state.name, turn.state.slots
        if s == CALL_REASON:
            return turn.t("how_help")
        if s == IDENTITY_POLICY_NUMBER:
            return turn.t("ask_policy")
        if s == IDENTITY_DOB:
            return turn.t("ask_dob", pn=prompts.say_id(slots.get("policy_number", "")))
        if s == IDENTITY_MEMBER:
            return self._ask_member(turn)
        if s == INCIDENT:
            if slots.get("incident_description") and not slots.get("incident_date"):
                return turn.t("ask_incident_date")
            if slots.get("incident_date") and not slots.get("incident_description"):
                return turn.t("ask_incident_desc")
            return turn.t("ask_incident")
        if s == HOSPITAL:
            if slots.get("hospital_name") and not slots.get("hospital_city"):
                return turn.t("ask_hospital_city", hospital=slots["hospital_name"])
            return turn.t("ask_hospital")
        if s == BILL_AMOUNT:
            return turn.t("ask_next_bill") if slots.get("bills") and not slots.get("_fix") else turn.t("ask_bill")
        if s == MORE_BILLS:
            last = (slots.get("bills") or (0,))[-1]
            return turn.t("ask_more_bills", amount=prompts.say_amount(last))
        if s == DOCUMENTS:
            return turn.t("ask_documents")
        if s == CONFIRM:
            return self._readback_text(turn, slots)
        if s == CORRECTION_FIELD:
            return turn.t("ask_correction")
        if s == ANYTHING_ELSE:
            return turn.t("anything_else")
        if s == GENERAL_QUESTION:
            return turn.t("reason_general_question")
        if s == POLICY_QUESTION:
            return turn.t("ask_policy_question")
        if s == NETWORK_CHECK:
            return turn.t("ask_network")
        if s == COMPLAINT_TEXT:
            return turn.t("ask_complaint")
        if s == OFFER_CALLBACK:
            return turn.t("offer_callback")
        return ""

    def _ask_interruptible(self, turn: _Turn) -> bool | None:
        return False if turn.state.name == CONFIRM else None

    def _ask_member(self, turn: _Turn) -> str:
        policy = self._policy(turn.state.slots)
        names = [m["name"] for m in policy["members"]] if policy else []
        return turn.t("ask_member", members=prompts.join_names(names, turn.language))

    # ---- routing a reason ------------------------------------------------------------

    def _route(self, turn: _Turn, reason: str) -> Proposal:
        state = turn.state
        su = {"reason": reason}
        if reason == "general_question":
            if match_faq(turn.text) or (len(turn.text.split()) >= 6 and "question" not in turn.text.lower()):
                p = self._h_general(turn)  # the caller already asked their question
                return replace(p, slot_updates={**p.slot_updates, **su})
            return self._p(turn, turn.t("reason_general_question"), GENERAL_QUESTION, slot_updates=su)
        if reason == "other":
            su["ticket_note"] = "caller asked for something else"
            return self._p(turn, f"{turn.t('reason_other')} {turn.t('anything_else')}", ANYTHING_ELSE,
                           slot_updates=su, actions=("callback_ticket",))
        line = turn.t(f"reason_{reason}")
        if not state.identity_verified:
            return self._p(turn, f"{line} {turn.t('ask_policy')}", IDENTITY_POLICY_NUMBER, slot_updates=su)
        return self._after_identity(turn, reason, line, su)

    def _after_identity(self, turn: _Turn, reason: str, prefix: str, extra: dict | None = None,
                        verified: bool = False) -> Proposal:
        slots = {**turn.state.slots, **(extra or {})}
        policy = self.backend.policy(slots.get("policy_number", ""))
        su = dict(extra or {})
        if policy is None:  # should not happen: start identity again
            return self._p(turn, turn.t("ask_policy"), IDENTITY_POLICY_NUMBER, slot_updates=su)
        if reason == "claim_status":
            return self._p(turn, f"{prefix} {self._status_text(policy, turn)} {turn.t('anything_else')}",
                           ANYTHING_ELSE, slot_updates=su, verified=verified)
        if reason == "policy_question":
            return self._p(turn, f"{prefix} {turn.t('ask_policy_question')}", POLICY_QUESTION,
                           slot_updates=su, verified=verified)
        if reason == "complaint":
            return self._p(turn, f"{prefix} {turn.t('ask_complaint')}", COMPLAINT_TEXT,
                           slot_updates=su, verified=verified)
        # file_claim
        su.update(_NEW_CLAIM)
        if policy["status"] == "expired":
            su["ticket_note"] = "expired policy: renewal help requested"
            end = prompts.say_date(date.fromisoformat(policy["end_date"]), turn.language)
            return self._p(turn, f"{prefix} {turn.t('expired', end=end)} {turn.t('anything_else')}", ANYTHING_ELSE,
                           slot_updates=su, actions=("callback_ticket",), verified=verified)
        members = policy["members"]
        if len(members) > 1:
            names = prompts.join_names([m["name"] for m in members], turn.language)
            return self._p(turn, f"{prefix} {turn.t('ask_member', members=names)}", IDENTITY_MEMBER,
                           slot_updates=su, verified=verified)
        su["member_id"] = members[0]["member_id"]
        return self._p(turn, f"{prefix} {turn.t('ask_incident')}", INCIDENT, slot_updates=su, verified=verified)

    def _status_text(self, policy: dict, turn: _Turn) -> str:
        claims = sorted(self.backend.claims_for_policy(policy["policy_number"]),
                        key=lambda c: c.get("status_date", ""), reverse=True)
        if not claims:
            return turn.t("status_none")
        parts = []
        for c in claims[:2]:
            member = self.backend.member(policy, c["member_id"])
            status = c["status"] if c["status"] in ("submitted", "documents_pending", "query_raised",
                                                     "under_review", "settled", "closed") else "submitted"
            status_text = turn.t(
                f"st_{status}",
                docs=prompts.join_names(list(c.get("pending_documents") or []), turn.language),
                query=c.get("query") or "",
                settled=prompts.say_amount(c.get("settled_amount") or 0),
                claimed=prompts.say_amount(c.get("claimed_amount") or 0),
            )
            parts.append(turn.t("status_line", claim_id=prompts.say_id(c["claim_id"]),
                                member=member["name"] if member else "", status_text=status_text))
        return " ".join(parts)

    # ---- handlers, one per state -----------------------------------------------------------

    def _h_call_reason(self, turn: _Turn) -> Proposal:
        reason = detect_reason(turn.text)
        e = turn.extraction
        if not reason and e and e.understood and e.intent in prompts.REASON_KEYS:
            reason = e.intent
        if reason:
            return self._route(turn, reason)
        if turn.explicit:  # a language request alone: switch, then ask what they need
            return self._p(turn, turn.t("how_help"), CALL_REASON)
        return self._fail(turn, ask=turn.t("reprompt_reason"), clear_now={"reason": None})

    def _h_policy_number(self, turn: _Turn) -> Proposal:
        pn = parse_policy_number(turn.text) or parse_policy_number(turn.slot_from_llm("policy_number"))
        ask, example = turn.t("ask_policy"), turn.t("ask_policy_ex")
        if not pn:
            return self._fail(turn, ask, example)
        if not self.backend.policy(pn):
            return self._fail(turn, ask, example, lead=turn.t("policy_not_found", pn=prompts.say_id(pn)),
                              retry_llm=False)
        return self._p(turn, turn.t("ask_dob", pn=prompts.say_id(pn)), IDENTITY_DOB, slot_updates={"policy_number": pn})

    def _h_dob(self, turn: _Turn) -> Proposal:
        slots = turn.state.slots
        policy = self._policy(slots)
        if policy is None:
            return self._p(turn, turn.t("ask_policy"), IDENTITY_POLICY_NUMBER)
        today = self.today()
        d = parse_date(turn.text, today) or parse_date(turn.slot_from_llm("dob"), today)
        ask = turn.t("ask_dob", pn=prompts.say_id(slots["policy_number"]))
        if d is None:
            return self._fail(turn, ask, turn.t("ask_dob_ex"), clear={"policy_number": None})
        holder = self.backend.holder(policy)
        if d != date.fromisoformat(holder["dob"]):
            return self._fail(turn, "", lead=turn.t("dob_mismatch"), clear={"policy_number": None}, retry_llm=False)
        first_name = holder["name"].split()[0]
        reason = slots.get("reason", "file_claim")
        return replace(
            self._after_identity(turn, reason, turn.t("verified", name=first_name), verified=True),
            verified=True,
        )

    def _h_member(self, turn: _Turn) -> Proposal:
        policy = self._policy(turn.state.slots)
        members = policy["members"] if policy else []
        member = match_member(turn.text, members) or match_member(turn.slot_from_llm("member"), members)
        if not member:
            return self._fail(turn, self._ask_member(turn))
        return self._finish_field(turn, {"member_id": member["member_id"]}, turn.t("ask_incident"), INCIDENT)

    def _h_incident(self, turn: _Turn) -> Proposal:
        slots = turn.state.slots
        today = self.today()
        policy = self._policy(slots)
        desc, dt = slots.get("incident_description"), slots.get("incident_date")
        d = parse_date(turn.text, today) or parse_date(turn.slot_from_llm("incident_date"), today)
        words = len(turn.text.split())
        new_desc = None
        if desc is None:
            llm_desc = turn.slot_from_llm("incident_description")
            if llm_desc:
                new_desc = llm_desc
            elif d is None and words >= 2:
                new_desc = turn.text
            elif d is not None and _has_more_than_date(turn.text):
                new_desc = turn.text  # a sentence that also contains the date
        new_dt = d if dt is None else None
        have_desc = desc or new_desc
        keep = {"incident_description": new_desc} if new_desc else {}
        if new_dt is not None and policy:
            check = check_incident_date(new_dt, date.fromisoformat(policy["start_date"]),
                                        date.fromisoformat(policy["end_date"]), today)
            if check != "ok":
                start = prompts.say_date(date.fromisoformat(policy["start_date"]), turn.language)
                end = prompts.say_date(date.fromisoformat(policy["end_date"]), turn.language)
                lead = turn.t("date_future") if check == "future" else turn.t("date_outside", start=start, end=end)
                return self._fail(turn, "", lead=lead, keep=keep, retry_llm=False)
        updates = {**keep}
        if new_dt is not None:
            updates["incident_date"] = new_dt.isoformat()
        have_date = dt or updates.get("incident_date")
        if have_desc and have_date:
            carried = self.backend.find_hospital(turn.text)  # "surgery on 5 May at Marina Care Chennai"
            if carried and not slots.get("_fix"):
                updates.update({"hospital_name": carried["name"], "hospital_city": carried["city"],
                                "hospital_id": carried["hospital_id"], "hospital_network": bool(carried["network"])})
                return self._p(turn, turn.t("ask_bill"), BILL_AMOUNT, slot_updates=updates)
            return self._finish_field(turn, updates, turn.t("ask_hospital"), HOSPITAL)
        if have_desc:
            return self._p(turn, turn.t("ask_incident_date"), INCIDENT, slot_updates=updates) if updates \
                else self._fail(turn, turn.t("ask_incident_date"), turn.t("ask_incident_date"))
        if have_date:
            return self._p(turn, turn.t("ask_incident_desc"), INCIDENT, slot_updates=updates)
        return self._fail(turn, turn.t("ask_incident"))

    def _h_hospital(self, turn: _Turn) -> Proposal:
        slots = turn.state.slots
        name, city = slots.get("hospital_name"), slots.get("hospital_city")
        found = None
        if name and not city:  # we asked for the city
            city = turn.slot_from_llm("hospital_city") or turn.text.strip()
            found = self.backend.find_hospital(name, city)
        else:
            found = self.backend.find_hospital(turn.text)
            if not found:
                if turn.aux is None:
                    return self._fail(turn, turn.t("ask_hospital"))  # needs=extract: split name and city
                name = turn.slot_from_llm("hospital_name") or turn.text.strip()
                city = turn.slot_from_llm("hospital_city")
                found = self.backend.find_hospital(name, city)
        if found:
            name, city = found["name"], found["city"]
        if not name:
            return self._fail(turn, turn.t("ask_hospital"))
        if not city:
            return self._p(turn, turn.t("ask_hospital_city", hospital=name), HOSPITAL,
                           slot_updates={"hospital_name": name})
        updates = {
            "hospital_name": name, "hospital_city": city,
            "hospital_id": found["hospital_id"] if found else None,
            "hospital_network": bool(found and found["network"]),
        }
        return self._finish_field(turn, updates, turn.t("ask_bill"), BILL_AMOUNT)

    def _h_bill(self, turn: _Turn) -> Proposal:
        slots = turn.state.slots
        amount = parse_amount(turn.text) or parse_amount(turn.slot_from_llm("bill_amount"))
        ask, example = self._ask(turn), turn.t("ask_bill_ex")
        if amount is None:
            return self._fail(turn, ask, example)
        policy = self._policy(slots)
        check = check_bill_amount(amount, policy["sum_insured"]) if policy else "ok"
        if check != "ok":
            lead = turn.t("bill_low" if check == "low" else "bill_high", amount=prompts.say_amount(amount))
            return self._fail(turn, "", lead=lead, retry_llm=False)
        if slots.get("_fix") == "bill_amount":
            return self._finish_field(turn, {"bills": (amount,)}, "", CONFIRM)
        bills = tuple(slots.get("bills") or ()) + (amount,)
        return self._p(turn, turn.t("ask_more_bills", amount=prompts.say_amount(amount)), MORE_BILLS,
                       slot_updates={"bills": bills})

    def _mid_correction(self, turn: _Turn) -> Proposal | None:
        """"The amount I said was wrong": fix that one field even before the readback."""
        field_ = parse_correction_field(turn.text)
        if field_ in _FIX_STATE and field_ != "documents" and re.search(
                r"wrong|change|correct|galat|mistake|தவறு|தப்பு|ग़लत|गलत|बदल", turn.text.lower()):
            return self._start_fix(turn, field_, readback_after=False)
        return None

    def _h_more_bills(self, turn: _Turn) -> Proposal:
        fix = self._mid_correction(turn)
        if fix:
            return fix
        answer = parse_yes_no(turn.text)
        if answer == "yes":
            return self._p(turn, turn.t("ask_next_bill"), BILL_AMOUNT)
        if answer == "no":
            return self._p(turn, turn.t("ask_documents"), DOCUMENTS)
        return self._fail(turn, turn.t("yes_no_again"), retry_llm=False)

    def _h_documents(self, turn: _Turn) -> Proposal:
        fix = self._mid_correction(turn)
        if fix:
            return fix
        res = parse_documents(turn.text) or parse_documents(turn.slot_from_llm("documents"))
        if res is None:
            return self._fail(turn, turn.t("ask_documents"))
        docs, _ = res
        return self._finish_field(turn, {"documents": tuple(sorted(docs))}, "", CONFIRM)

    def _h_confirm(self, turn: _Turn) -> Proposal:
        answer, field_ = parse_yes_no(turn.text), parse_correction_field(turn.text)
        e = turn.extraction
        if e and e.understood:
            if answer is None and e.intent in ("yes", "no"):
                answer = e.intent
            if field_ is None and e.correction_field != "none":
                field_ = e.correction_field
            if answer is None and e.intent == "correction":
                answer = "no"
        if answer == "yes":
            return self._p(turn, turn.t("filing"), FILE, actions=("file_claim",))
        if answer == "no" or field_:
            if field_ in _FIX_STATE:
                return self._start_fix(turn, field_)
            return self._p(turn, turn.t("ask_correction"), CORRECTION_FIELD)
        return self._fail(turn, turn.t("ask_confirm"))

    def _h_correction_field(self, turn: _Turn) -> Proposal:
        field_ = parse_correction_field(turn.text)
        e = turn.extraction
        if field_ is None and e and e.understood and e.correction_field != "none":
            field_ = e.correction_field
        if field_ not in _FIX_STATE:
            return self._fail(turn, turn.t("ask_correction"))
        return self._start_fix(turn, field_)

    def _start_fix(self, turn: _Turn, field_: str, readback_after: bool = True) -> Proposal:
        """Fix ONLY the field the caller named, then read everything back again (CLAUDE.md section 6)."""
        state = _FIX_STATE[field_]
        clear = {
            "incident_date": {"incident_date": None},
            "incident": {"incident_description": None},
            "hospital": {"hospital_name": None, "hospital_city": None, "hospital_id": None, "hospital_network": None},
            "bill_amount": {} if readback_after else {"bills": None},
            "member": {"member_id": None},
            "documents": {},
        }[field_]
        asks = {
            "incident_date": turn.t("ask_incident_date"), "incident": turn.t("ask_incident_desc"),
            "hospital": turn.t("ask_hospital"), "bill_amount": turn.t("ask_bill"),
            "member": self._ask_member(turn), "documents": turn.t("ask_documents"),
        }
        return self._p(turn, asks[field_], state, slot_updates={**clear, "_fix": field_ if readback_after else None})

    def _finish_field(self, turn: _Turn, updates: dict, next_reply: str, next_state: str) -> Proposal:
        """Save a collected field. Normally go on to the next question; when fixing, read everything back."""
        slots = turn.state.slots
        if slots.get("_fix") or next_state == CONFIRM:
            merged = _merged(slots, {**updates, "_fix": None})
            return self._p(turn, self._readback_text(turn, merged), CONFIRM,
                           slot_updates={**updates, "_fix": None}, interruptible=False)
        return self._p(turn, next_reply, next_state, slot_updates=updates)

    def _readback_text(self, turn: _Turn, slots: dict) -> str:
        policy = self._policy(slots)
        member = self.backend.member(policy, slots.get("member_id", "")) if policy else None
        docs = set(slots.get("documents") or ())
        pending = [d for d in REQUIRED_DOCUMENTS if d not in docs]
        docs_line = (turn.t("docs_pending", docs=prompts.say_documents(pending, turn.language)) if pending
                     else turn.t("docs_complete"))
        try:
            when = prompts.say_date(date.fromisoformat(slots["incident_date"]), turn.language)
        except (KeyError, ValueError):
            when = ""
        return turn.t(
            "readback",
            member=member["name"] if member else "",
            hospital=slots.get("hospital_name", ""), city=slots.get("hospital_city", ""),
            incident=slots.get("incident_description", ""), date=when,
            amount=prompts.say_amount(sum(slots.get("bills") or ())), docs_line=docs_line,
        )

    def _h_anything_else(self, turn: _Turn) -> Proposal:
        answer = parse_yes_no(turn.text)
        e = turn.extraction
        reason = detect_reason(turn.text)
        if not reason and e and e.understood and e.intent in prompts.REASON_KEYS:
            reason = e.intent
        if reason and reason != "other":
            return self._route(turn, reason)
        if answer == "no" or is_goodbye(turn.text) or (e and e.understood and e.intent in ("no", "goodbye")):
            return self._goodbye(turn)
        if answer == "yes" or (e and e.understood and e.intent == "yes"):
            return self._p(turn, turn.t("what_else"), ANYTHING_ELSE)
        return self._fail(turn, turn.t("anything_else"))

    def _h_general(self, turn: _Turn) -> Proposal:
        return self._h_general_like(turn, policy_facts=False)

    def _h_policy_question(self, turn: _Turn) -> Proposal:
        return self._h_general_like(turn, policy_facts=True)

    def _h_general_like(self, turn: _Turn, policy_facts: bool) -> Proposal:
        """GENERAL_QUESTION and POLICY_QUESTION: caller's own facts by code, then the FAQ, then RAG, else callback."""
        text = turn.text
        done = lambda reply: self._p(turn, f"{reply} {turn.t('anything_else')}", ANYTHING_ELSE)

        if policy_facts:
            policy = self._policy(turn.state.slots)
            fact = match_policy_fact(text) if policy else None
            if fact:
                return done(self._policy_fact(turn, policy, fact))

        other = detect_reason(text)
        if other in ("file_claim", "claim_status", "complaint") and not match_faq(text):
            return self._route(turn, other)

        faq_id = match_faq(text)
        e = turn.extraction
        if not faq_id and e and e.understood and e.faq_topic != "none":
            faq_id = e.faq_topic
        if faq_id == "FAQ-06":
            hospital = self.backend.find_hospital(text)
            if hospital:
                return done(self._network_reply(turn, hospital))
            return self._p(turn, turn.t("ask_network"), NETWORK_CHECK)
        if faq_id:
            answer = faq_answer(faq_id, prompts.speech_language(turn.language))
            if answer:
                return done(answer)
        # Not a scripted FAQ in this language: look it up in the docs.
        answer_obj = turn.aux.answer if turn.aux else None
        if answer_obj is not None and getattr(answer_obj, "ok", False):
            return done(answer_obj.text)
        reply = self._p(turn, turn.t("offer_callback"), OFFER_CALLBACK)
        if turn.aux is None or answer_obj is None:
            return replace(reply, needs="rag")
        return reply

    def _policy_fact(self, turn: _Turn, policy: dict, fact: str) -> str:
        lang = turn.language
        if fact == "sum_insured":
            return turn.t("fact_sum_insured", amount=prompts.say_amount(policy["sum_insured"]))
        if fact == "validity":
            return turn.t("fact_validity", start=prompts.say_date(date.fromisoformat(policy["start_date"]), lang),
                          end=prompts.say_date(date.fromisoformat(policy["end_date"]), lang))
        if fact == "members":
            return turn.t("fact_members", members=prompts.join_names([m["name"] for m in policy["members"]], lang))
        return turn.t("fact_status", status=policy["status"])

    def _network_reply(self, turn: _Turn, hospital: dict) -> str:
        key = "network_yes" if hospital["network"] else "network_no"
        return turn.t(key, hospital=hospital["name"], city=hospital["city"])

    def _h_network(self, turn: _Turn) -> Proposal:
        hospital = self.backend.find_hospital(turn.text)
        if not hospital and turn.aux is not None:
            hospital = self.backend.find_hospital(turn.slot_from_llm("hospital_name") or turn.text,
                                                  turn.slot_from_llm("hospital_city"))
        if hospital:
            reply = self._network_reply(turn, hospital)
        elif turn.aux is None:
            return replace(self._p(turn, f"{turn.t('network_unknown')} {turn.t('anything_else')}", ANYTHING_ELSE),
                           needs="extract")
        else:
            reply = turn.t("network_unknown")
        return self._p(turn, f"{reply} {turn.t('anything_else')}", ANYTHING_ELSE)

    def _h_complaint(self, turn: _Turn) -> Proposal:
        text = turn.text.strip()
        if len(text.split()) < 2:
            return self._fail(turn, turn.t("ask_complaint"), retry_llm=False)
        return self._p(turn, f"{turn.t('complaint_registered')} {turn.t('anything_else')}", ANYTHING_ELSE,
                       slot_updates={"complaint_text": text}, actions=("complaint_ticket",))

    def _h_offer_callback(self, turn: _Turn) -> Proposal:
        answer = parse_yes_no(turn.text)
        if answer == "yes":
            return self._p(turn, f"{turn.t('callback_arranged')} {turn.t('anything_else')}", ANYTHING_ELSE,
                           slot_updates={"ticket_note": "question the assistant could not answer"},
                           actions=("callback_ticket",))
        if answer == "no":
            return self._p(turn, f"{turn.t('ok')} {turn.t('anything_else')}", ANYTHING_ELSE)
        return self._fail(turn, turn.t("yes_no_again"), retry_llm=False)

    def _file(self, state: CallState) -> Proposal:
        """Auto state: speak the claim ID after the filing action stored it in the slots."""
        language = state.language
        t = lambda key, **kw: prompts.t(key, language, **kw)
        slots = state.slots
        if slots.get("claim_id"):
            pending = [d for d in REQUIRED_DOCUMENTS if d not in set(slots.get("documents") or ())]
            note = t("pending_note", docs=prompts.say_documents(pending, language)) if pending else ""
            reply = t("claim_filed", claim_id=prompts.say_id(slots["claim_id"]), pending_note=note)
            return Proposal(_tidy(f"{reply} {t('anything_else')}"), ANYTHING_ELSE, language=language,
                            language_locked=state.language_locked)
        return Proposal(
            _tidy(f"{t('filing_failed')} {t('anything_else')}"), ANYTHING_ELSE, language=language,
            language_locked=state.language_locked, slot_updates={"ticket_note": "claim filing failed"},
            actions=("callback_ticket",),
        )

    _HANDLERS = {
        CALL_REASON: _h_call_reason,
        IDENTITY_POLICY_NUMBER: _h_policy_number,
        IDENTITY_DOB: _h_dob,
        IDENTITY_MEMBER: _h_member,
        INCIDENT: _h_incident,
        HOSPITAL: _h_hospital,
        BILL_AMOUNT: _h_bill,
        MORE_BILLS: _h_more_bills,
        DOCUMENTS: _h_documents,
        CONFIRM: _h_confirm,
        CORRECTION_FIELD: _h_correction_field,
        ANYTHING_ELSE: _h_anything_else,
        GENERAL_QUESTION: _h_general,
        POLICY_QUESTION: _h_policy_question,
        NETWORK_CHECK: _h_network,
        COMPLAINT_TEXT: _h_complaint,
        OFFER_CALLBACK: _h_offer_callback,
    }
