from dataclasses import dataclass, field


@dataclass(frozen=True)
class CallState:
    """Immutable snapshot of the call. commit() returns a new one; nothing is edited in place."""

    name: str = "GREETING"
    slots: dict = field(default_factory=dict)
    attempts: int = 0  # failed tries in the current state
    language: str = "en"  # a code from brain/languages.py: en, hi, ta, te, kn, ml, bn, mr, gu, pa
    language_locked: bool = False  # True after the caller asked for a language: STT guesses no longer change it
    identity_verified: bool = False
    call_id: str = ""
