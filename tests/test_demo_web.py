"""Demo console: insurer actions in the mock backend, and the web server endpoints (no LiveKit needed)."""

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from mock_backend import MockBackend


@pytest.fixture
def backend(tmp_path):
    shutil.copy("data/customers.json", tmp_path / "customers.json")
    return MockBackend(tmp_path)


def test_status_change_is_an_overlay_and_the_agent_sees_it(backend, tmp_path):
    before = (tmp_path / "customers.json").read_text(encoding="utf-8")
    backend.update_claim_status("CLM-2026-0027", "under_review", "Documents received, being assessed.")
    claim = next(c for c in backend.claims_for_policy("HP-10023457") if c["claim_id"] == "CLM-2026-0027")
    assert claim["status"] == "under_review" and claim["pending_documents"] == []
    assert claim["status_note"].startswith("Documents received")
    assert (tmp_path / "customers.json").read_text(encoding="utf-8") == before  # never written
    with pytest.raises(ValueError):
        backend.update_claim_status("CLM-2026-0027", "approved")
    with pytest.raises(KeyError):
        backend.update_claim_status("CLM-2026-9999", "under_review")


def test_ticket_review(backend):
    t = backend.create_ticket("callback", "call1", "HP-10023456", "wants a human")
    assert backend.tickets()[0]["status"] == "open"
    backend.update_ticket(t["ticket_id"], "done", "Called back")
    assert backend.tickets()[0] == {**t, "status": "done", "review_note": "Called back"}


def test_upload_link_is_one_per_call_and_claim_and_documents_attach(backend):
    a = backend.create_upload_link("CLM-2026-0027", "call1", "HP-10023457")
    assert backend.create_upload_link("CLM-2026-0027", "call1", "HP-10023457") == a
    doc = backend.add_document(a["token"], "bill.jpg", "hospital_bill", 1234, ".jpg")
    assert doc["claim_id"] == "CLM-2026-0027" and doc["stored_as"] == "DOC-1001.jpg"
    assert backend.documents("CLM-2026-0027") == [doc]
    with pytest.raises(KeyError):
        backend.add_document("nope", "x.pdf", "other", 1)


@pytest.fixture
def client(backend, tmp_path, monkeypatch):
    from web import server
    monkeypatch.setattr(server, "backend", lambda: MockBackend(tmp_path))
    monkeypatch.setattr(server, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(server, "UPLOADS", tmp_path / "uploads")
    (tmp_path / "logs").mkdir()
    log = {"call_id": "abc123", "room": "claims-x", "live": True, "pending_user": "", "turns": [
        {"user": "hi", "agent": "Hello", "tools": []}], "events": [{"t": 1, "kind": "policy_found",
                                                                    "policy_number": "HP-10023457"}]}
    (tmp_path / "logs" / "call_abc123.json").write_text(json.dumps(log), encoding="utf-8")
    return TestClient(server.app)


def test_pages_and_state(client):
    for page in ("/console", "/call", "/u/anything"):
        assert client.get(page).status_code == 200
    s = client.get("/api/state").json()
    assert s["calls"][0]["holder"] == "Lakshmi Narayanan" and s["calls"][0]["live"]
    assert any(c["claim_id"] == "CLM-2026-0027" for c in s["claims"])
    assert client.get("/api/calls/abc123").json()["turns"][0]["agent"] == "Hello"
    assert client.get("/api/calls/..%2Fx").status_code == 404


def test_upload_flow_and_room_link(client, backend):
    link = backend.create_upload_link("CLM-2026-0027", "abc123", "HP-10023457")
    info = client.get(f"/api/upload/{link['token']}").json()
    assert info["claim_id"] == "CLM-2026-0027" and info["first_name"] == "Lakshmi"
    r = client.post(f"/api/upload/{link['token']}", data={"doc_type": "discharge_summary"},
                    files={"file": ("summary.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code == 200, r.text
    doc_id = r.json()["doc_id"]
    assert client.get(f"/files/{doc_id}").content == b"%PDF-1.4 test"
    bad = client.post(f"/api/upload/{link['token']}", data={"doc_type": "other"},
                      files={"file": ("run.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 400
    assert client.get("/api/upload/nope").status_code == 404
    room = client.get("/api/room/claims-x").json()
    assert room["links"][0]["url"].endswith(f"/u/{link['token']}")


def test_console_actions(client):
    assert client.post("/api/claims/CLM-2026-0027/status", json={"status": "query_raised", "note": "Need bill"}).status_code == 200
    claim = next(c for c in client.get("/api/state").json()["claims"] if c["claim_id"] == "CLM-2026-0027")
    assert claim["status"] == "query_raised"
    assert client.post("/api/claims/CLM-2026-0027/status", json={"status": "approved"}).status_code == 400
