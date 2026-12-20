from dataclasses import dataclass, field


@dataclass(frozen=True)
class StateSpec:
    name: str
    endpointing: dict  # {"min_delay": float, "max_delay": float}
    interruptible: bool  # False for readbacks/disclosures
    slot: str | None  # what this state collects
    max_attempts: int = 3
    escalation: list[str] = field(default_factory=lambda: ["reprompt", "example", "callback_ticket"])
    requires_identity: bool = False
    auto: bool = False  # True: the agent speaks this state's reply by itself on entering it (no caller turn)
