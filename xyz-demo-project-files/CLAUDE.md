# CLAUDE.md: Master guide for the Health-Insurance Claims Voice Agent

This file is the single source of truth for this project.
Read ALL of it before doing anything. Re-read it at the start of every new conversation.
Then read PROGRESS.md to see where we are.

The project owner (the user) prefers short, simple messages. Keep your reports short and clear.
The user will usually reply with only: "approved", "pass", "next", or a short description of a problem.

---

## 1. What we are building

A voice AI agent that answers calls from health-insurance customers in **Hindi, English and Tamil** (including mixed Hinglish).

It does two jobs:
1. **File a reimbursement claim** in one conversation: check the caller's identity, collect the claim details, read them back, get confirmation, file the claim, and give a claim ID.
2. **Answer basic questions**: claim status, documents needed, cashless vs reimbursement, claim timeline, how to upload documents, network hospitals.

It **files** claims. It **never approves** claims and **never promises** any payout.

### Current stage: PROTOTYPE
- 1 or 2 testers will try it through a **web browser link** (no phone number yet).
- Backend is a **mock** with **fake data only**.
- Goal: a working, stable, pleasant experience that we can measure. Not production yet.

### Success for the prototype (end of Phase 7)
- A tester can file a full claim by voice in Hindi and in English, start to finish, without help.
- A tester can check a claim status and ask the 5 FAQ questions.
- The agent never loops forever, never files a claim twice, never says "approved".
- We have per-state latency numbers (p50/p95) from test sessions.
- The agent runs on LiveKit Cloud (Mumbai) and testers open it from a link on their phone.

### Not in scope now (later)
Real phone numbers (SIP, KYC), real insurer APIs, SMS/WhatsApp, policy-document question answering (RAG),
live language switching mid-call, provider fallbacks, cached audio for all prompts, advanced tuning.

---

## 2. Technology (exact versions: do not change without asking)

| Item | Version / setting |
|---|---|
| OS of the user | Windows, PowerShell, Antigravity IDE |
| Python | 3.12 (64-bit), venv created with `py -3.12 -m venv .venv` |
| livekit-agents[sarvam] | ==1.9.5 (never upgrade to 2.x: AgentSession is renamed there) |
| livekit-plugins-sarvam | ==1.9.5 |
| python-dotenv | ==1.2.4 |
| pytest | ==9.2.0 |
| Speech to text | `sarvam.STTRealtime(language="auto", model="saaras:v4", sample_rate=8000)` |
| Text to speech | `sarvam.TTS(target_language_code="hi-IN", model="bulbul:v3", speaker="simran")` |
| LLM | `sarvam.LLM(model="sarvam-105b-conversations")`, used ONLY for extracting data (see rules) |
| Turn detection | `TurnHandlingOptions(turn_detection="stt", interruption={"resume_false_interruption": True, "false_interruption_timeout": 2.0})` |
| Hosting | LiveKit Cloud, agent region `ap-south` (Mumbai) |

8 kHz speech recognition is on purpose: phone lines are 8 kHz, so browser tests behave like real calls.

**Before using any LiveKit or Sarvam function, check its real name and arguments in the installed package in `.venv`. Never guess API names from memory.**

### Secrets
`.env` holds LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, SARVAM_API_KEY.
Never print, log, commit or ask for these values. `.env` must be in `.gitignore`.

---

## 3. Architecture (keep these layers separate)

```
Browser (tester) ──► LiveKit Cloud ──► Agent worker (agent.py, LiveKit wiring only)
                                              │
                                   brain/  (our state machine: decides everything)
                       ┌──────────────┬───────┴──────┬──────────────┬─────────────┐
                  states + StateSpec  extractor     numbers.py     answers/      actions/
                  (call flow)         (LLM → JSON)  validators.py  (FAQ, status) (file claim, ticket)
                                                                        │
                                                               mock_backend/ (fake data)
```

