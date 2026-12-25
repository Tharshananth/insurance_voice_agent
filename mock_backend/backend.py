"""Mock insurer backend. Reads data/customers.json (never written) and keeps everything the agent
creates in separate writable files: new_claims.json, tickets.json, sms_log.json (CLAUDE.md 4b).
All data is fake.
"""

import hashlib
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Words that appear in many hospital names and so say nothing about which hospital it is.
_GENERIC = {
    "hospital", "hospitals", "multispeciality", "multispecialty", "centre", "center", "nursing", "home",
    "medical", "clinic", "institute", "the", "of", "and", "general", "care", "childrens", "children", "s",
}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower().replace("'", ""))


def _atomic_write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


class MockBackend:
    def __init__(self, data_dir: Path | str | None = None, today: date | None = None) -> None:
        self.dir = Path(data_dir) if data_dir else DATA_DIR
        with open(self.dir / "customers.json", encoding="utf-8") as f:
            self._db = json.load(f)
        self._today = today

    # ---- reading --------------------------------------------------------------

    def today(self) -> date:
        return self._today or date.today()

    @property
    def company(self) -> dict:
        return self._db["company"]

    @property
    def plan(self) -> dict:
        return self._db["plan"]

    def policy(self, policy_number: str) -> dict | None:
        for p in self._db["policies"]:
            if p["policy_number"] == policy_number:
                return p
        return None

    def holder(self, policy: dict) -> dict | None:
        for c in self._db["customers"]:
            if c["customer_id"] == policy["holder_customer_id"]:
                return c
        return None

    def member(self, policy: dict, member_id: str) -> dict | None:
        return next((m for m in policy["members"] if m["member_id"] == member_id), None)

    def hospital(self, hospital_id: str) -> dict | None:
        return next((h for h in self._db["hospitals"] if h["hospital_id"] == hospital_id), None)

    def find_hospital(self, name: str, city: str = "") -> dict | None:
        """Best match by distinctive words of the name. 'Apollo' matches nothing in this demo list."""
        query = set(_tokens(name))
        city_tokens = set(_tokens(city))
        best, best_score = None, 0
        for h in self._db["hospitals"]:
            distinctive = set(_tokens(h["name"])) - _GENERIC
            hits = len(distinctive & query)
            if hits == 0:
                continue
            score = hits * 2 + (1 if city_tokens & set(_tokens(h["city"])) else 0)
            if score > best_score:
                best, best_score = h, score
        return best

    def _read(self, name: str) -> list:
        path = self.dir / name
        if not path.exists():
            return []
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def new_claims(self) -> list[dict]:
        return self._read("new_claims.json")

    def all_claims(self) -> list[dict]:
        """customers.json claims + claims filed by the agent, with the insurer console's status changes applied."""
        updates = {u["claim_id"]: u for u in self._read("claim_updates.json")}
        out = []
        for c in [dict(c) for c in self._db["claims"]] + self.new_claims():
            if (u := updates.get(c["claim_id"])):
                c.update(status=u["status"], status_date=u["status_date"], status_note=u.get("status_note") or None)
                if u["status"] != "documents_pending":
                    c["pending_documents"] = []
            out.append(c)
        return out

    def claims_for_policy(self, policy_number: str) -> list[dict]:
        return [c for c in self.all_claims() if c["policy_number"] == policy_number]

    # ---- writing (idempotent) ---------------------------------------------------

    def _claim_id_for(self, key: str, taken: set[str]) -> str:
        year = self.today().year
        n = 5000 + int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:8], 16) % 4000
        while f"CLM-{year}-{n:04d}" in taken:
            n += 1
        return f"CLM-{year}-{n:04d}"

    def file_claim(self, idempotency_key: str, record: dict) -> dict:
        """Create a claim. Calling again with the same key returns the SAME claim, writes nothing new."""
        existing = self.new_claims()
        for c in existing:
            if c.get("idempotency_key") == idempotency_key:
                return c
        taken = {c["claim_id"] for c in self._db["claims"]} | {c["claim_id"] for c in existing}
        claim = {
            "claim_id": self._claim_id_for(idempotency_key, taken),
            "idempotency_key": idempotency_key,
            "status": "submitted",
            "status_date": self.today().isoformat(),
            "status_note": "Claim registered.",
            "settled_amount": None,
            "query": None,
            **record,
        }
        _atomic_write(self.dir / "new_claims.json", existing + [claim])
        return claim

    def create_ticket(self, kind: str, call_id: str, policy_number: str = "", note: str = "") -> dict:
        """Callback or complaint ticket. One ticket per (call, kind, note): repeating returns the same one."""
        tickets = self._read("tickets.json")
        for t in tickets:
            # callbacks: one per call whatever the reason; other kinds: one per (call, note)
            if t["call_id"] == call_id and t["kind"] == kind and (kind == "callback" or t["note"] == note):
                return t
        ticket = {
            "ticket_id": f"TKT-{1001 + len(tickets)}",
            "kind": kind,
            "call_id": call_id,
            "policy_number": policy_number,
            "note": note,
            "created": self.today().isoformat(),
        }
        _atomic_write(self.dir / "tickets.json", tickets + [ticket])
        return ticket

    # ---- insurer console (demo) -------------------------------------------------

    CLAIM_STATUSES = ("submitted", "under_review", "documents_pending", "query_raised")

    def update_claim_status(self, claim_id: str, status: str, note: str = "") -> dict:
        """Insurer changes a claim's status. Stored as an overlay; customers.json is never written."""
        if status not in self.CLAIM_STATUSES:
            raise ValueError(f"unknown status {status}")
        if not any(c["claim_id"] == claim_id for c in self.all_claims()):
            raise KeyError(claim_id)
        updates = [u for u in self._read("claim_updates.json") if u["claim_id"] != claim_id]
        update = {"claim_id": claim_id, "status": status, "status_date": self.today().isoformat(),
                  "status_note": (note or "").strip()[:200]}
        _atomic_write(self.dir / "claim_updates.json", updates + [update])
        return update

    def tickets(self) -> list[dict]:
        return [{"status": "open", "review_note": "", **t} for t in self._read("tickets.json")]

    def update_ticket(self, ticket_id: str, status: str, review_note: str = "") -> dict:
        if status not in ("open", "done"):
            raise ValueError(status)
        tickets = self._read("tickets.json")
        for t in tickets:
            if t["ticket_id"] == ticket_id:
                t["status"], t["review_note"] = status, (review_note or "").strip()[:300]
                _atomic_write(self.dir / "tickets.json", tickets)
                return t
        raise KeyError(ticket_id)

    def create_upload_link(self, claim_id: str, call_id: str, policy_number: str) -> dict:
        """One link per (call, claim): asking again returns the same token."""
        links = self._read("upload_links.json")
        for link in links:
            if link["call_id"] == call_id and link["claim_id"] == claim_id:
                return link
        link = {"token": os.urandom(6).hex(), "claim_id": claim_id, "call_id": call_id,
                "policy_number": policy_number, "created": self.today().isoformat()}
        _atomic_write(self.dir / "upload_links.json", links + [link])
        return link

    def upload_links(self) -> list[dict]:
        return self._read("upload_links.json")

    def upload_link(self, token: str) -> dict | None:
        return next((link for link in self.upload_links() if link["token"] == token), None)

    def add_document(self, token: str, filename: str, doc_type: str, size: int, ext: str = "") -> dict:
        link = self.upload_link(token)
        if link is None:
            raise KeyError(token)
        docs = self._read("documents.json")
        doc_id = f"DOC-{1001 + len(docs)}"
        doc = {"doc_id": doc_id, "claim_id": link["claim_id"], "call_id": link["call_id"],
               "policy_number": link["policy_number"], "doc_type": doc_type, "filename": filename, "size": size,
               "stored_as": f"{doc_id}{ext}", "uploaded": self.today().isoformat()}
        _atomic_write(self.dir / "documents.json", docs + [doc])
        return doc

    def documents(self, claim_id: str = "") -> list[dict]:
        docs = self._read("documents.json")
        return [d for d in docs if d["claim_id"] == claim_id] if claim_id else docs

    def log_sms(self, call_id: str, policy_number: str, claim_id: str, text: str) -> dict:
        """Mock SMS: written to a file, nothing is sent. One per (call, claim)."""
        log = self._read("sms_log.json")
        for s in log:
            if s["call_id"] == call_id and s["claim_id"] == claim_id:
                return s
        holder_last4 = ""
        policy = self.policy(policy_number)
        if policy and (h := self.holder(policy)):
            holder_last4 = h["mobile_last4"]
        sms = {"call_id": call_id, "claim_id": claim_id, "to_last4": holder_last4, "text": text}
        _atomic_write(self.dir / "sms_log.json", log + [sms])
        return sms
