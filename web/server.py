"""Demo web app: caller page, insurer console and document upload page.

Run:  python -m uvicorn web.server:app --host 0.0.0.0 --port 8000
Reads what the agent writes (logs/, data/*.json) and adds insurer actions. Local demo only: no login.
"""

import json
import os
import socket
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mock_backend import MockBackend

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
LOGS = ROOT / "logs"
UPLOADS = ROOT / "data" / "uploads"
MAX_UPLOAD = 10 * 1024 * 1024
ALLOWED_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".webp"}
DOC_TYPES = {"discharge_summary": "Discharge summary", "hospital_bill": "Hospital bill",
             "pharmacy_bill": "Pharmacy bill", "prescription": "Prescription", "lab_report": "Lab report",
             "other": "Other"}

load_dotenv(ROOT / ".env")
app = FastAPI(title="XYZ Claims demo")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def backend() -> MockBackend:
    return MockBackend()  # small JSON files: read fresh on every request so the console is always current


def lan_base(request: Request) -> str:
    """Base URL a phone on the same Wi-Fi can open. PUBLIC_BASE_URL (e.g. a tunnel) wins."""
    if os.getenv("PUBLIC_BASE_URL"):
        return os.environ["PUBLIC_BASE_URL"].rstrip("/")
    port = request.url.port or 8000
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # UDP connect sends nothing; it only picks the LAN interface
            ip = s.getsockname()[0]
    except OSError:
        ip = request.url.hostname or "localhost"
    return f"http://{ip}:{port}"


# ---- pages -------------------------------------------------------------------------------------

@app.get("/")
def home():
    return RedirectResponse("/console")


@app.get("/call")
def call_page():
    return FileResponse(STATIC / "call.html")


@app.get("/console")
def console_page():
    return FileResponse(STATIC / "console.html")


@app.get("/u/{token}")
def upload_page(token: str):
    return FileResponse(STATIC / "upload.html")


# ---- caller ------------------------------------------------------------------------------------

@app.post("/api/token")
def make_token():
    from livekit import api
    url, key, secret = os.getenv("LIVEKIT_URL"), os.getenv("LIVEKIT_API_KEY"), os.getenv("LIVEKIT_API_SECRET")
    if not (url and key and secret):
        raise HTTPException(500, "LiveKit settings missing in .env")
    room = f"claims-{uuid.uuid4().hex[:8]}"
    token = (api.AccessToken(key, secret).with_identity(f"caller-{uuid.uuid4().hex[:6]}").with_name("Caller")
             .with_grants(api.VideoGrants(room_join=True, room=room)).to_jwt())
    return {"url": url, "token": token, "room": room}


