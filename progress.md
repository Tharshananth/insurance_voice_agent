# PROGRESS.md

The coding agent updates this file after every phase the user marks "pass".
At the start of every new conversation, read CLAUDE.md (v2), then this file.

## Current phase
Phase 1: Conversation core (refactor of the old template-reply code). PLAN written, waiting for "approved".

## Phase status (v2 roadmap)
| Phase | Status | Date | Commit | Notes |
|---|---|---|---|---|
| 0. Setup and bare agent | built, never formally passed | | | conda env `voice_agent` used instead of `.venv`; console run works |
| 1. Conversation core (refactor) | planned | | | old template code in `brain/` to be replaced by tasks + tools + guardrails |
| 2. Identity | old version built (template-based) | | | policy number and DOB parsing, 3-try limit: reuse validators + backend |
| 3. Claim filing | old version built (template-based) | | | numbers.py (65 tests), idempotent filing reusable; flow becomes ClaimDetailsTask |
| 4. Status, questions, complaints, human | old version built (template-based) | | | status text, FAQ, tickets reusable; policy RAG moves to after the prototype |
| 5. Latency pass + metrics | partly built | | | call log + `tools/summarize_logs.py` exist; need tool time, per-task tags, LLM comparison |
| 6. Deploy and share | not started | | | user runs LiveKit CLI commands |
| 7. Test, polish, freeze | not started | | | |

No git commits exist yet. 101 tests pass on the OLD design; many will be rewritten in Phase 1.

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
