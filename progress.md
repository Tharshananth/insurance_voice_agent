# PROGRESS.md

The coding agent updates this file after every phase the user marks "pass".
At the start of every new conversation, read CLAUDE.md (v2), then this file.

## Current phase
Phases 2-5 BUILT in one go (user asked to complete up to Phase 5). Waiting for the user's voice tests and "pass" per phase. Phase 6 (deploy) not started.

## Phase status (v2 roadmap)
| Phase | Status | Date | Commit | Notes |
|---|---|---|---|---|
| 0. Setup and bare agent | built, never formally passed | | | conda env `voice_agent` used instead of `.venv`; console run works |
| 1. Conversation core (refactor) | PASSED | 2026-12-21 | see git log | tasks-free core: persona, scripted lines, per-turn language, guardrails (phrases, numbers, false action claims), call log. 139 tests. Old template design tagged `v1-template` |
| 2. Identity | built, awaiting voice test | | | VerifyIdentityTask (policy number, DOB, member), 3 tries then callback offer, expired policy flagged |
| 3. Claim filing | built, awaiting voice test | | | ClaimDetailsTask (one tool, any fields), scripted readback (not interruptible), ConfirmTask, idempotent filing, scripted claim ID |
| 4. Status, questions, complaints, human | built, awaiting voice test | | | check_claim_status, lookup_faq, check_network_hospital, register_complaint, request_human with code-checked consent (status/FAQ are main-agent tools, not sub-tasks: saves an LLM round) |
| 5. Latency pass + metrics | built, targets NOT yet met | | | per-task log tags, tool time, summarize_logs p50/p95 + targets, LLM compared, prewarm, per-task endpointing. Baseline p50 1.22 s / p95 2.48 s (v2 voice logs) |
| 6. Deploy and share | not started | | | user runs LiveKit CLI commands |
| 7. Test, polish, freeze | not started | | | |

Git: `v1-template` tag = old design. Phase 1 committed on master. 139 tests pass.

## What is reusable from the old build
- `brain/numbers.py` + `tests/test_numbers.py` (amounts, spoken digits), `brain/validators.py` (policy number, dates incl. spoken ordinals and digit years, yes/no, documents, members)
- `mock_backend/backend.py` (policy lookup, idempotent claim filing, tickets, mock SMS), `actions/` (file_claim, tickets)
- `answers/faq.py` (FAQ-01..16), `brain/safety.py` (blocked words), `brain/call_log.py`, `tools/summarize_logs.py`
- `brain/languages.py` (only hi, en, ta stay in scope)
## What is replaced
- `brain/machine.py` / `states.py` / `prompts.py` (state machine writing every reply from templates) become tasks + tools + persona + scripted lines
- `brain/extractor.py` (LLM JSON extraction) is replaced by tool calls with raw words
- `answers/rag.py`: kept on disk, out of scope until after the prototype

## Decisions made
- Policy number format: HP- + 8 digits; identity = policy number + policyholder DOB
- Languages in scope: English, Hindi, Tamil (v2); the other 7 are dropped for now
- v2 design: LLM speaks naturally in small tasks; code owns flow, facts, checks, actions; guardrails per sentence in `tts_node`
- Human in the loop: confirmed claims are filed by code; "request_human" makes a callback ticket (mock)

## Open problems
- Old design sounded robotic and repeated questions (seen in call logs): the reason for v2
- Interruption mode was set to `vad` (env `INTERRUPTION_MODE`) to avoid the LiveKit adaptive-interruption 45/min limit; v2 spec keeps the adaptive default: decide
- Tamil and Hindi wording never reviewed by a native speaker

## Baseline numbers
(fill in after Phase 5 and Phase 7: p50/p95 latency per task, outcomes)

## Phase 1 notes (for Phase 5 and later)
- Voice tests: language follows the caller (Tamil script works); emergency gives the scripted 112 line; human request creates a ticket. Latency e2e about 0.9-1.4 s on normal turns.
- ASR weak spots: "claim" heard as "client"/"incline"; Roman-letter Tamil tagged en-IN. Phase 5 experiment (needs approval to change claude.md section 2): stream_type="fast", sample_rate=16000, mode="codemix", ~10 keyterms, vad_min_silence_ms 400-500, min_delay ~0.25. `prompt` has no effect on saaras:v4.
- VAD kept as is: Sarvam server VAD (defaults) plus LiveKit's implicit Silero (no `vad=` passed). Sarvam recommends vad=None with interruption mode="vad", min_words=1.
- Known: LLM may offer a callback unprompted (tighten in Phase 4). Persona is about 190 words (target 150).

## Phases 2-5 notes (built 2026-12-21, tested with 201 unit tests + real-LLM text runs, NOT yet by voice)
- New: assistant/base.py (shared language hook, guardrails, always-on tools), assistant/tasks/{identity,claim_details,confirm}.py, assistant/claim_fields.py, assistant/callbacks.py, assistant/llm.py, readback and claim-ID lines in scripted.py (EN/HI/TA).
- Bug found and fixed: a tool that returns nothing leaves an EMPTY tool result and Sarvam answers 400 on the next turn. `SafeSarvamLLM` replaces empty results with "done". This also affected report_emergency and end_call from Phase 1.
- Parser bugs fixed: "twenty two July" was read as day 2; Tamil zero spelling பூஜ்யம் missing.
- Callback is only created after the caller asks for it or says a short yes (code check, `caller_consented`). After 3 failed tries a task gives up and the main agent OFFERS a callback.
- LLM benchmark (first token, 5 runs, persona + tools): sarvam-105b-conversations 0.26 s, sarvam-105b 0.22 s (not worth the quality risk), gemma4 0.35 s, glm5.2 deprecated (404). Kept sarvam-105b-conversations.
- Latency baseline from the user's v2 voice logs (36 turns): e2e p50 1.22 s, p95 2.48 s. Main cost is end-of-turn delay (p50 0.51 s, p95 1.73 s) from Sarvam VAD defaults; user chose to keep the VAD as is. Options when approved: vad_min_silence_ms 400-500, endpointing min_delay ~0.25, stream_type="fast", sample_rate 16000, mode="codemix" (needs claude.md section 2 change for 8 kHz).
- Known limits: persona is 241 words (target 150), claim for a family member on a single-member policy is filed for the holder; Tamil long-form years ("ayirathu ...") are not parsed (STT normally writes digits); the Hindi FAQ text is in Roman letters.