def _read_log(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _logs(limit: int = 40) -> list[dict]:
    files = sorted(LOGS.glob("call_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    out = []
    for f in files:
        d = _read_log(f)
        if d:
            d["updated_at"] = f.stat().st_mtime
            out.append(d)
    return out


@app.get("/api/room/{room}")
def room_state(room: str, request: Request):
    call = next((c for c in _logs(15) if c.get("room") == room), None)
    if call is None:
        return {"call": None, "links": []}
    links = [{**link, "url": f"{lan_base(request)}/u/{link['token']}"}
             for link in backend().upload_links() if link["call_id"] == call["call_id"]]
    turns = [{"user": t["user"], "agent": t["agent"]} for t in call["turns"]]
    return {"call": {"call_id": call["call_id"], "live": call.get("live", False), "turns": turns,
                     "pending_user": call.get("pending_user", "")}, "links": links}


# ---- insurer console ---------------------------------------------------------------------------

def _people(b: MockBackend, policy_number: str, member_id: str = "") -> tuple[str, str]:
    policy = b.policy(policy_number) if policy_number else None
    if not policy:
        return "", ""
    holder = b.holder(policy)
    member = b.member(policy, member_id) if member_id else None
    return (holder or {}).get("name", ""), (member or {}).get("name", "")


@app.get("/api/state")
def state(request: Request):
    """Everything the console shows, in one poll."""
    b = backend()
    docs = b.documents()
    calls = []
    for c in _logs():
        holder, _ = _people(b, _policy_of(c))
        holder = holder or next((e.get("holder", "") for e in c.get("events", []) if e.get("kind") == "verified"), "")
        started = c.get("started_at") or c["updated_at"] - (c.get("duration_s") or 0)
        calls.append({
            "call_id": c["call_id"], "live": c.get("live", False) and _fresh(c), "started_at": started,
            "updated_at": c["updated_at"], "duration_s": c.get("duration_s"), "reason": c.get("reason", ""),
            "outcome": c.get("outcome", ""), "language": c.get("language", ""), "verified": c.get("identity_verified"),
            "holder": holder, "claim_id": c.get("claim_id", ""), "turns": len(c.get("turns", [])),
        })
    claims = []
    for c in sorted(b.all_claims(), key=lambda c: c.get("status_date", ""), reverse=True):
        holder, patient = _people(b, c["policy_number"], c.get("member_id", ""))
        hospital = (b.hospital(c["hospital_id"]) or {}).get("name") if c.get("hospital_id") else None
        amount = c.get("claimed_amount") or sum(c.get("bills") or [])
        claims.append({
            "claim_id": c["claim_id"], "policy_number": c["policy_number"], "holder": holder, "patient": patient,
            "reason": c.get("reason") or c.get("incident_description", ""), "amount": amount,
            "hospital": hospital or c.get("hospital_name", ""), "status": c["status"],
            "status_date": c.get("status_date", ""), "status_note": c.get("status_note") or "",
            "pending_documents": c.get("pending_documents") or [], "new": "idempotency_key" in c,
            "documents": [d for d in docs if d["claim_id"] == c["claim_id"]],
        })
    tickets = []
    for t in reversed(b.tickets()):
        holder, _ = _people(b, t.get("policy_number", ""))
        tickets.append({**t, "holder": holder})
    return {"calls": calls, "claims": claims, "tickets": tickets, "statuses": list(b.CLAIM_STATUSES),
            "doc_types": DOC_TYPES, "upload_base": lan_base(request)}


def _policy_of(call: dict) -> str:
    for e in call.get("events", []):
        if e.get("kind") == "policy_found" and e.get("policy_number"):
            return e["policy_number"]
    return ""


def _fresh(call: dict) -> bool:
    """A call whose agent crashed never writes live=false: treat it as ended after 10 quiet minutes."""
    import time
    return time.time() - call["updated_at"] < 600


@app.get("/api/calls/{call_id}")
def call_detail(call_id: str):
    path = LOGS / f"call_{call_id}.json"
    if not call_id.isalnum() or not path.exists():
        raise HTTPException(404)
    d = _read_log(path) or {}
    return {k: d.get(k) for k in ("call_id", "live", "pending_user", "reason", "outcome", "language", "claim_id",
                                   "ticket_id", "identity_verified", "events", "turns", "duration_s")}


class StatusChange(BaseModel):
    status: str
    note: str = ""


@app.post("/api/claims/{claim_id}/status")
def change_status(claim_id: str, body: StatusChange):
    try:
        return backend().update_claim_status(claim_id, body.status, body.note)
    except KeyError:
        raise HTTPException(404, "no such claim")
    except ValueError as e:
        raise HTTPException(400, str(e))


class TicketChange(BaseModel):
    status: str
    review_note: str = ""


@app.post("/api/tickets/{ticket_id}")
def change_ticket(ticket_id: str, body: TicketChange):
    try:
        return backend().update_ticket(ticket_id, body.status, body.review_note)
    except KeyError:
        raise HTTPException(404, "no such ticket")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/files/{doc_id}")
def get_file(doc_id: str):
    doc = next((d for d in backend().documents() if d["doc_id"] == doc_id), None)
    if doc is None:
        raise HTTPException(404)
    path = UPLOADS / doc["claim_id"] / doc["stored_as"]
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, filename=doc["filename"])


# ---- document upload (caller's phone) ----------------------------------------------------------

@app.get("/api/upload/{token}")
def upload_info(token: str):
    b = backend()
    link = b.upload_link(token)
    if link is None:
        raise HTTPException(404, "This link is not valid.")
    holder, _ = _people(b, link["policy_number"])
    return {"claim_id": link["claim_id"], "first_name": holder.split()[0] if holder else "",
            "doc_types": DOC_TYPES, "uploaded": [{"doc_type": d["doc_type"], "filename": d["filename"]}
                                                 for d in b.documents(link["claim_id"])]}


@app.post("/api/upload/{token}")
async def upload(token: str, doc_type: str = Form(...), file: UploadFile = File(...)):
    b = backend()
    link = b.upload_link(token)
    if link is None:
        raise HTTPException(404, "This link is not valid.")
    if doc_type not in DOC_TYPES:
        raise HTTPException(400, "Choose a document type.")
    name = Path(file.filename or "file").name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "Please upload a PDF or a photo (JPG, PNG).")
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(400, "File is larger than 10 MB.")
    if not content:
        raise HTTPException(400, "The file is empty.")
    doc = b.add_document(token, name[:120], doc_type, len(content), ext)
    folder = UPLOADS / doc["claim_id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / doc["stored_as"]).write_bytes(content)
    return {"doc_id": doc["doc_id"], "doc_type": doc_type, "filename": doc["filename"]}
