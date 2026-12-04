"""Stream one text reply from Moonshot's Kimi API."""

import argparse
import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import aclosing

from openai import APIConnectionError, APIStatusError, AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

DEFAULT_MODEL = "kimi-k3.1-pro"

def create_client() -> AsyncOpenAI:
    key = os.getenv("MOONSHOT_API_KEY", "").strip()
    if not key:
        raise ValueError("No API found.")
    return AsyncOpenAI(
        api_key=key, base_url="https://api.moonshot.ai/v1", timeout=60, max_retries=0
    )


async def stream_reply(
    client: AsyncOpenAI, messages: list[ChatCompletionMessageParam], *, model: str
) -> AsyncIterator[str]:
    """Yield visible reply text in order. Raise if the reply ends prematurely."""
    stream = await client.chat.completions.create(model=model, messages=messages, stream=True)
    async with stream:
        async for chunk in stream:
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            if choice.delta.content:
                yield choice.delta.content
            if choice.finish_reason == "stop":
                return
            if choice.finish_reason:
                raise RuntimeError(f"Reply stopped early ({choice.finish_reason}).")
    raise RuntimeError("The stream ended before Kimi marked the reply complete.")


async def demo(prompt: str) -> None:
    model = os.getenv("CHATBOT_MODEL_NAME", DEFAULT_MODEL)
    async with create_client() as client:
        reply = stream_reply(client, [{"role": "user", "content": prompt}], model=model)
        async with aclosing(reply):
            async for piece in reply:
                print(piece, end="", flush=True)
    print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="A message to send to Kimi")
    try:
        asyncio.run(demo(parser.parse_args().prompt))
    except APIStatusError as error:
        parser.exit(1, f"\nKimi returned HTTP {error.status_code}.\n")
    except APIConnectionError:
        parser.exit(1, "\nCould not reach Kimi. Check the connection and try again.\n")
    except (ValueError, RuntimeError) as error:
        parser.exit(1, f"\n{error}\n")