### Folder layout (target)
```
agent.py                 # thin: LiveKit session, hooks, events. No insurance logic here.
brain/
  __init__.py
  spec.py                # StateSpec dataclass
  state.py               # CallState (current state, slots, attempts, language, identity_verified, call_id)
  machine.py             # ClaimsBrain: propose() [pure] and commit()
  states.py              # all state definitions and their StateSpecs
  extractor.py           # LLM → fixed JSON schema {intent, slots, confidence, language}
  numbers.py             # Indian number/amount parser
  validators.py          # policy number, dates, completeness checks
  prompts.py             # all scripted lines (Hindi + English), formatted by code
answers/
  faq.py                 # 5 scripted FAQ answers (Hindi + English)
  status.py              # claim status lookup → spoken template
actions/
  file_claim.py          # idempotent claim filing
  tickets.py             # callback tickets
data/
  customers.json         # PROVIDED: company, plan, customers, policies, claims, hospitals
  new_claims.json        # created at runtime by the agent (gitignored)
  README.md              # PROVIDED: test personas
docs/
  policy_wording.md      # PROVIDED: product rules (RAG source)
  faq.md                 # PROVIDED: 16 voice FAQ answers, EN + HI
mock_backend/
  backend.py             # reads data/customers.json
tools/
  summarize_logs.py
tests/
logs/                    # one JSON log per call (gitignored)
CLAUDE.md  PROGRESS.md  requirements.txt  .env.example  .gitignore
```

---

## 4. Hard rules (NEVER break these)

1. **The state machine decides.** The LLM only extracts structured data (intent, slot values, confidence, language) into a fixed JSON schema. The LLM never chooses the next state and never writes free replies in claim flows.
2. **Numbers come from code.** Amounts, dates, policy numbers, claim IDs, eligibility: parsed, checked and formatted by code. The LLM never says a number it invented.
3. **`llm_node` is pure.** It calls `brain.propose(state, transcript)` and returns the reply text. It must NOT change state, write files or call APIs. LiveKit may run it early (preemptive generation) and throw the result away.
4. **Commit after playback.** State changes are saved only after the reply has actually played, using the text the caller actually heard. An interrupted readback does NOT count as heard or confirmed.
5. **Readbacks and disclosures cannot be interrupted.** Speak them with `allow_interruptions=False`.
6. **Never file twice.** Filing needs a fully heard and confirmed readback, and always uses an idempotency key (call_id + policy number + claim type). Calling file twice must return the same claim ID.
7. **Never approve or promise.** The agent never says a claim is approved, certainly covered, or that money will be paid, in any language. Blocked words include: approved, sanctioned, guaranteed, you will get, मंज़ूर, स्वीकृत, ஒப்புதல். Questions about coverage get: "the final decision is made when the claim is assessed."
8. **No endless loops.** Every state has `max_attempts` and an escalation path. Last step is always a callback ticket.
9. **Fake data only.** No real names, policy numbers or customer data anywhere.
10. **Identity first for personal data.** Claim status and claim filing need verified identity. General FAQ does not.

---

## 4a. The data the LLM extracts (and nothing else)

Simple idea: the LLM is the "ears that understand". The state machine is the "boss".
- LLM job: turn the caller's words into the JSON below. Nothing more.
- Code job: check the values, decide the next state, and write every reply from templates in `brain/prompts.py`.

### Output schema (same for every turn)
```json
{
  "intent": "file_claim | claim_status | general_question | complaint | other | give_info | yes | no | repeat | correction | dont_know | goodbye",
  "slots": { "<slot_name>": "<raw text exactly as the caller said it>" },
  "faq_topic": "documents | cashless_vs_reimbursement | timeline | upload | network_hospitals | none",
  "correction_field": "policy_number | dob | incident | incident_date | hospital | bill_amount | none",
  "confidence": 0.0,
  "language": "hi | en | ta | mixed"
}
```
Rules for the extractor:
- Ask the LLM ONLY for the slots of the current state (plus intent). Never ask it what to say.
- Slot values are the caller's RAW words (e.g. "dedh lakh", "paanch march unnees sau pachasi").
  Code converts them (numbers.py, validators.py). The LLM never converts numbers.
- If the output is not valid JSON, or confidence < 0.6, treat it as "not understood" and reprompt.
- Use the LLM with temperature 0 and a short system prompt that contains the schema and 3-4 examples.

### Slots per state
| State | Slot(s) | Converted and checked by code |
|---|---|---|
| CALL_REASON | intent only | must be one of the 5 reasons |
| IDENTITY_POLICY_NUMBER | policy_number | format `HP-` + 8 digits; spoken digits/words to digits; must exist in mock backend |
| IDENTITY_DOB | dob | to a date; must match the policy holder |
| INCIDENT | incident_description, incident_date | date not in the future and within policy dates |
| HOSPITAL | hospital_name, hospital_city | non-empty; (later: match network list) |
| BILL_AMOUNT | bill_amount | numbers.py → integer rupees; between 100 and the sum insured, otherwise confirm again |
| READBACK / CONFIRM | intent yes / no / correction + correction_field | yes → FILE; correction → go back to that one field |
| GENERAL_QUESTION | faq_topic | none → "I can't answer that, shall I arrange a callback?" |
| ANYTHING_ELSE | intent | new reason or goodbye |

