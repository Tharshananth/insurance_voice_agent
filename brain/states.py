from .spec import StateSpec

GREETING = "GREETING"
CALL_REASON = "CALL_REASON"
IDENTITY_POLICY_NUMBER = "IDENTITY_POLICY_NUMBER"
IDENTITY_DOB = "IDENTITY_DOB"
IDENTITY_MEMBER = "IDENTITY_MEMBER"
INCIDENT = "INCIDENT"
HOSPITAL = "HOSPITAL"
BILL_AMOUNT = "BILL_AMOUNT"
MORE_BILLS = "MORE_BILLS"
DOCUMENTS = "DOCUMENTS"
CONFIRM = "CONFIRM"  # the readback is spoken just before this state (not interruptible), then we listen
CORRECTION_FIELD = "CORRECTION_FIELD"
FILE = "FILE"  # auto: speaks the claim ID after the filing action ran
ANYTHING_ELSE = "ANYTHING_ELSE"
GENERAL_QUESTION = "GENERAL_QUESTION"
POLICY_QUESTION = "POLICY_QUESTION"
NETWORK_CHECK = "NETWORK_CHECK"
COMPLAINT_TEXT = "COMPLAINT_TEXT"
OFFER_CALLBACK = "OFFER_CALLBACK"
ENDED = "ENDED"

# Endpointing defaults from CLAUDE.md section 5 (callers pause while reading numbers).
SHORT_ANSWER = {"min_delay": 0.5, "max_delay": 2.5}
NUMBER = {"min_delay": 1.5, "max_delay": 4.0}
FREE_TEXT = {"min_delay": 0.8, "max_delay": 3.0}
LONG_FREE_TEXT = {"min_delay": 1.0, "max_delay": 4.0}


def _spec(name, endpointing, slot=None, *, interruptible=True, identity=False, auto=False) -> StateSpec:
    return StateSpec(
        name=name, endpointing=endpointing, interruptible=interruptible, slot=slot,
        requires_identity=identity, auto=auto,
    )


STATES: dict[str, StateSpec] = {
    s.name: s
    for s in [
        # The greeting holds the recording notice, so it cannot be interrupted.
        _spec(GREETING, SHORT_ANSWER, interruptible=False, auto=True),
        _spec(CALL_REASON, SHORT_ANSWER, "reason"),
        _spec(IDENTITY_POLICY_NUMBER, NUMBER, "policy_number"),
        _spec(IDENTITY_DOB, NUMBER, "dob"),
        _spec(IDENTITY_MEMBER, SHORT_ANSWER, "member", identity=True),
        _spec(INCIDENT, FREE_TEXT, "incident", identity=True),
        _spec(HOSPITAL, FREE_TEXT, "hospital", identity=True),
        _spec(BILL_AMOUNT, NUMBER, "bill_amount", identity=True),
        _spec(MORE_BILLS, SHORT_ANSWER, identity=True),
        _spec(DOCUMENTS, FREE_TEXT, "documents", identity=True),
        _spec(CONFIRM, SHORT_ANSWER, identity=True),
        _spec(CORRECTION_FIELD, SHORT_ANSWER, identity=True),
        _spec(FILE, SHORT_ANSWER, identity=True, auto=True),
        _spec(ANYTHING_ELSE, SHORT_ANSWER),
        _spec(GENERAL_QUESTION, FREE_TEXT),
        _spec(POLICY_QUESTION, FREE_TEXT, identity=True),
        _spec(NETWORK_CHECK, FREE_TEXT),
        _spec(COMPLAINT_TEXT, LONG_FREE_TEXT, identity=True),
        _spec(OFFER_CALLBACK, SHORT_ANSWER),
        _spec(ENDED, SHORT_ANSWER),
    ]
}

# The six reasons a caller can give (CLAUDE.md section 6).
REASONS = ("file_claim", "claim_status", "policy_question", "general_question", "complaint", "other")
