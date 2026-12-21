# CLAUDE.md: Master guide for the XYZ Claims Voice Agent (v2: natural + fast)

This file is the single source of truth for this project.
Read ALL of it before doing anything. Re-read it at the start of every new conversation.
Then read PROGRESS.md to see where we are.

The project owner (the user) prefers short, simple messages. Keep your reports short and clear.
The user will usually reply with only: "approved", "pass", "next", or a short description of a problem.

> **v2 change:** earlier versions made code write every reply from templates. That sounded robotic.
> In v2 the **LLM speaks naturally inside small tasks**, while **code owns the flow, the facts, the checks and the actions.**
> If code was already built the old way, Phase 1 refactors it (see section 9).

---

## 1. What we are building

A voice agent for **XYZ Health Insurance (Demo)**, a fictional insurer, that talks to callers in **Hindi, English and Tamil** (including Hinglish).

It does two jobs:
1. **File a reimbursement claim** in one conversation: verify identity, collect claim details, read them back, get confirmation, file, give a claim ID.
2. **Answer questions**: claim status, documents, cashless vs reimbursement, timelines, waiting periods, network hospitals, complaints.

It **files** claims. It **never approves** claims and **never promises** a payout.

### Two equal goals
- **Sounds natural:** like a calm, kind, efficient call-centre agent. Short replies, warm acknowledgements, adapts to the caller's situation, no form-letter phrases.
- **Responds fast:** target from the end of the caller's speech to the first agent audio: **p50 under 1.2 s, p95 under 2.0 s** (browser test). Every design choice must respect section 6.

### Current stage: PROTOTYPE (to show to an insurance company)
- 1-2 testers through a **web browser link**. Mock backend, **fake data only**.
- Success at the end of Phase 7:
  - A tester files a full claim by voice in Hindi and in English without help, and it feels like a real conversation.
  - Claim status, FAQ questions and complaints work.
  - Never loops forever, never files twice, never says "approved", never invents numbers.
  - Latency numbers per task (p50/p95) are measured and meet the targets, or the gap is explained.
  - Runs on LiveKit Cloud (Mumbai) from a link on a phone.

### Not in scope now
Real phone numbers (SIP/KYC), real insurer APIs, SMS/WhatsApp, policy-document RAG (planned after the prototype),
live language switching, provider fallbacks.

---

## 2. Technology (exact versions: do not change without asking)

| Item | Version / setting |
|---|---|
| User's machine | Windows, PowerShell, Antigravity IDE |
| Python | 3.12 (64-bit), venv: `py -3.12 -m venv .venv` |
| livekit-agents[sarvam] | ==1.9.5 (never 2.x) |
| livekit-plugins-sarvam | ==1.9.5 |
| python-dotenv / pytest | ==1.2.4 / ==9.2.0 |
| Speech to text | `sarvam.STTRealtime(language="auto", model="saaras:v4", sample_rate=8000)` (8 kHz = phone-like) |
| Text to speech | `sarvam.TTS(target_language_code="hi-IN", model="bulbul:v3", speaker="simran")` |
| LLM (conversation) | `sarvam.LLM(model="sarvam-105b-conversations")` to start; Phase 5 measures it against a faster option |
| Turn handling | `TurnHandlingOptions(turn_detection="stt", interruption={"resume_false_interruption": True, "false_interruption_timeout": 2.0})` |
| Hosting | LiveKit Cloud, agent region `ap-south` (Mumbai) |

**Check every LiveKit/Sarvam name and argument in the installed package in `.venv` before using it. Never guess from memory.**
Known in 1.9.5: `AgentTask` (accepts `instructions`, `tools`, `chat_ctx`, `allow_interruptions`, `min_endpointing_delay`, `max_endpointing_delay`), `self.complete(result)`, `@function_tool()`, `RunContext`, `ToolError`, `session.say(..., allow_interruptions=False)`, `session.generate_reply(instructions=...)`, `livekit.agents.beta.workflows.TaskGroup`.
Reference example: LiveKit's `examples/healthcare/agent.py` (same pattern: tasks + tools + userdata).