### Example
Caller: "Mera bill dedh lakh ka tha, Apollo Hyderabad mein"
LLM returns: `{"intent":"give_info","slots":{"bill_amount":"dedh lakh","hospital_name":"Apollo","hospital_city":"Hyderabad"},"faq_topic":"none","correction_field":"none","confidence":0.9,"language":"hi"}`
Code: numbers.py → 150000; both slots filled → state READBACK;
reply from template: "Aapka bill ₹1,50,000 ka hai, Apollo Hyderabad. Kya yeh sahi hai?"

---

## 4b. Demo company and data (already provided: use these files, do not invent data)

The prototype represents a fictional insurer: **XYZ Health Insurance (Demo)**, product **XYZ Suraksha Health Plan** (plan code XYZ-SHP-DEMO).
The greeting and the website must say it is a demo company.

| File | What it holds | Used by |
|---|---|---|
| `data/customers.json` | company, plan limits, 6 customers, 6 policies with members, 4 claims, 10 hospitals | identity check, policy facts, claim status, network-hospital check, new claims (mock backend) |
| `docs/policy_wording.md` | full product rules: coverage, limits, waiting periods, exclusions, how to claim, documents, statuses, grievances | RAG answers to policy and process questions |
| `docs/faq.md` | 16 short voice answers (FAQ-01..FAQ-16), English + Hindi | first source for general questions, before RAG |
| `data/README.md` | test personas and identity rules | testing |

Rules:
- Company name comes only from `customers.json → company.display_name`. Never hard-code it.
- Identity = policy number (`HP-` + 8 digits) + policyholder's date of birth. For a family member, verify the holder first, then ask which member.
- Facts about a caller (status, dates, sum insured, members, claims, pending documents, query text, amounts) are read from `customers.json` by code and spoken through templates. Never by the LLM.
- Network hospital questions are answered by code from the `hospitals` list.
- Expired policy (status `expired`): do not file a claim; explain renewal briefly and offer a callback.
- New claims filed by the agent are appended to a separate writable file (`data/new_claims.json`), never to `customers.json`.
- Never state whether a new claim will be paid or how much. Policy answers end with: "the final decision is made when the claim is assessed."

---

## 5. StateSpec (every state has one)

```python
@dataclass
class StateSpec:
    name: str
    endpointing: dict          # {"min_delay": float, "max_delay": float}
    interruptible: bool        # False for readbacks/disclosures
    slot: str | None           # what this state collects
    max_attempts: int          # default 3
    escalation: list[str]      # e.g. ["reprompt", "example", "digit_by_digit", "callback_ticket"]
    requires_identity: bool
```

Defaults:
- yes/no and short answers: min_delay 0.5, max_delay 2.5
- policy number, date of birth, amounts: min_delay 1.5, max_delay 4.0 (callers pause while reading numbers)
- free description (incident): min_delay 0.8, max_delay 3.0

When the call enters a state, apply its endpointing to the session (check the exact `session.update_options` argument names in the installed package).

---

## 6. Call flow

```
GREETING (language + recording notice)
   └► CALL_REASON ─┬─ GENERAL_QUESTION ─► FAQ answer ─────────────────────┐
                   ├─ CLAIM_STATUS ─► IDENTITY ─► status from mock ───────┤
                   ├─ COMPLAINT ─► IDENTITY ─► callback ticket ───────────┤
                   ├─ OTHER ─► callback ticket ───────────────────────────┤
                   └─ FILE_CLAIM ─► IDENTITY ─► INCIDENT ─► HOSPITAL      │
                         ─► BILL_AMOUNT ─► READBACK (not interruptible)   │
                         ─► CONFIRM ─► FILE ─► CLAIM_ID ──────────────────┤
                                                                          ▼
                                                   ANYTHING_ELSE ─► loop or GOODBYE
IDENTITY = IDENTITY_POLICY_NUMBER ─► IDENTITY_DOB (max 3 tries each, then callback ticket)
```

- If the caller rejects the readback: ask which field is wrong and fix ONLY that field, then read back again.
- Greeting includes: "This is a test assistant. Conversations are recorded to improve it."

---

