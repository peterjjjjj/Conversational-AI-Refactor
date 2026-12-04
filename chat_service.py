"""Coordinate a chat turn from a saved user message to a streamed, saved reply."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing

from openai import AsyncOpenAI

from context_builder import STYLE_PROMPT_V1, build_messages
from history import ChatHistory
from model_client import stream_reply


class ChatService:
    def __init__(self, history: ChatHistory, client: AsyncOpenAI, model: str):
        self.history = history
        self.client = client
        self.model = model
        self._active_chats: set[int] = set()

    def _prepare_turn(self, conversation_id, text):
        user_id = self.history.add_message(conversation_id, "user", text)
        history = self.history.messages(conversation_id)
        return user_id, build_messages(STYLE_PROMPT_V1, history)

    async def send(self, conversation_id: int, text: str) -> AsyncGenerator[str, None]:
        """Consume with aclosing() so stopping the caller finalizes the partial reply."""
        if conversation_id in self._active_chats:
            raise ValueError("A reply is already in progress for this conversation.")
        self._active_chats.add(conversation_id)
        try:
            # A SQLite write in a worker thread can finish after task cancellation.
            # Keep its result so the cancelled turn can still be recorded.
            prepare = asyncio.create_task(asyncio.to_thread(self._prepare_turn, conversation_id, text))
            pieces = []
            status = "failed"
            try:
                user_id, messages = await asyncio.shield(prepare)
                reply = stream_reply(self.client, messages, model=self.model)
                async with aclosing(reply):
                    async for piece in reply:
                        pieces.append(piece)
                        yield piece
                if not pieces:
                    raise RuntimeError("The model finished without returning visible text.")
                status = "completed"
            except (asyncio.CancelledError, GeneratorExit):
                status = "cancelled"
                raise
            finally:
                # Validation or DB errors in preparation create no generation.
                if not prepare.done() or prepare.exception() is None:
                    user_id, messages = await prepare
                    save = asyncio.create_task(asyncio.to_thread(
                        self.history.save_generation, user_id, self.model, messages, "".join(pieces), status
                    ))
                    try:
                        await asyncio.shield(save)
                    except asyncio.CancelledError:
                        await save
                        raise
        finally:
            self._active_chats.remove(conversation_id)