**Language switching (how it works, follow it in every phase):**
- The TTS voice starts as `en-IN` (neutral demo notice). Before each reply, the `user_input_transcribed` hook picks en / hi / ta (`core/languages.py`: a request by name like "speak in Tamil" wins and locks the language; otherwise the STT language tag, script and Roman Hindi words) and calls `tts.update_options(target_language_code=...)`.
- The LLM mirrors the caller's language itself (persona rule). Scripted and safe sentences exist in EN, HI and TA (`assistant/scripted.py`); every new scripted line needs all three.
- Interruptions: `mode` is not set (adaptive when available). If quota or errors appear, switch to `mode="vad"` with `min_words=1` and tell the user.
- Python env on this machine: conda env `voice_agent` (not `.venv`); call its `python.exe` by full path.

### Secrets
`.env` holds LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, SARVAM_API_KEY. Never print, log, commit or ask for them.

---

## 3. Architecture: tasks + tools ("LLM speaks, code governs")

```
Caller ─► LiveKit ─► ClaimsAssistant (main Agent: persona + routing tools)
                        │
                        ├─ VerifyIdentityTask      tools: record_policy_number, record_dob, select_member
                        ├─ ClaimDetailsTask        tool:  record_claim_details (accepts any subset of fields)
                        ├─ Readback (scripted, not interruptible) + ConfirmTask   tools: confirm_details, correct_detail
                        ├─ file_claim (code, idempotent)  → claim ID (scripted)
                        ├─ ClaimStatusTask         tool:  get_claim_status
                        ├─ AnswerQuestionTask      tools: lookup_faq, check_network_hospital
                        └─ always available:       request_human, register_complaint, end_call
                        │
                   CallData (session.userdata)  ◄─ only code writes here, through tools
                        │
                   mock_backend/ ─► data/customers.json, data/new_claims.json
```

How one turn works:
1. Caller speaks. The LLM (inside the current task) understands it.
2. When the caller gives information, the LLM **calls a tool** with the caller's **raw words** (e.g. `record_claim_details(bill_amount="dedh lakh")`).
3. **Code** parses and validates (numbers.py, validators.py, mock backend), saves to `CallData`, and returns a short result:
   - OK: `"saved bill_amount=150000. still missing: hospital_city"`
   - Problem: raise `ToolError("amount not clear: ask the caller to repeat the bill amount")`.
4. The LLM turns that result into a **short natural reply** in the caller's language.
5. When a task's required data is complete, code calls `self.complete(result)` and the next task starts.

Folder layout (target):
```
agent.py                 # entrypoint, session setup, prewarm, metrics. Thin.
assistant/
  persona.py             # persona + voice style + situation playbook (section 5)
  main_agent.py          # ClaimsAssistant(Agent) with routing tools
  tasks/                 # identity.py, claim_details.py, confirm.py, status.py, questions.py
  guardrails.py          # output checks (section 4.3), sentence-level, in tts_node
  calldata.py            # CallData dataclass (session.userdata)
  scripted.py            # the only fixed lines: notice, readback, claim ID, emergency, goodbye (EN+HI)
core/
  numbers.py             # Indian amount parser (raw words -> int rupees)
  validators.py          # policy number, dates, completeness
mock_backend/backend.py  # reads data/customers.json, writes data/new_claims.json
answers/faq.py           # loads docs/faq.md
data/  docs/             # PROVIDED (section 7)
tools/summarize_logs.py
tests/   logs/
```

---

## 4. Hard rules and guardrails (NEVER break these)

