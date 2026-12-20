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
        self.states_visited: list[str] = ["GREETING"]
        self.attempts: dict[str, int] = {}
        self.language = "en"
        self.reason = ""
        self.claim_id = ""
        self.ticket_id = ""
        self.identity_verified = False

    def turn(self, state: str, user_text: str, reply: str, new_state: str, metrics: dict | None = None,
             attempts: int = 0) -> None:
        self.turns.append({
            "t": round(time.time() - self.started, 2), "state": state, "user": user_text, "agent": reply,
            "next_state": new_state, "metrics": metrics or {},
        })
        if new_state != self.states_visited[-1]:
            self.states_visited.append(new_state)
        if attempts:
            self.attempts[state] = max(self.attempts.get(state, 0), attempts)

    def update(self, state) -> None:
        """Pick up facts from the committed CallState."""
        self.language = state.language
        self.identity_verified = state.identity_verified
        self.reason = state.slots.get("reason", self.reason)
        self.claim_id = state.slots.get("claim_id", self.claim_id)
        self.ticket_id = state.slots.get("ticket_id", self.ticket_id)

    @property
    def outcome(self) -> str:
        if self.claim_id:
            return "claim_filed"
        if self.reason == "claim_status" and self.identity_verified and "ANYTHING_ELSE" in self.states_visited:
            return "status_given"
        if self.ticket_id:
            return "ticket"
        if "ENDED" in self.states_visited:
            return "answered"
        return "dropped"

    def to_dict(self) -> dict:
        return {
            "call_id": self.call_id, "language": self.language, "reason": self.reason,
            "identity_verified": self.identity_verified, "outcome": self.outcome, "claim_id": self.claim_id,
            "ticket_id": self.ticket_id, "states_visited": self.states_visited,
            "attempts_per_state": self.attempts, "duration_s": round(time.time() - self.started, 1),
            "turns": self.turns,
        }

    def save(self) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"call_{self.call_id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return path
