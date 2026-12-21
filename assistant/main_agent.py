"""ClaimsAssistant: the main agent. Persona + routing tools (stubs in Phase 1) + per-sentence guardrails in tts_node."""

import logging
import time

from livekit.agents import Agent, RunContext, function_tool, llm

from core.languages import LANGUAGES, classify_turn
from mock_backend import MockBackend

from . import scripted
from .calldata import CallData
from .guardrails import guard_stream
from .persona import PERSONA

logger = logging.getLogger("claims-agent")

REASONS = ("file_claim", "claim_status", "question", "complaint", "other")


class ClaimsAssistant(Agent):
    def __init__(self, backend: MockBackend | None = None) -> None:
        super().__init__(instructions=PERSONA)
        self.backend = backend or MockBackend()

    @property
    def company(self) -> str:
        return self.backend.company["display_name"]

    # ---- reply language: decided for every turn, in code ---------------------------------------

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        """The caller finished speaking, the LLM has not answered yet: fix the reply language for this turn."""
        data: CallData = self.session.userdata
        data.language = classify_turn(new_message.text_content or "", data.stt_tag, data.language)
        data.event("language", language=data.language, stt_tag=data.stt_tag)
        turn_ctx.add_message(role="system", content=scripted.REPLY_INSTRUCTION[data.language])  # this reply only
        self._set_voice(data)

    def _set_voice(self, data: CallData) -> None:
        """Point the TTS voice at the reply language (Hinglish uses the Hindi voice)."""
        voice = "hi" if data.language == "mixed" else data.language
        tts = self.session.tts
        if voice == data.voice_language or tts is None or voice not in LANGUAGES:
            return
        tts.update_options(target_language_code=LANGUAGES[voice].tts_code)
        logger.info("voice language %s -> %s", data.voice_language, voice)
        data.voice_language = voice

    # ---- guardrails: every sentence is checked before it is spoken ---------------------------

    async def tts_node(self, text, model_settings):
        data: CallData = self.session.userdata

        def log_replacement(original: str, spoken: str, reason: str) -> None:
            entry = {"t": round(time.time() - data.started, 2), "task": data.task, "reason": reason,
                     "original": original, "spoken": spoken}
            data.guardrail_log.append(entry)
            logger.warning("guardrail replaced a sentence (%s): %r", reason, original)

        guarded = guard_stream(text, lambda: data.allowed_numbers, lambda: data.language, lambda: data.actions_done,
                              log_replacement)
        async for frame in Agent.default.tts_node(self, guarded, model_settings):
            yield frame

    # ---- routing tools (Phase 1: routing is recorded, the flows come in Phases 2-4) -------------

    @function_tool()
    async def route_caller(self, context: RunContext[CallData], reason: str) -> str:
        """Call once you know why the caller is calling. reason is one of: file_claim, claim_status, question, complaint, other."""
        data = context.userdata
        reason = reason if reason in REASONS else "other"
        data.reason = reason
        data.actions_done.add("routed")
        data.event("route", reason=reason)
        return (
            f"Noted: {reason}. That service is not switched on yet in this demo. "
            "Say so kindly in one sentence and ask whether they would like a callback. Call request_human only after they agree."
        )

    @function_tool()
    async def request_human(self, context: RunContext[CallData], reason: str) -> str:
        """Call when the caller wants a human, is angry, or you cannot help. Creates a callback ticket."""
        data = context.userdata
        ticket = self.backend.create_ticket("callback", data.call_id, data.policy_number, (reason or "")[:200])
        data.tickets.append(ticket["ticket_id"])
        data.actions_done.update({"callback", "ticket"})
        data.event("ticket", ticket=ticket["ticket_id"])
        return "A callback was arranged: our team will contact them soon. Tell them so in one short sentence."

    @function_tool()
    async def report_emergency(self, context: RunContext[CallData]) -> None:
        """Call if the caller or the patient has a medical emergency right now."""
        data = context.userdata
        data.actions_done.add("emergency_line")
        data.event("emergency")
        context.session.say(scripted.line(scripted.EMERGENCY, data.language), allow_interruptions=False)
        return None  # None = no follow-up LLM reply; the scripted line is the whole answer

    @function_tool()
    async def end_call(self, context: RunContext[CallData], reason: str) -> None:
        """Call when the caller says goodbye or after repeated abuse. Speaks the goodbye and ends the call."""
        data = context.userdata
        data.actions_done.add("goodbye")
        data.event("end_call", reason=(reason or "")[:100])
        context.session.say(scripted.line(scripted.GOODBYE, data.language, company=self.company),
                            allow_interruptions=False)
        context.session.shutdown(drain=True)
        return None  # None = no follow-up LLM reply; the scripted goodbye is the whole answer
