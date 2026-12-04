"""Run two turns in one conversation and inspect the exact second model request."""

import asyncio
from contextlib import aclosing, closing
import json
import os
from pathlib import Path

from sqlalchemy.orm import Session

from chat_service import ChatService
from history import ChatHistory, Generation
from model_client import DEFAULT_MODEL, create_client


async def main():
    path = Path(__file__).resolve().parent / "data" / "demo.db"
    async with create_client() as client:
        with closing(ChatHistory(path)) as history:
            service = ChatService(history, client, os.getenv("CHATBOT_MODEL_NAME", DEFAULT_MODEL))
            chat = history.create_conversation("Two-turn demo")
            for question in ("I'm building a chatbot.", "What am I building?"):
                print(f"User: {question}\nAssistant: ", end="", flush=True)
                async with aclosing(service.send(chat, question)) as reply:
                    async for piece in reply:
                        print(piece, end="", flush=True)
                print()

            last_question = history.messages(chat)[-2]
            with Session(history.engine) as session:
                generation = session.get(Generation, last_question.id)
                print("\nSecond request:")
                print(json.dumps(generation.request_messages, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