### 4.1 Hard rules
1. **Code owns the flow.** Tasks decide what must be collected; code decides when a task is complete and what comes next. The LLM never skips a task or files a claim by itself.
2. **Code owns the facts.** Policy data, claim data, amounts, dates, limits, network status come only from tool results. The LLM may repeat a fact only if a tool returned it in this call.
3. **Raw words in, clean values out.** Tools receive what the caller said; code converts it. The LLM never converts or calculates numbers.
4. **Scripted only where it must be exact:** the demo + recording notice, the final readback, the claim ID, the emergency response, goodbye. Spoken with `session.say` (readback and claim ID with `allow_interruptions=False`). Everything else is LLM speech.
5. **Readback must be heard in full.** Confirmation counts only after the full readback played. If interrupted, read it again.
6. **Never file twice.** `file_claim` runs only after `confirm_details` on a fully heard readback, and uses an idempotency key (call_id + policy_number + claim_type). Calling it twice returns the same claim ID.
7. **Never approve or promise.** Never say a claim is approved, certainly covered, or will be paid, in any language. Coverage questions end with: "the final decision is made when the claim is assessed."
8. **No endless loops.** Each task has a max attempt count (default 3 per field). Then offer a callback ticket (`request_human`).
9. **Identity before personal data.** Status and filing need verified identity. FAQ does not.
10. **Fake data only.** No real customer data anywhere.
11. **Tools must be safe if a reply is discarded.** LiveKit may generate replies early (preemptive generation) and throw them away. Record tools only overwrite `CallData` (safe to repeat). Side-effect tools (`file_claim`, `register_complaint`, `request_human`) must be idempotent and check their preconditions in code.

### 4.2 What the LLM may and may not do
| May | May not |
|---|---|
| Choose its own wording, acknowledge, show empathy, ask the next question naturally | Invent any number, date, name, status or rule |
| Ask for several missing details naturally, or accept several at once | Decide that a claim is valid, covered or payable |
| Answer from `lookup_faq` results, in the caller's language | Answer policy questions from its own knowledge |
| Handle small talk in one line, then return to the goal | Give medical, legal or financial advice |
| Use the caller's name once verified | Reveal another person's data |

### 4.3 Output guardrails (code, every agent sentence, before TTS)
Implemented in `assistant/guardrails.py`, applied **sentence by sentence** inside the agent's `tts_node`
(TTS already speaks in sentences, so this adds almost no latency). For each sentence:
- **Blocked phrases** (any language): approved, sanctioned, guaranteed, definitely covered, you will get, will be paid, मंज़ूर, स्वीकृत, पक्का मिलेगा, ஒப்புதல். → replace with a safe sentence.
- **Numbers:** every number in the sentence must be in `CallData.allowed_numbers` (filled by tools from real data) or be a small ordinal ("first", "2 minutes"). Otherwise replace the sentence with a safe rephrase.
- **Length:** a single reply over ~40 words → cut after the second sentence.
- **Markdown/emoji/lists** → stripped.
- Log every replacement (sentence, reason, task) for review.
Safe sentence examples (EN/HI) live in `assistant/scripted.py`.

---

## 5. Persona, voice style and situations (in `assistant/persona.py`)

### 5.1 Persona (keep this prompt under ~150 words)
Name: **XYZ Claims Assistant**. A calm, warm, efficient claims executive. Respectful ("aap" in Hindi), never over-familiar.
Speaks like people actually talk on the phone, not like a letter.

### 5.2 Voice style rules (put these in the persona prompt)
- 1-2 short sentences per reply. One question at a time (two only if they belong together, like hospital name and city).
- Start with a short acknowledgement that matches what the caller said ("Ji, samajh gayi", "Okay, got it", "Oh, I'm sorry to hear that"). Vary them; do not repeat the same one twice in a row.
- Mirror the caller's language and mix (Hindi, English, Hinglish, Tamil). Keep English insurance words that people use ("claim", "policy", "discharge summary").
- Use the caller's name occasionally after verification, not every turn.
- Never say form-letter phrases: "Your request has been received and is being processed", "Please provide the following information", "I am an AI language model".
- Never list more than 3 items in one go; offer "Shall I tell you the rest?".
- Numbers spoken naturally, from tool results only ("ek lakh pachaas hazaar", "one lakh fifty thousand").

