"""Behaviour shared by the main agent and every task: per-turn reply language, voice switching, output guardrails.

Used as a mixin: `class ClaimsAssistant(VoiceBehaviour, Agent)`, `class SomeTask(VoiceBehaviour, AgentTask[...])`.
"""

import functools
import logging
import time

from livekit.agents import AgentTask, RunContext, ToolError, function_tool, llm

from core.languages import LANGUAGES, classify_turn

from . import scripted
from .callbacks import caller_consented, make_callback
from .calldata import CallData
from .guardrails import guard_stream

logger = logging.getLogger("claims-agent")


def tracked(fn):
    """Time a tool call (latency rule 9). Put it UNDER @function_tool()."""
    @functools.wraps(fn)
    async def wrapper(self, context, *args, **kwargs):
        start = time.perf_counter()
        try:
            return await fn(self, context, *args, **kwargs)
        finally:
            data: CallData = context.userdata
            data.tool_log.append({"name": fn.__name__, "ms": round((time.perf_counter() - start) * 1000, 1),
                                  "task": data.task})
    return wrapper


class VoiceBehaviour:
    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        """The caller finished speaking, the LLM has not answered yet: fix the reply language for this turn."""
        data: CallData = self.session.userdata
        text = new_message.text_content or ""
        data.last_user_text = text
        data.language = classify_turn(text, data.stt_tag, data.language)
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

    async def tts_node(self, text, model_settings):
        """Every sentence is checked before it is spoken (CLAUDE.md 4.3)."""
        data: CallData = self.session.userdata

        def log_replacement(original: str, spoken: str, reason: str) -> None:
            entry = {"t": round(time.time() - data.started, 2), "task": data.task, "reason": reason,
                     "original": original, "spoken": spoken}
            data.guardrail_log.append(entry)
            logger.warning("guardrail replaced a sentence (%s): %r", reason, original)

        guarded = guard_stream(text, lambda: data.allowed_numbers, lambda: data.language, lambda: data.actions_done,
                              log_replacement)
        from livekit.agents import Agent
        async for frame in Agent.default.tts_node(self, guarded, model_settings):
            yield frame

    def reply_language_instruction(self) -> str:
        return scripted.REPLY_INSTRUCTION[self.session.userdata.language]

    # ---- tools available everywhere (main agent and every task): emergency, human, goodbye ----------

    @function_tool()
    @tracked
    async def request_human(self, context: RunContext[CallData], reason: str) -> str:
        """Call when the caller wants a human or a callback, or is angry. Only after they asked or said yes."""
        data = context.userdata
        if not caller_consented(data.last_user_text):
            raise ToolError("The caller has not asked for this or agreed yet. Ask: 'Would you like a callback from "
                            "our team?' and wait for a yes.")
        ticket = make_callback(data, self.backend, reason)
        return f"A callback ticket {ticket} was arranged. Tell them so in one short sentence."

    @function_tool()
    @tracked
    async def report_emergency(self, context: RunContext[CallData]) -> None:
        """Call ONLY if someone is having a medical emergency at this moment (chest pain now, not breathing). Never for a
        death, a past illness or a hospital stay that already happened: for those, give condolences or empathy instead."""
        data = context.userdata
        data.actions_done.add("emergency_line")
        data.event("emergency")
        context.session.say(scripted.line(scripted.EMERGENCY, data.language), allow_interruptions=False)
        if isinstance(self, AgentTask) and not self.done():
            self.complete(ToolError("emergency: the claim flow was stopped. Say nothing more."))
        return None  # None = no follow-up LLM reply; the scripted line is the whole answer

    @function_tool()
    @tracked
    async def end_call(self, context: RunContext[CallData], reason: str) -> None:
        """Call when the caller says goodbye or after repeated abuse. Speaks the goodbye and ends the call."""
        data = context.userdata
        data.actions_done.add("goodbye")
        data.event("end_call", reason=(reason or "")[:100])
        context.session.say(scripted.line(scripted.GOODBYE, data.language, company=self.backend.company["display_name"]),
                            allow_interruptions=False)
        context.session.shutdown(drain=True)
        return None  # None = no follow-up LLM reply; the scripted goodbye is the whole answer
