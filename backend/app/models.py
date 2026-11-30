"""Database tables for conversations and their ordered messages."""

from datetime import UTC, datetime
from enum import Enum
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SQLAlchemyEnum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    # SQLite does not preserve datetime timezone offsets. All stored timestamps
    # use UTC without tzinfo; API serialization will explicitly label them as UTC.
    return datetime.now(UTC).replace(tzinfo=None)


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    """Collect table metadata for Alembic and the ORM."""


class MessageRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"


class MessageStatus(str, Enum):
    COMPLETED = "completed"
    STREAMING = "streaming"
    CANCELLED = "cancelled"
    FAILED = "failed"


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "length(trim(title)) > 0 AND length(title) <= 100",
            name="ck_conversations_title",
        ),
        CheckConstraint(
            "next_message_position >= 0", name="ck_conversations_next_position"
        ),
        Index("ix_conversations_updated_at", "updated_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    next_message_position: Mapped[int] = mapped_column(default=0, server_default="0")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id", "position", name="uq_messages_conversation_position"
        ),
        CheckConstraint("position >= 0", name="ck_messages_position"),
        CheckConstraint(
            "role != 'user' OR status = 'completed'", name="ck_messages_user_status"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )

    position: Mapped[int]
    role: Mapped[MessageRole] = mapped_column(
        SQLAlchemyEnum(
            MessageRole,
            name="ck_messages_role",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum: [item.value for item in enum],
            validate_strings=True,
        )
    )
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[MessageStatus] = mapped_column(
        SQLAlchemyEnum(
            MessageStatus,
            name="ck_messages_status",
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum: [item.value for item in enum],
            validate_strings=True,
        ),
        default=MessageStatus.COMPLETED,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