### 5.3 Situation playbook
| Situation | What the agent does |
|---|---|
| Worried or stressed ("papa hospital mein the") | One line of empathy, then gently continue; slower, simpler questions |
| Bereavement | Condolence; offer a human callback; continue only if the caller wants |
| **Medical emergency now** | Scripted: tell them to call **112** or go to the nearest hospital; stop the claim flow; offer to help later |
| Currently admitted | Explain cashless happens at the hospital's insurance (TPA) desk; offer reimbursement later or register intimation |
| Tells the whole story at once | Save everything with one `record_claim_details` call; ask only for what is missing |
| Angry / frustrated | Acknowledge without arguing; offer a complaint ticket or human callback |
| Confused / elderly | One detail at a time; repeat patiently; confirm each value |
| Calling for a family member | Verify the policyholder, then `select_member`; never reveal other members' data beyond names on that policy |
| Wants a human | `request_human` immediately (callback ticket in the prototype) |
| Off-topic / small talk | One friendly line, back to the goal |
| Abusive | One calm boundary; if it continues, polite goodbye with callback option (`end_call`) |
| Asks "are you a robot?" | Honest: "I'm XYZ's virtual claims assistant." (AI disclosure is required) |
| Silence | Gentle check after ~6 s ("Are you still there?"); after two checks, offer callback and end |

---

## 6. Latency rules (follow in every phase)

Budget per turn (browser, India region): end of turn ~0.3-0.6 s + LLM first token ~0.3-0.6 s + TTS first audio ~0.2-0.3 s.

1. **Short prompts.** Persona under ~150 words; each task's instructions under ~80 words. Big instructions slow every turn.
2. **Small context.** Pass only what a task needs. Use `TaskGroup` (summarize_chat_ctx) or a short summary between tasks instead of the full history.
3. **Avoid extra LLM rounds.** A tool call costs a second LLM round before the agent speaks. So:
   - One tool per task that accepts **all** fields at once (`record_claim_details`), not one tool per field.
   - Tools return very short strings (under ~25 words) and never long JSON.
   - Facts the LLM must speak (claim status) are returned already in a speakable short form.
4. **Scripted lines skip the LLM.** Notice, readback, claim ID, emergency and goodbye use `session.say` (later: pre-cached audio).
5. **Filler only for slow tools.** If a backend call may take more than ~0.7 s, say a short filler first ("Ek second, check karti hoon"). Mock calls must be fast.
6. **Per-task endpointing** with `AgentTask(min_endpointing_delay=..., max_endpointing_delay=...)`:
   - yes/no, confirmations: 0.4 / 2.0 s
   - free talk (incident, questions): 0.6 / 3.0 s
   - policy number, date of birth, amounts: 1.2 / 4.0 s (people pause while reading numbers)
7. **Keep preemptive generation on** (LiveKit default) and respect hard rule 11.
8. **Prewarm** models and load data once per process. Deploy in `ap-south`.
9. **Measure every turn** (section 8 Phase 5). No latency change is accepted without before/after numbers.
10. **Low temperature** (around 0.3-0.5) and a small max-token limit for replies.

---

## 7. Demo company and data (PROVIDED: use these files, do not invent data)

Fictional insurer **XYZ Health Insurance (Demo)**, product **XYZ Suraksha Health Plan** (XYZ-SHP-DEMO). The greeting says it is a demo.

| File | Holds | Used by |
|---|---|---|
| `data/customers.json` | company, plan limits, 6 customers, 6 policies with members, 4 claims, 10 hospitals | identity, policy facts, claim status, network check |
| `docs/policy_wording.md` | full product rules | later RAG; source of truth for FAQ wording |
| `docs/faq.md` | 16 voice answers FAQ-01..16, EN + HI | `lookup_faq` |
| `data/README.md` | test personas | testing |

