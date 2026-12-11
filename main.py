import os
from contextlib import asynccontextmanager, closing
from pathlib import Path

from typing import Annotated

from fastapi import FastAPI, HTTPException, Path as PathParam, Request
from pydantic import BaseModel, ConfigDict

from history import ChatHistory


@asynccontextmanager
async def lifespan(app: FastAPI):
    database_path = Path(__file__).parent / "data" / "chatbot.db"
    with closing(ChatHistory(database_path)) as history:
        app.state.history = history
        yield


app_name = os.getenv("CHATBOT_APP_NAME", "Personal Voice Chatbot")
app = FastAPI(title=app_name, lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "running in Docker"}


class CreateChat(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, str_min_length=1)

    title: str


@app.post("/chats", status_code=201)
def create_chat(body: CreateChat, request: Request) -> dict[str, int]:
    history: ChatHistory = request.app.state.history
    chat_id = history.create_conversation(body.title)
    return {"id": chat_id}


class ChatSummary(BaseModel):
    id: int
    title: str


@app.get("/chats")
def list_chats(request: Request) -> list[ChatSummary]:
    history: ChatHistory = request.app.state.history
    return [ChatSummary(id=chat.id, title=chat.title) for chat in history.list_conversations()]


class ChatMessage(BaseModel):
    id: int
    role: str
    content: str
    status: str | None


@app.get("/chats/{chat_id}/messages")
def list_messages(chat_id: Annotated[int, PathParam(gt=0, le=2**63 - 1)], request: Request) -> list[ChatMessage]:
    history: ChatHistory = request.app.state.history
    try:
        rows = history.messages_with_status(chat_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Chat not found") from None
    return [
        ChatMessage(id=message.id, role=message.role, content=message.content, status=status)
        for message, status in rows
    ]

