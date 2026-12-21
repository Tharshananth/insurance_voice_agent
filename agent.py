"""LiveKit wiring only. Behaviour lives in assistant/, core/, actions/ and mock_backend/."""

import logging

from dotenv import load_dotenv

load_dotenv()

from livekit.agents import (
    AgentServer,
    AgentSession,
    ConversationItemAddedEvent,
    JobContext,
    MetricsCollectedEvent,
    TurnHandlingOptions,
    UserInputTranscribedEvent,
    cli,
    metrics,
)
from livekit.plugins import sarvam

from assistant import scripted
from assistant.calldata import CallData
from assistant.main_agent import ClaimsAssistant
from assistant.persona import OPENING
from core.call_log import CallLog
from core.languages import DEFAULT_LANGUAGE, LANGUAGES

logger = logging.getLogger("claims-agent")

# Phone lines are 8 kHz, so browser tests behave like real calls.
STT_SAMPLE_RATE = 8000


def numeric(report) -> dict:
    return {k: round(float(v), 3) for k, v in dict(report or {}).items() if isinstance(v, (int, float))}


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    assistant = ClaimsAssistant()
    data = CallData()
    log = CallLog(data.call_id)
    # The voice starts in English for the notice, then follows the caller's language.
    tts = sarvam.TTS(target_language_code=LANGUAGES[DEFAULT_LANGUAGE].tts_code, model="bulbul:v3", speaker="simran")

    session = AgentSession[CallData](
        userdata=data,
        stt=sarvam.STTRealtime(language="auto", model="saaras:v4", sample_rate=STT_SAMPLE_RATE),
        llm=sarvam.LLM(model="sarvam-105b-conversations", temperature=0.4, max_tokens=160),
        tts=tts,
        turn_handling=TurnHandlingOptions(
            turn_detection="stt",
            # No "mode": LiveKit picks adaptive when it can. If quota/errors appear, switch to mode="vad", min_words=1.
            interruption={"resume_false_interruption": True, "false_interruption_timeout": 2.0},
        ),
    )

    pending: dict = {"user": "", "metrics": {}, "tools": [], "log_from": 0, "ev_from": 0, "stt_tag": ""}

    @session.on("metrics_collected")
    def _on_metrics(ev: MetricsCollectedEvent) -> None:
        metrics.log_metrics(ev.metrics)
        m = ev.metrics
        kind = type(m).__name__
        if kind == "EOUMetrics":
            pending["metrics"]["end_of_turn_delay"] = round(m.end_of_utterance_delay, 3)
            pending["metrics"]["transcription_delay"] = round(m.transcription_delay, 3)
        elif kind == "LLMMetrics":
            pending["metrics"]["llm_node_ttft"] = round(m.ttft, 3)
        elif kind == "TTSMetrics":
            pending["metrics"]["tts_node_ttfb"] = round(m.ttfb, 3)

    @session.on("user_input_transcribed")
    def _on_user_words(ev: UserInputTranscribedEvent) -> None:
        # Only remember the STT language tag; the reply language is decided in on_user_turn_completed.
        if ev.is_final:
            data.stt_tag = str(ev.language) if ev.language else ""
            pending["stt_tag"] = data.stt_tag

    @session.on("conversation_item_added")
    def _on_item(ev: ConversationItemAddedEvent) -> None:
        item = ev.item
        kind = getattr(item, "type", None)
        if kind == "function_call":
            pending["tools"].append({"name": item.name, "args": (item.arguments or "")[:200]})
            return
        if kind != "message":
            return
        if item.role == "user":
            pending["user"] = item.text_content or ""
            return
        if item.role != "assistant":
            return
        # Tool calls are also read from the events the tools write, because the function_call items
        # did not reach this handler in the voice test.
        for e in data.events[pending["ev_from"]:]:
            if e.get("kind") not in ("language",):
                pending["tools"].append({"name": e.get("kind"), "args": str({k: v for k, v in e.items() if k not in ("t", "kind", "task")})[:200]})
        pending["ev_from"] = len(data.events)
        replaced = data.guardrail_log[pending["log_from"]:]
        pending["log_from"] = len(data.guardrail_log)
        log.turn(
            data.task, pending["user"], item.text_content or "", data.task,
            {**pending["metrics"], **numeric(getattr(item, "metrics", None))},
            detected={"stt_tag": pending["stt_tag"], "language": data.language, "voice": data.voice_language},
            tools=pending["tools"], guardrail=replaced, interrupted=bool(item.interrupted),
        )
        pending.update(user="", metrics={}, tools=[], stt_tag="")
        log.update(language=data.language, identity_verified=data.verified, reason=data.reason,
                   claim_id=data.claim_id, ticket_id=data.tickets[-1] if data.tickets else "")
        log.events = data.events
        log.save()

    await session.start(agent=assistant, room=ctx.room)
    # Scripted notice first (cannot be interrupted), then the LLM greets and asks how it can help.
    session.say(scripted.greeting(assistant.company), allow_interruptions=False)
    session.generate_reply(instructions=OPENING)


if __name__ == "__main__":
    cli.run_app(server)
