"""One JSON log per call in logs/ (Phase 5). Rewritten after every turn, so a dropped call still leaves a file."""

import json
import os
import time
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"


class CallLog:
    def __init__(self, call_id: str, log_dir: Path | str | None = None) -> None:
        self.call_id = call_id
        self.dir = Path(log_dir) if log_dir else LOG_DIR
        self.started = time.time()
        self.turns: list[dict] = []
        self.states_visited: list[str] = ["greeting"]
        self.attempts: dict[str, int] = {}
        self.language = "en"
        self.reason = ""
        self.claim_id = ""
        self.ticket_id = ""
        self.identity_verified = False
        self.events: list = []  # tool and language events from the call data
        self.room = ""  # LiveKit room name: the demo web pages find the call by it
        self.live = True  # False once the call has ended
        self.pending_user = ""  # caller words heard but not yet answered (live console)

    def turn(self, state: str, user_text: str, reply: str, new_state: str, metrics: dict | None = None,
             attempts: int = 0, detected: dict | None = None, tools: list | None = None,
             guardrail: list | None = None, interrupted: bool = False) -> None:
        self.turns.append({
            "t": round(time.time() - self.started, 2), "state": state, "user": user_text, "agent": reply,
            "next_state": new_state, "metrics": metrics or {},
            "detected": detected or {},  # stt_tag, language used for the reply, voice language
            "tools": tools or [], "guardrail": guardrail or [], "interrupted": interrupted,
        })
        if new_state != self.states_visited[-1]:
            self.states_visited.append(new_state)
        if attempts:
            self.attempts[state] = max(self.attempts.get(state, 0), attempts)

    def update(self, *, language: str = "", identity_verified: bool = False, reason: str = "", claim_id: str = "",
               ticket_id: str = "") -> None:
        """Pick up facts from the call data (empty values keep what is already known)."""
        self.language = language or self.language
        self.identity_verified = identity_verified or self.identity_verified
        self.reason = reason or self.reason
        self.claim_id = claim_id or self.claim_id
        self.ticket_id = ticket_id or self.ticket_id

    @property
    def outcome(self) -> str:
        if self.claim_id:
            return "claim_filed"
        if self.reason == "claim_status" and self.identity_verified and len(self.turns) > 1:
            return "status_given"
        if self.ticket_id:
            return "ticket"
        if "ended" in self.states_visited:
            return "answered"
        return "dropped"

    def to_dict(self) -> dict:
        return {
            "call_id": self.call_id, "room": self.room, "live": self.live, "pending_user": self.pending_user,
            "started_at": round(self.started, 1), "language": self.language, "reason": self.reason,
            "identity_verified": self.identity_verified, "outcome": self.outcome, "claim_id": self.claim_id,
            "ticket_id": self.ticket_id, "states_visited": self.states_visited,
            "attempts_per_state": self.attempts, "duration_s": round(time.time() - self.started, 1),
            "events": self.events, "turns": self.turns,
        }

    def save(self) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"call_{self.call_id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return path
