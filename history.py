"""Store and reopen text conversations in a local SQLite file."""

from pathlib import Path

from sqlalchemy import JSON, CheckConstraint, ForeignKey, URL, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str]


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (CheckConstraint("role IN ('user', 'assistant')"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str]
    content: Mapped[str]


class Generation(Base):
    """One model request, including attempts that ended before any text arrived."""
    __tablename__ = "generations"
    __table_args__ = (CheckConstraint("status IN ('completed', 'cancelled', 'failed')"),)

    user_message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"), primary_key=True)
    reply_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"), unique=True)
    model: Mapped[str]
    request_messages: Mapped[list] = mapped_column(JSON)
    status: Mapped[str]


class ChatHistory:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(URL.create("sqlite", database=str(path)))

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON").close()

        # Bootstrap the first schema. Future changes to existing tables need migrations.
        Base.metadata.create_all(self.engine)

    def create_conversation(self, title: str) -> int:
        if not title.strip():
            raise ValueError("Give the conversation a title.")
        with Session(self.engine) as session, session.begin():
            conversation = Conversation(title=title.strip())
            session.add(conversation)
            session.flush()  # SQLite assigns the ID when the row is inserted.
            return conversation.id

    def list_conversations(self) -> list[Conversation]:
        with Session(self.engine) as session:
            query = select(Conversation).order_by(Conversation.id.desc())
            return list(session.scalars(query))

    def add_message(self, conversation_id: int, role: str, content: str) -> int:
        if role not in ("user", "assistant"):
            raise ValueError("Role must be 'user' or 'assistant'.")
        if not content.strip():
            raise ValueError("Message content cannot be blank.")
        with Session(self.engine) as session, session.begin():
            if session.get(Conversation, conversation_id) is None:
                raise KeyError(conversation_id)
            message = Message(conversation_id=conversation_id, role=role, content=content)
            session.add(message)
            session.flush()
            return message.id

    def save_generation(self, user_message_id: int, model: str, request_messages: list,
                        content: str, status: str) -> None:
        """Commit the visible reply and its generation record together."""
        with Session(self.engine) as session, session.begin():
            user = session.get(Message, user_message_id)
            if user is None or user.role != "user":
                raise ValueError("A generation must belong to a saved user message.")
            reply_id = None
            if content:
                reply = Message(conversation_id=user.conversation_id, role="assistant", content=content)
                session.add(reply)
                session.flush()
                reply_id = reply.id
            session.add(Generation(user_message_id=user.id, reply_id=reply_id, model=model,
                                   request_messages=request_messages, status=status))

    def messages(self, conversation_id: int) -> list[Message]:
        with Session(self.engine) as session:
            if session.get(Conversation, conversation_id) is None:
                raise KeyError(conversation_id)
            query = select(Message).where(Message.conversation_id == conversation_id)
            # SQLite assigns increasing integer IDs as messages are inserted.
            return list(session.scalars(query.order_by(Message.id)))

    def close(self) -> None:
        self.engine.dispose()

    def messages_with_status(self, conversation_id: int) -> list[tuple[Message, str | None]]:
        with Session(self.engine) as session:
            if session.get(Conversation, conversation_id) is None:
                raise KeyError(conversation_id)
            # Keep messages even when they have no associated model reply record.
            query = (
                select(Message, Generation.status)
                .outerjoin(Generation, Generation.reply_id == Message.id)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id)
            )
            return [(message, status) for message, status in session.execute(query)]
