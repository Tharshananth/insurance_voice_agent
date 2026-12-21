"""Thin adapter: a livekit LLM object -> the plain async function the extractor and RAG use."""

import asyncio
from collections.abc import Awaitable, Callable

from livekit.agents import llm


LLMCall = Callable[[str, str], Awaitable[str]]


def make_llm_call(model: llm.LLM, timeout: float = 8.0):
    """Returns async fn(system_prompt, user_text) -> text. Temperature is set on the model itself."""

    async def call(system: str, user: str) -> str:
        ctx = llm.ChatContext.empty()
        ctx.add_message(role="system", content=system)
        ctx.add_message(role="user", content=user)

        async def run() -> str:
            parts: list[str] = []
            async with model.chat(chat_ctx=ctx) as stream:
                async for chunk in stream:
                    if chunk.delta and chunk.delta.content:
                        parts.append(chunk.delta.content)
            return "".join(parts)

        return await asyncio.wait_for(run(), timeout=timeout)

    return call
