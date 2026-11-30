"""Read and write conversations inside a transaction owned by the caller."""

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.app.models import (
    Conversation,
    Message,
    MessageRole,
    MessageStatus,
    utc_now,
)


class ConversationRepository:
    """Flush changes to the database, but let the caller commit or roll them back."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, title: str = "New chat") -> Conversation:
        title = title.strip()
        if not title or len(title) > 200:
            raise ValueError("Conversation title must contain 1 to 200 characters.")
        conversation = Conversation(title=title)
        self.session.add(conversation)
        self.session.flush()
        return conversation

    def get(self, conversation_id: str) -> Conversation:
        conversation = self.session.get(Conversation, conversation_id)
        if conversation is None:
            raise LookupError(f"Conversation {conversation_id} does not exist.")
        return conversation

    def list_conversations(
        self, *, limit: int = 50, offset: int = 0
    ) -> list[Conversation]:
        self._validate_page(limit, offset)
        statement = (
            select(Conversation)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(statement))

    def delete(self, conversation_id: str) -> None:
        self.get(conversation_id)
        # The database foreign key deletes the conversation's messages too.
        self.session.execute(
            delete(Conversation).where(Conversation.id == conversation_id)
        )

    def add_message(
        self,
        conversation_id: str,
        *,
        role: MessageRole,
        content: str,
        status: MessageStatus = MessageStatus.COMPLETED,
    ) -> Message:
        role = MessageRole(role)
        status = MessageStatus(status)
        if role == MessageRole.USER:
            if not content.strip():
                raise ValueError("User messages cannot be empty.")
            if status != MessageStatus.COMPLETED:
                raise ValueError("User messages must have completed status.")

        # Increment and read the counter in one write statement, rather than
        # SELECT MAX(position) followed by INSERT (which can race).
        next_position = self.session.scalar(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                next_message_position=Conversation.next_message_position + 1,
                updated_at=utc_now(),
            )
            .returning(Conversation.next_message_position)
        )
        if next_position is None:
            raise LookupError(f"Conversation {conversation_id} does not exist.")

        message = Message(
            conversation_id=conversation_id,
            position=next_position - 1,
            role=role,
            content=content,
            status=status,
        )
        self.session.add(message)
        self.session.flush()
        return message

    def list_messages(
        self, conversation_id: str, *, limit: int = 100, offset: int = 0
    ) -> list[Message]:
        self._validate_page(limit, offset)
        self.get(conversation_id)
        statement = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.position)
            .limit(limit)
            .offset(offset)
        )
        return list(self.session.scalars(statement))

    def update_assistant_message(
        self,
        message_id: str,
        *,
        content: str,
        status: MessageStatus = MessageStatus.STREAMING,
    ) -> Message:
        status = MessageStatus(status)
        # Only a streaming assistant message may change. A terminal response is
        # preserved as history; regeneration will create another message later.
        statement = (
            update(Message)
            .where(
                Message.id == message_id,
                Message.role == MessageRole.ASSISTANT,
                Message.status == MessageStatus.STREAMING,
            )
            .values(content=content, status=status, updated_at=utc_now())
            .returning(Message)
        )
        message = self.session.scalar(
            statement.execution_options(populate_existing=True)
        )
        if message is None:
            if self.session.get(Message, message_id) is None:
                raise LookupError(f"Message {message_id} does not exist.")
            raise ValueError("Only streaming assistant messages can be updated.")
        self.session.execute(
            update(Conversation)
            .where(Conversation.id == message.conversation_id)
            .values(updated_at=utc_now())
        )
        return message

    @staticmethod
    def _validate_page(limit: int, offset: int) -> None:
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Limit must be 1 to 100 and offset must be nonnegative.")
