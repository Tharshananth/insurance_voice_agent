"""Sarvam LLM with one fix: a tool that returns nothing leaves an EMPTY tool result in the chat history, and the
Sarvam API rejects that with a 400 on the next turn. We replace empty tool results with a short marker."""

from livekit.plugins import sarvam


class SafeSarvamLLM(sarvam.LLM):
    def chat(self, *, chat_ctx, **kwargs):
        fixed = chat_ctx.copy()  # items are shared with the original, so replace them, do not edit them
        fixed.items[:] = [
            i.model_copy(update={"output": "done"})
            if getattr(i, "type", "") == "function_call_output" and not (i.output or "").strip() else i
            for i in fixed.items
        ]
        return super().chat(chat_ctx=fixed, **kwargs)