## 7. How we work together (follow this routine for EVERY phase)

1. **PLAN**: Say which phase. List files to create/change, tests to write, LiveKit APIs to use (checked in `.venv`). Then STOP and wait for "approved".
2. **BUILD**: Implement only that phase. Small, clean code. Business logic in `brain/`, not in `agent.py`.
3. **TEST**: Run `pytest` and fix failures. Run `python -c "import agent"` to check startup.
4. **REPORT** in this exact format:
   ```
   Phase N: done / not done
   Files changed: ...
   Tests: X passed, Y failed
   Rules checked: (one line per relevant hard rule)
   Known limits: ...
   VOICE TEST (run: python agent.py console, wear earphones):
     1. Say "..."  → agent should ...
     2. Say "..."  → agent should ...
   ```
5. **WAIT** for the user's reply:
   - "pass" → update PROGRESS.md, suggest a git commit message, run the commit after the user agrees (check `.env` is NOT staged), then wait for "next".
   - a problem description → find the cause (read the latest file in `logs/` if it exists), fix it with a test, go back to step 3.

Never start the next phase without "next".
If the user's message is unclear, ask ONE short question.
If something in this file seems wrong or impossible, say so before building.

---

## 8. Roadmap

### Phase 0: Setup and bare agent
**Goal:** a bare agent talks in Hindi and English in console mode.
Tasks (guide the user step by step, run commands with them):
1. Check Python 3.12 (`py --list`). If missing: user installs Python 3.12.x 64-bit from python.org with "Add python.exe to PATH".
2. `py -3.12 -m venv .venv`, then `.venv\Scripts\activate`. If scripts are blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
3. Create `requirements.txt` with the exact versions in section 2. Create `.gitignore` (`.env`, `.venv/`, `__pycache__/`, `logs/`, `data/new_claims.json`) and `.env.example` (4 names, empty values). `git init` if git exists.
4. `python -m pip install --upgrade pip` then `pip install -r requirements.txt`. Confirm livekit-agents and livekit-plugins-sarvam are 1.9.5.
5. Write `agent.py` using the settings in section 2: a `ClaimAgent(Agent)` with short safe instructions, a Hindi greeting in `on_enter`, `AgentServer` + `@server.rtc_session()` (no agent_name yet), metrics logged on `metrics_collected`, `cli.run_app(server)`.
6. User runs `python agent.py console` with earphones (Windows mic permission: Settings > Privacy & security > Microphone > allow desktop apps).

**Done when:** user hears the greeting, gets answers in Hindi and English, can interrupt, and sees metrics lines.

### Phase 1: Brain skeleton + LiveKit wiring
**Goal:** our state machine controls the conversation instead of the LLM.
Tasks:
- `brain/spec.py`, `brain/state.py`, `brain/machine.py`, `brain/states.py`, `brain/prompts.py`.
- `ClaimsBrain.propose(state, transcript) -> Proposal(reply_text, next_state, slot_updates, actions)`: pure.
- `ClaimsBrain.commit(state, proposal, heard_text) -> CallState`.
- States: GREETING, CALL_REASON (just detects the reason for now and says which flow it will start).
- `agent.py`: override `llm_node` to call `propose()` and return the text; commit after the reply has played (find the right session event in `.venv`); apply StateSpec on state change.
- Tests: propose() changes nothing; commit() moves state; repeated propose() gives same result.
**Done when:** pytest passes; in console the agent greets, asks the reason, and the state changes only after it speaks.

### Phase 2: Mock backend + identity
**Goal:** callers prove who they are with fake data.
Tasks:
- `mock_backend/backend.py`: load `data/customers.json` (already provided, see section 4b). Functions: find_policy, verify_identity, get_member, get_claims, is_network_hospital, add_claim (writes to `data/new_claims.json`).
- States IDENTITY_POLICY_NUMBER, IDENTITY_DOB with validators (policy number format; dates spoken in Hindi/English like "5 March 1985", "paanch march unnees sau pachasi").
- Long endpointing in both. Max 3 attempts each, then callback ticket.
- Read policy number back digit by digit before checking.
**Done when:** identity works by voice with a fake policy; wrong input is retried at most 3 times; tests pass.

