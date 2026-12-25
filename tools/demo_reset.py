"""Clean slate before a demo recording. Nothing is deleted: everything is moved to logs/archive/<time>/.

Run:  python tools/demo_reset.py
Moves old call logs, filed claims, tickets, console status changes, upload links and uploaded files.
data/customers.json (the fixed demo data) is never touched.
"""

import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, LOGS = ROOT / "data", ROOT / "logs"
WRITABLE = ("new_claims.json", "tickets.json", "sms_log.json", "claim_updates.json", "upload_links.json",
            "documents.json")


def main() -> None:
    archive = LOGS / "archive" / time.strftime("%Y%m%d-%H%M%S")
    archive.mkdir(parents=True, exist_ok=True)
    moved = 0
    for f in LOGS.glob("call_*.json"):
        shutil.move(str(f), archive / f.name)
        moved += 1
    for name in WRITABLE:
        f = DATA / name
        if f.exists():
            shutil.move(str(f), archive / name)
            f.write_text("[]", encoding="utf-8")
    if (DATA / "uploads").exists():
        shutil.move(str(DATA / "uploads"), archive / "uploads")
    print(f"Archived {moved} call logs and the demo data to {archive.relative_to(ROOT)}. Console is clean.")


if __name__ == "__main__":
    main()
