# PROGRESS.md

The coding agent updates this file after every phase the user marks "pass".
At the start of every new conversation, read CLAUDE.md (v2), then this file.

## Current phase
Phase 1: Conversation core. PASSED (2026-12-21). Next: Phase 2 (Identity), waiting for "next".

## Phase status (v2 roadmap)
| Phase | Status | Date | Commit | Notes |
|---|---|---|---|---|
| 0. Setup and bare agent | built, never formally passed | | | conda env `voice_agent` used instead of `.venv`; console run works |
| 1. Conversation core (refactor) | PASSED | 2026-12-21 | see git log | tasks-free core: persona, scripted lines, per-turn language, guardrails (phrases, numbers, false action claims), call log. 139 tests. Old template design tagged `v1-template` |
| 2. Identity | old version built (template-based) | | | policy number and DOB parsing, 3-try limit: reuse validators + backend |
| 3. Claim filing | old version built (template-based) | | | numbers.py (65 tests), idempotent filing reusable; flow becomes ClaimDetailsTask |
| 4. Status, questions, complaints, human | old version built (template-based) | | | status text, FAQ, tickets reusable; policy RAG moves to after the prototype |
| 5. Latency pass + metrics | partly built | | | call log + `tools/summarize_logs.py` exist; need tool time, per-task tags, LLM comparison |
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
