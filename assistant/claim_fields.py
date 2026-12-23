"""Validate and save claim details (hard rules 2 and 3: raw words in, clean values out). No LLM, no speech here."""

from datetime import date

from core.numbers import format_indian, parse_amount
from core.validators import check_bill_amount, check_incident_date, parse_date

from .calldata import CallData

FIELDS = ("incident", "incident_date", "hospital_name", "hospital_city", "bill_amount")
LABEL = {
    "incident": "what happened",
    "incident_date": "date of admission",
    "hospital_name": "hospital name",
    "hospital_city": "hospital city",
    "bill_amount": "bill amount",
}
MAX_ATTEMPTS = 3


def missing_fields(data: CallData) -> list[str]:
    return [f for f in FIELDS if not _value(data, f)]


def _value(data: CallData, field: str):
    return {
        "incident": data.incident_description,
        "incident_date": data.incident_date,
        "hospital_name": data.hospital_name,
        "hospital_city": data.hospital_city,
        "bill_amount": data.bill_amount,
    }[field]


def apply_fields(data: CallData, backend, raw: dict[str, str], today: date | None = None
                 ) -> tuple[list[str], dict[str, str]]:
    """Save every valid field in `raw`. Returns (saved field names, {field: what to ask again})."""
    today = today or backend.today()
    policy = backend.policy(data.policy_number) or {}
    saved: list[str] = []
    problems: dict[str, str] = {}

    for field, text in raw.items():
        text = (text or "").strip()
        if field not in FIELDS or not text:
            continue
        ok, ask = _apply_one(data, backend, policy, field, text, today)
        if ok:
            saved.append(field)
            data.attempts.pop(field, None)
        else:
            problems[field] = ask
            data.attempts[field] = data.attempts.get(field, 0) + 1
    return saved, problems


def too_many_attempts(data: CallData, fields) -> bool:
    return any(data.attempts.get(f, 0) >= MAX_ATTEMPTS for f in fields)


def _apply_one(data: CallData, backend, policy: dict, field: str, text: str, today: date) -> tuple[bool, str]:
    if field == "incident":
        if len(text) < 3:
            return False, "ask the caller to say in a few words why the patient was treated"
        data.incident_description = text[:200]
        data.allow_numbers(text)
        return True, ""
    if field == "incident_date":
        d = parse_date(text, today)
        if d is None:
            return False, "date not clear: ask for the admission date with day, month and year"
        start = date.fromisoformat(policy.get("start_date", "1900-01-01"))
        end = date.fromisoformat(policy.get("end_date", "2999-12-31"))
        verdict = check_incident_date(d, start, end, today)
        if verdict == "future":
            return False, "that date is in the future: ask for the correct admission date"
        if verdict == "outside":
            return False, "that date is outside the policy period: ask them to confirm the admission date"
        data.incident_date = d.isoformat()
        data.allow_numbers(d.day, d.year)
        return True, ""
    if field in ("hospital_name", "hospital_city"):
        if len(text) < 2:
            return False, f"ask the caller to repeat the {LABEL[field]}"
        if field == "hospital_name":
            data.hospital_name = text[:80]
        else:
            data.hospital_city = text[:60]
        _strip_city_from_name(data)
        data.allow_numbers(text)
        _refresh_network(data, backend)
        return True, ""
    if field == "bill_amount":
        amount = parse_amount(text)
        if amount is None:
            return False, "amount not clear: ask the caller to say the bill amount again"
        verdict = check_bill_amount(amount, policy.get("sum_insured", 10**9))
        if verdict == "low":
            return False, "that amount looks too small: ask the caller to say the total bill amount again"
        if verdict == "high":
            return False, "that amount is above the sum insured: ask the caller to say the bill amount again"
        data.bill_amount = amount
        data.allow_numbers(amount, format_indian(amount))
        return True, ""
    return False, "unknown field"


def _strip_city_from_name(data: CallData) -> None:
    """'Sunrise Hospital Lucknow' + city 'Lucknow' -> name 'Sunrise Hospital' (so the readback says the city once)."""
    name, city = data.hospital_name.strip(), data.hospital_city.strip()
    if city and name.lower().endswith(city.lower()) and len(name) > len(city):
        data.hospital_name = name[: -len(city)].rstrip(" ,-")


def _refresh_network(data: CallData, backend) -> None:
    if not data.hospital_name:
        return
    found = backend.find_hospital(data.hospital_name, data.hospital_city)
    data.hospital_network = bool(found and found["network"]) if found else False
    data.hospital_id = found["hospital_id"] if found else ""
