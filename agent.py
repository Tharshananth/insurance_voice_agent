"""LiveKit wiring only. All insurance logic lives in brain/, answers/ and actions/."""

import logging
import os
import uuid

from dotenv import load_dotenv

load_dotenv()

from livekit.agents import (
    Agent,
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

from actions import run_actions
from answers.rag import answer_question
from brain import CallState, ClaimsBrain
from brain.call_log import CallLog
from brain.extractor import llm_extract
from brain.languages import DEFAULT_LANGUAGE, LANGUAGES
from brain.llm_client import make_llm_call
from brain.machine import Aux

logger = logging.getLogger("claims-agent")

# Phone lines are 8 kHz, so browser tests behave like real calls.
STT_SAMPLE_RATE = 8000
# "vad" avoids the LiveKit adaptive-interruption quota (45 requests/min) while testing on a laptop speaker.
INTERRUPTION_MODE = os.getenv("INTERRUPTION_MODE", "vad")


class CallHolder:
    """Holds the one CallState of this call. Only the commit hook may replace it."""

    def __init__(self) -> None:
        self.brain = ClaimsBrain()
        self.state = CallState(call_id=uuid.uuid4().hex[:8])
        self.log = CallLog(self.state.call_id)
        self.stt_language: str | None = None  # language tag of the latest final transcript
        self.tts = None  # set in entrypoint
        self.llm_call = None  # set in entrypoint
        self.voice_language = DEFAULT_LANGUAGE
        self.helper_cache: dict = {}  # (state, transcript, kind) -> Aux, so repeated propose() calls agree
        self.last_user_metrics: dict = {}

    def set_voice(self, language: str) -> None:
        """Point the TTS at the caller's language. Changes the voice only, never the call state."""
        if language == self.voice_language or self.tts is None or language not in LANGUAGES:
            return
        self.tts.update_options(target_language_code=LANGUAGES[language].tts_code)
        logger.info("voice language %s -> %s", self.voice_language, language)
        self.voice_language = language

    # ---- propose with help from the LLM (extraction / RAG), memoised ----------------------------

    def _key(self, transcript: str, kind: str) -> tuple:
        return (self.state.name, self.state.attempts, transcript, kind)

    def propose_cached(self, transcript: str):
        """Sync: propose using only help that was already fetched. Same answer as the one llm_node spoke."""
        first = self.brain.propose(self.state, transcript, self.stt_language)
        if first.needs:
            aux = self.helper_cache.get(self._key(transcript, first.needs))
            if aux is not None:
                return self.brain.propose(self.state, transcript, self.stt_language, aux)
        return first

    async def propose_full(self, transcript: str):
        first = self.brain.propose(self.state, transcript, self.stt_language)
        if not first.needs or self.llm_call is None:
            return first
        key = self._key(transcript, first.needs)
        aux = self.helper_cache.get(key)
        if aux is None:
            try:
                if first.needs == "extract":
                    aux = Aux(extraction=await llm_extract(self.llm_call, self.state.name, transcript))
                else:
                    language = self.brain.reply_language(self.state, transcript, self.stt_language)[0]
                    aux = Aux(answer=await answer_question(self.llm_call, transcript, language))
            except Exception:
                logger.exception("LLM helper failed")
                aux = Aux()
            self.helper_cache[key] = aux
        return self.brain.propose(self.state, transcript, self.stt_language, aux)


def last_user_text(items) -> str:
    """Words of the most recent user message in a list of chat items (empty if none)."""
    for item in reversed(list(items)):
        if getattr(item, "type", None) == "message" and item.role == "user":
            return item.text_content or ""
    return ""


def numeric(report) -> dict:
    return {k: round(float(v), 3) for k, v in dict(report or {}).items() if isinstance(v, (int, float))}


class ClaimAgent(Agent):
    def __init__(self, call: CallHolder) -> None:
        super().__init__(
            # Not used to write replies (llm_node below), kept as a safety brief.
            instructions=(
                "You are the voice assistant of a health insurance company. "
                "Never say a claim is approved or promise any payout."
            )
        )
        self.call = call

    async def on_enter(self) -> None:
        # The greeting comes from the brain. It holds the recording notice, so it cannot be interrupted.
        proposal = self.call.brain.propose(self.call.state, "")
        spec = self.call.brain.spec(self.call.state)
        self.session.say(proposal.reply_text, allow_interruptions=spec.interruptible)

    async def llm_node(self, chat_ctx, tools, model_settings):
        # PURE (hard rule 3): reads the state, may ask the LLM to EXTRACT or look up docs, returns text.
        # It changes no state, writes no file and calls no backend.
        proposal = await self.call.propose_full(last_user_text(chat_ctx.items))
        if proposal.interruptible is False:  # readbacks cannot be interrupted (hard rule 5)
            speech = self.session.current_speech
            if speech is not None:
                try:
                    speech.allow_interruptions = False
                except RuntimeError:
                    pass
        yield proposal.reply_text


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    call = CallHolder()
    # The voice starts in English for the neutral greeting, then follows the caller's language.
    call.tts = sarvam.TTS(
        target_language_code=LANGUAGES[DEFAULT_LANGUAGE].tts_code, model="bulbul:v3", speaker="simran"
    )
    # The same model, temperature 0, used ONLY to extract data and to phrase doc-based answers.
    call.llm_call = make_llm_call(sarvam.LLM(model="sarvam-105b-conversations", temperature=0))
    session = AgentSession(
        stt=sarvam.STTRealtime(language="auto", model="saaras:v4", sample_rate=STT_SAMPLE_RATE),
        llm=sarvam.LLM(model="sarvam-105b-conversations"),
        tts=call.tts,
        turn_handling=TurnHandlingOptions(
            turn_detection="stt",
            interruption={
                "mode": INTERRUPTION_MODE,
                "resume_false_interruption": True,
                "false_interruption_timeout": 2.0,
            },
        ),
    )

    @session.on("metrics_collected")
    def _on_metrics(ev: MetricsCollectedEvent) -> None:
        metrics.log_metrics(ev.metrics)

    @session.on("user_input_transcribed")
    def _on_user_words(ev: UserInputTranscribedEvent) -> None:
        # Runs BEFORE the reply is made: remember the STT language tag and speak back in that language.
        if not ev.is_final:
            return
        call.stt_language = str(ev.language) if ev.language else None
        call.set_voice(call.brain.voice_language(call.state, ev.transcript, call.stt_language))

    @session.on("conversation_item_added")
    def _on_item_added(ev: ConversationItemAddedEvent) -> None:
        item = ev.item
        if getattr(item, "type", None) != "message":
            return
        if item.role == "user":
            call.last_user_metrics = numeric(getattr(item, "metrics", None))
            return
        if item.role != "assistant":
            return
        # COMMIT AFTER PLAYBACK (hard rule 4): the reply is in the history and was not interrupted.
        if item.interrupted:
            logger.info("reply was interrupted: state not changed")
            return

        items = list(session.history.items)
        ids = [getattr(i, "id", None) for i in items]
        idx = ids.index(item.id) if item.id in ids else len(items)
        transcript = last_user_text(items[max(idx - 1, 0): idx]) if idx > 0 else ""

        brain, old = call.brain, call.state
        proposal = call.propose_cached(transcript)
        new = brain.commit(old, proposal, item.text_content or "")
        if new == old:
            return
        call.state = new
        logger.info("state %s -> %s | attempts=%s language=%s", old.name, new.name, new.attempts, new.language)

        if proposal.actions:  # AFTER the reply was heard; idempotent (hard rule 6)
            updates = run_actions(brain.backend, new.call_id, new.slots, proposal.actions)
            if updates:
                call.state = new = brain.apply_results(new, updates)

        call.log.turn(old.name, transcript, item.text_content or "", new.name,
                      {**call.last_user_metrics, **numeric(getattr(item, "metrics", None))},
                      new.attempts if proposal.failed else 0)
        call.log.update(new)
        call.log.save()
        call.last_user_metrics = {}

        if new.name != old.name:
            spec = brain.spec(new)
            session.update_options(
                min_endpointing_delay=spec.endpointing["min_delay"],
                max_endpointing_delay=spec.endpointing["max_delay"],
            )
            if spec.auto:  # a state the agent speaks by itself (e.g. FILE: read the claim ID)
                follow = brain.propose(new, "")
                session.say(follow.reply_text, allow_interruptions=spec.interruptible)

    await session.start(agent=ClaimAgent(call), room=ctx.room)


if __name__ == "__main__":
    cli.run_app(server)
