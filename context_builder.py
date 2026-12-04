"""Assemble the messages for one model request."""

from collections.abc import Iterable

from openai.types.chat import ChatCompletionMessageParam

from history import Message


STYLE_PROMPT_V1 = (
    "Use a casual, direct tone. Keep everyday replies short and give more detail "
    "when someone asks for an explanation. Use slang only when it feels natural."
)


def build_messages(style_prompt: str, history: Iterable[Message]) -> list[ChatCompletionMessageParam]:
    """Pass one chat's saved turns in order, including the newest user message."""
    if not style_prompt.strip():
        raise ValueError("Provide a style prompt.")

    messages: list[ChatCompletionMessageParam] = [{"role": "system", "content": style_prompt}]
    for turn in history:
        if turn.role == "user":
            messages.append({"role": "user", "content": turn.content})
        elif turn.role == "assistant":
            messages.append({"role": "assistant", "content": turn.content})
        else:
            raise ValueError(f"Unknown conversation role: {turn.role!r}")

    return messages
