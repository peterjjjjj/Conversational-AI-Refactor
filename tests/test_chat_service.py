import asyncio
from contextlib import aclosing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx2
from openai import AsyncOpenAI, RateLimitError
from sqlalchemy import select
from sqlalchemy.orm import Session

from chat_service import ChatService
from context_builder import STYLE_PROMPT_V1
from history import ChatHistory, Generation


def chunk(content, reason=None):
    choice = {"index": 0, "delta": {"content": content}, "finish_reason": reason}
    return "data: " + json.dumps({"choices": [choice]}) + "\n\n"


class ChatServiceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.history = ChatHistory(Path(directory.name) / "history.db")
        self.addCleanup(self.history.close)
        self.chat = self.history.create_conversation("Project")
        self.requests = []

    def service(self, *responses):
        responses = iter(responses)

        def respond(request):
            self.requests.append(json.loads(request.content)["messages"])
            status, body = next(responses)
            return httpx2.Response(status, text=body, headers={"Content-Type": "text/event-stream"})

        client = AsyncOpenAI(api_key="demo", max_retries=0,
                             http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)))
        self.addAsyncCleanup(client.close)
        return ChatService(self.history, client, "demo-model")

    def generations(self):
        with Session(self.history.engine) as session:
            return list(session.scalars(select(Generation).order_by(Generation.user_message_id)))

    async def test_two_turns_send_and_record_exact_context(self):
        service = self.service((200, chunk("Nice!", "stop")), (200, chunk("A chat") + chunk("bot.", "stop")))
        questions = ["I'm building a chatbot.", "What am I building?"]
        for question in questions:
            pieces = [piece async for piece in service.send(self.chat, question)]
        self.assertEqual(pieces, ["A chat", "bot."])
        expected = [
            {"role": "system", "content": STYLE_PROMPT_V1},
            {"role": "user", "content": questions[0]},
            {"role": "assistant", "content": "Nice!"},
            {"role": "user", "content": questions[1]},
        ]
        self.assertEqual(self.requests[1], expected)
        first, second = self.generations()
        self.assertEqual(second.request_messages, expected)
        self.assertEqual([first.status, second.status], ["completed", "completed"])
        self.assertEqual(second.reply_id, self.history.messages(self.chat)[-1].id)

    async def test_stop_keeps_partial_text_and_releases_chat(self):
        service = self.service((200, chunk("hey ") + chunk("there", "stop")), (200, chunk("ok", "stop")))
        async with aclosing(service.send(self.chat, "hi")) as reply:
            self.assertEqual(await anext(reply), "hey ")
            with self.assertRaisesRegex(ValueError, "already in progress"):
                await anext(service.send(self.chat, "overlap"))
        self.assertEqual(self.generations()[0].status, "cancelled")
        self.assertEqual(self.history.messages(self.chat)[-1].content, "hey ")
        self.assertEqual([p async for p in service.send(self.chat, "next")], ["ok"])

    async def test_failure_before_and_after_first_chunk(self):
        service = self.service((429, "rate limited"), (200, chunk("part")))
        with self.assertRaises(RateLimitError):
            await anext(service.send(self.chat, "hello"))
        with self.assertRaisesRegex(RuntimeError, "stream ended"):
            async for _ in service.send(self.chat, "try again"):
                pass
        first, second = self.generations()
        self.assertEqual([first.status, second.status], ["failed", "failed"])
        self.assertIsNone(first.reply_id)
        self.assertEqual(self.history.messages(self.chat)[-1].content, "part")

    async def test_task_cancelled_while_waiting_for_provider(self):
        waiting = asyncio.Event()

        async def slow_response(request):
            waiting.set()
            await asyncio.Future()

        client = AsyncOpenAI(api_key="demo", http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(slow_response)))
        self.addAsyncCleanup(client.close)
        service = ChatService(self.history, client, "demo-model")
        task = asyncio.create_task(anext(service.send(self.chat, "hi")))
        await asyncio.wait_for(waiting.wait(), timeout=3)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        generation, = self.generations()
        self.assertEqual(generation.status, "cancelled")
        self.assertIsNone(generation.reply_id)