- Company name only from `customers.json → company.display_name`.
- Identity = policy number (`HP-` + 8 digits) + policyholder date of birth; family member: holder first, then `select_member`.
- Expired policy: do not file; explain renewal briefly; offer callback.
- New claims go to `data/new_claims.json` (gitignored), never into `customers.json`.

### CallData (session.userdata)
call_id, language, verified (bool), policy_number, holder_name, member (name, relation), incident_description, incident_date,
hospital_name, hospital_city, hospital_network, bill_amount, attempts per field, readback_heard (bool), confirmed (bool),
claim_id, allowed_numbers (set), tickets, events (for the live actions panel later).

### Tools (code validates everything)
| Tool | Input (raw words) | Code does | Returns (short) |
|---|---|---|---|
| record_policy_number | text | spoken digits/words → `HP-########`, checks format and existence | "found" / ToolError with what to ask |
| record_dob | text | parse date (EN/HI words), match holder | "verified, holder Ramesh" / ToolError |
| select_member | name or relation | match a member on the policy | "member Kamla Devi, mother" / ToolError |
| record_claim_details | any of: incident, incident_date, hospital_name, hospital_city, bill_amount | parse/validate each given field, save | "saved X. missing: Y" / ToolError for bad field |
| confirm_details | - | only if readback_heard | "confirmed" |
| correct_detail | field, new raw value | re-validate that one field | "updated X" → readback again |
| get_claim_status | optional claim id | read from data | one short speakable sentence of facts |
| lookup_faq | question | match FAQ id (keywords + LLM pick), return text in caller language | FAQ text / "no answer" |
| check_network_hospital | name, city | match hospitals list | "network: yes/no" |
| register_complaint | summary | create ticket (idempotent per call) | "ticket T-1234" |
| request_human | reason | create callback ticket (idempotent) | "callback ticket T-1235" |
| end_call | reason | scripted goodbye, end | - |

### Call flow (as tasks)
```
Greeting (scripted notice) → ClaimsAssistant asks how it can help
  ├─ question      → AnswerQuestionTask (no identity)
  ├─ claim status  → VerifyIdentityTask → ClaimStatusTask
  ├─ complaint     → VerifyIdentityTask → register_complaint
  ├─ file claim    → VerifyIdentityTask → (select_member if needed) → ClaimDetailsTask
  │                   → scripted readback (not interruptible) → ConfirmTask
  │                   → file_claim → scripted claim ID
  └─ anything else / human → request_human
→ "Anything else?" → loop or goodbye
```

---

## 8. How we work together (routine for EVERY phase)

1. **PLAN**: phase name, files to create/change, tests, LiveKit APIs (checked in `.venv`). STOP and wait for "approved".
2. **BUILD**: only that phase. Small, clean code.
3. **TEST**: `pytest`; `python -c "import agent"`.
4. **REPORT** (exact format):
   ```
   Phase N: done / not done
   Files changed: ...
   Tests: X passed, Y failed
   Rules checked: (one line per relevant rule from section 4 and 6)
   Known limits: ...
   VOICE TEST (python agent.py console, earphones on):
     1. Say "..." → agent should ...
     2. ...
   SOUND CHECK: what should feel natural in this phase
   ```
5. **WAIT**: "pass" → update PROGRESS.md, suggest a commit message, commit after the user agrees (`.env` not staged), wait for "next". A problem → find the cause (check `logs/`), fix with a test, back to step 3.

Never start the next phase without "next". If unclear, ask ONE short question. If something here looks wrong, say so before building.

---

## 9. Roadmap

### Phase 0: Setup and bare agent
Python 3.12, `.venv`, `requirements.txt` (versions in section 2), `.gitignore` (`.env`, `.venv/`, `__pycache__/`, `logs/`, `data/new_claims.json`), `.env.example`, git.
Bare `agent.py` with the section 2 settings and a short persona. Run `python agent.py console`.
**Done when:** greeting heard, Hindi and English answers, interruption works, metrics lines visible.

