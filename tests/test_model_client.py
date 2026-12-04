"""Exercise the SDK's real stream decoder using in-memory HTTP responses."""

import json
import unittest

import httpx2
from openai import AsyncOpenAI, RateLimitError

from model_client import stream_reply


def event(delta, finish_reason=None):
    choice = {"index": 0, "delta": delta, "finish_reason": finish_reason}
    return "data: " + json.dumps({"choices": [choice]}) + "\n\n"


class ModelClientTest(unittest.IsolatedAsyncioTestCase):
    messages = [{"role": "user", "content": "hey"}]

    def client(self, body, status=200):
        def respond(request):
            self.assertEqual(request.url.path, "/v1/chat/completions")
            self.assertEqual(json.loads(request.content), {
                "model": "test-model", "messages": self.messages, "stream": True,
            })
            return httpx2.Response(status, text=body, headers={"Content-Type": "text/event-stream"})

        return AsyncOpenAI(
            api_key="test-key", base_url="https://example.invalid/v1", max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        )

    async def test_only_visible_chunks_reach_the_caller_in_order(self):
        body = (event({"role": "assistant"}) + event({"reasoning_content": "internal"})
                + event({"content": "hey"}) + event({"content": " 😂"}, "stop"))
        async with self.client(body) as client:
            reply = stream_reply(client, self.messages, model="test-model")
            self.assertEqual([piece async for piece in reply], ["hey", " 😂"])

    async def test_partial_text_survives_but_incomplete_stream_raises(self):
        for reason in (None, "length"):
            with self.subTest(reason=reason):
                async with self.client(event({"content": "partial"}, reason)) as client:
                    reply = stream_reply(client, self.messages, model="test-model")
                    self.assertEqual(await anext(reply), "partial")
                    with self.assertRaises(RuntimeError):
                        await anext(reply)

    async def test_provider_failure_reaches_the_caller(self):
        async with self.client("rate limited", status=429) as client:
            with self.assertRaises(RateLimitError):
                await anext(stream_reply(client, self.messages, model="test-model"))