### Phase 3: Claim filing flow
**Goal:** a full claim can be filed by voice.
Tasks:
- States INCIDENT (what happened + date), HOSPITAL (name + city), BILL_AMOUNT, READBACK, CONFIRM, FILE, CLAIM_ID, ANYTHING_ELSE, GOODBYE.
- `brain/extractor.py`: LLM returns only JSON for the current slot; invalid JSON → treat as not understood.
- `brain/numbers.py`: parse Indian amounts: digits ("45000", "45,000", "1,25,000"), lakh/crore ("1.5 lakh", "dedh lakh", "dhai lakh", "sava lakh"), Hindi words ("pachaas hazaar", "ek lakh bees hazaar"), English words ("forty five thousand"), mixed ("twelve thousand paanch sau"). At least 30 tests.
- READBACK spoken with `allow_interruptions=False`; amounts and dates formatted by code.
- Rejected readback → ask which field → fix only that field → read back again.
- FILE → `actions/file_claim.py` with idempotency key; second call returns the same claim ID.
- CLAIM_ID spoken digit by digit.
- Every state: max_attempts + escalation ending in callback ticket.
**Done when:** full claim filed in Hindi and English; duplicate filing impossible; the bill step stops after its limit.

### Phase 4: Call reasons, claim status, FAQ
**Goal:** the agent handles questions, not only claims.
Tasks:
- CALL_REASON routes to FILE_CLAIM, CLAIM_STATUS, GENERAL_QUESTION, COMPLAINT, OTHER.
- CLAIM_STATUS: identity → status from mock backend → spoken template.
- GENERAL_QUESTION: answers from `docs/faq.md` (FAQ-01..FAQ-16, English + Hindi), loaded by `answers/faq.py`. LLM only picks which FAQ id matches (or "none"). FAQ-06 (network hospital) is answered by code from the hospital list.
- Not covered → say so politely → offer callback ticket. Never let the LLM invent policy answers.
- After any answer: "Anything else?"
**Done when:** each call reason works by voice; an unknown question gets a callback offer, not a guess.

### Phase 5: Metrics and logs
**Goal:** we can measure the agent.
Tasks:
- Log every turn's metrics (end-of-turn delay, LLM time to first token, TTS time to first byte) tagged with the state name.
- One JSON file per call in `logs/`: call_id, transcript, states visited, attempts per state, metrics, outcome (claim filed / status given / ticket / dropped).
- `tools/summarize_logs.py`: p50/p95 latency per state, turns per state, outcomes count.
**Done when:** after 3 test calls the summary prints a table per state.

### Phase 6: Deploy and share
**Goal:** testers use it from a link on their phone, laptop off.
Tasks:
- Add `agent_name="claims-agent"` to `@server.rtc_session(...)` (check the argument name in `.venv`).
- Give the user the exact commands to run themselves: install the LiveKit CLI on Windows, `lk cloud auth`, `lk agent create --region ap-south` (region cannot be changed later), `lk agent deploy`, and how to add secrets.
- Help set up a web front end for testers (LiveKit sandbox or LiveKit's agent starter web app) with an HTTPS link, dispatching `claims-agent`.
**Done when:** the user talks to the deployed agent from a phone browser via the link.

### Phase 7: Test, fix, freeze
**Goal:** a stable prototype ready for testers.
Tasks:
- Give the user a test checklist of 20 sessions: Hindi, English, Hinglish, Tamil greeting, interruptions, silence, wrong policy number, unclear amount, rejected readback, unknown question.
- Fix bugs from logs, each with a test.
- Run `tools/summarize_logs.py` for the baseline.
- Write `TESTER_GUIDE.md` (fake policy to use, what to try, wear earphones, link) and `KNOWN_ISSUES.md`.
- Final commit and git tag `prototype-v1`.
**Done when:** 20 sessions done, no crash, no duplicate claim, no "approved" wording, baseline numbers saved.

---

## 9. After the prototype (do not build now)
Per-state tuning, cached audio for scripted prompts, barge-in tuning, keyterms for hospital names,
LLM first-chunk deadline + fallback provider, policy-document answers (RAG with checks),
questions in the middle of a claim (side trips), live language switching, Indian phone number (SIP + KYC + region pinning).

---

## 10. Common Windows problems
| Problem | Fix |
|---|---|
| `python` not found | Install Python 3.12 with "Add to PATH"; use `py -3.12` |
| Scripts disabled when activating venv | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `No module named livekit` | venv not active: `.venv\Scripts\activate` |
| No mic in console | Windows mic privacy setting; correct input device; earphones |
| Agent interrupts itself | Echo: use earphones |
| Sarvam key error | `.env` missing, wrong folder, or saved as `.env.txt` |