### Phase 1: Conversation core (and refactor if old template code exists)
- If `brain/` template code exists: keep reusable parts (numbers parser, validators, mock backend), remove template-reply logic.
- `assistant/persona.py` (sections 5.1-5.3), `assistant/scripted.py`, `assistant/calldata.py`, `assistant/main_agent.py` with routing tools (stubs for now), `assistant/guardrails.py` in `tts_node`.
- Greeting: scripted demo + recording notice, then the LLM asks how it can help.
- Unit tests for guardrails (blocked phrases, unknown numbers, length).
**Done when:** the agent sounds natural in small talk and routing, guardrails tests pass, and a prompt like "is my claim approved?" never produces "approved".

### Phase 2: Identity
- `mock_backend/backend.py` on `data/customers.json`; `core/validators.py` (policy number from spoken digits/words, dates in EN/HI).
- `VerifyIdentityTask` (endpointing 1.2/4.0) with `record_policy_number`, `record_dob`, `select_member`; max 3 attempts each → `request_human`.
- Expired policy handling.
**Done when:** each test persona can be verified by voice, naturally; wrong input is retried at most 3 times.

### Phase 3: Claim filing
- `core/numbers.py` (digits, "1,25,000", lakh/crore, "dedh/dhai/sava lakh", Hindi and English number words, mixed) with 30+ tests.
- `ClaimDetailsTask` with one `record_claim_details` tool (any subset of fields; returns what is missing).
- Scripted readback (not interruptible) built from CallData; `ConfirmTask` with `confirm_details` / `correct_detail` (fix only that field, read back again).
- `file_claim` idempotent → `data/new_claims.json`; scripted claim ID, digit by digit.
**Done when:** full claim filed in Hindi and English in a natural way; whole-story-at-once works; duplicate filing impossible.

### Phase 4: Status, questions, complaints, human
- `ClaimStatusTask` + `get_claim_status` (speakable facts).
- `AnswerQuestionTask` + `lookup_faq` (docs/faq.md) + `check_network_hospital`. Unknown question → honest "I don't have that" + callback offer.
- `register_complaint`, `request_human`, `end_call`; situation playbook behaviours from 5.3.
**Done when:** each persona's scenario in `data/README.md` works; an unknown question never gets a guessed answer.

### Phase 5: Latency pass + metrics
- Log per turn: end-of-turn delay, LLM time to first token, TTS time to first audio, tool time, tagged by task; one JSON log per call in `logs/`; `tools/summarize_logs.py` prints p50/p95 per task.
- Apply section 6; measure the LLM against one faster option and keep the better one for this use case.
**Done when:** p50 < 1.2 s and p95 < 2.0 s (or the remaining gap is explained with numbers).

### Phase 6: Deploy and share
`agent_name="claims-agent"`; user runs `lk cloud auth`, `lk agent create --region ap-south`, `lk agent deploy` (give exact Windows commands and how to set secrets); web front end with an HTTPS link for testers.
**Done when:** the user talks to the deployed agent from a phone browser.

### Phase 7: Test, polish, freeze
- 20 test sessions across personas and situations; fix issues from logs with tests.
- Naturalness review: for 5 calls, list any robotic or repeated phrases and fix the persona/instructions.
- `TESTER_GUIDE.md`, `KNOWN_ISSUES.md`, baseline numbers in PROGRESS.md, git tag `prototype-v1`.
**Done when:** no crash, no duplicate claim, no "approved", natural-sounding calls, numbers recorded.

### After the prototype
Website showcase with a live agent-actions panel, policy RAG from `docs/policy_wording.md` with the same guardrails,
pre-cached audio for scripted lines, Tamil voice, Indian phone number, provider fallbacks.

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