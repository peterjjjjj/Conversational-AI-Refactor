"""Create a sample conversation, reconnect, and print its saved messages."""

from backend.app.config import Settings
from backend.app.database import create_database_engine, create_session_factory
from backend.app.models import MessageRole
from backend.app.repositories.conversations import ConversationRepository


def main() -> None:
    settings = Settings()
    engine = create_database_engine(settings.database_path)
    sessions = create_session_factory(engine)
    try:
        # Successful exit commits both the conversation and its messages.
        with sessions.begin() as session:
            repository = ConversationRepository(session)
            conversation = repository.create("Persistence demo")
            repository.add_message(
                conversation.id, role=MessageRole.USER, content="hey, remember this 😂"
            )
            repository.add_message(
                conversation.id, role=MessageRole.ASSISTANT, content="yeah, saved it"
            )
            conversation_id = conversation.id
    finally:
        engine.dispose()

    # A new engine opens new connections to the same file. Nothing is read from
    # the previous session's in-memory objects.
    engine = create_database_engine(settings.database_path)
    sessions = create_session_factory(engine)
    try:
        with sessions() as session:
            repository = ConversationRepository(session)
            print(f"Database: {settings.database_path}")
            print(f"Conversation: {repository.get(conversation_id).title} ({conversation_id})")
            for message in repository.list_messages(conversation_id):
                print(f"{message.position}: {message.role.value}: {message.content}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
