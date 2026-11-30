"""Exercise durability, transaction boundaries, ordering, and data integrity."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from alembic import command
import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from backend.app.config import PROJECT_ROOT, Settings
from backend.app.database import create_database_engine, create_session_factory
from backend.app.models import Message, MessageRole, MessageStatus
from backend.app.repositories.conversations import ConversationRepository


def test_history_survives_reopening_the_database(sessions, engine):
    original_text = "nah 😂\n  lets figure it out  "
    with sessions.begin() as session:
        repository = ConversationRepository(session)
        conversation = repository.create("First chat")
        repository.add_message(
            conversation.id, role=MessageRole.USER, content=original_text
        )
        repository.add_message(
            conversation.id, role=MessageRole.USER, content="one more thing"
        )
        repository.add_message(
            conversation.id, role=MessageRole.ASSISTANT, content="yeah go ahead"
        )
        conversation_id = conversation.id

    database_path = Settings().database_path
    engine.dispose()
    reopened_engine = create_database_engine(database_path)
    try:
        reopened_sessions = create_session_factory(reopened_engine)
        with reopened_sessions() as session:
            repository = ConversationRepository(session)
            assert repository.get(conversation_id).title == "First chat"
            messages = repository.list_messages(conversation_id)
            assert [message.position for message in messages] == [0, 1, 2]
            assert [message.content for message in messages] == [
                original_text, "one more thing", "yeah go ahead"
            ]
            assert all(message.status == MessageStatus.COMPLETED for message in messages)
    finally:
        reopened_engine.dispose()


def test_transaction_failure_rolls_back_pending_writes(sessions):
    with sessions.begin() as session:
        conversation_id = ConversationRepository(session).create().id

    with pytest.raises(RuntimeError, match="operation failed"):
        with sessions.begin() as session:
            ConversationRepository(session).add_message(
                conversation_id, role=MessageRole.USER, content="hello"
            )
            raise RuntimeError("operation failed")

    with sessions.begin() as session:
        repository = ConversationRepository(session)
        assert repository.list_messages(conversation_id) == []
        assert repository.get(conversation_id).next_message_position == 0
        assert repository.add_message(
            conversation_id, role=MessageRole.USER, content="retry"
        ).position == 0


def test_orphan_message_is_rejected_by_the_database(sessions):
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        with sessions.begin() as session:
            session.add(Message(
                conversation_id="missing-conversation",
                position=0,
                role=MessageRole.USER,
                content="cannot be orphaned",
            ))


def test_deleting_a_conversation_cascades_to_messages(sessions):
    with sessions.begin() as session:
        repository = ConversationRepository(session)
        conversation_id = repository.create().id
        repository.add_message(
            conversation_id, role=MessageRole.USER, content="delete with parent"
        )

    with sessions.begin() as session:
        ConversationRepository(session).delete(conversation_id)

    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Message)) == 0
        with pytest.raises(LookupError):
            ConversationRepository(session).get(conversation_id)


def test_partial_response_and_cancellation_are_preserved(sessions):
    with sessions.begin() as session:
        repository = ConversationRepository(session)
        conversation_id = repository.create().id
        message_id = repository.add_message(
            conversation_id,
            role=MessageRole.ASSISTANT,
            content="",
            status=MessageStatus.STREAMING,
        ).id

    with sessions.begin() as session:
        repository = ConversationRepository(session)
        repository.update_assistant_message(message_id, content="yeah lets")
        repository.update_assistant_message(
            message_id, content="yeah lets start", status=MessageStatus.CANCELLED
        )

    with sessions() as session:
        repository = ConversationRepository(session)
        message = repository.list_messages(conversation_id)[0]
        assert message.content == "yeah lets start"
        assert message.status == MessageStatus.CANCELLED
        with pytest.raises(ValueError, match="Only streaming"):
            repository.update_assistant_message(message_id, content="overwrite")


def test_invalid_user_status_is_rejected_even_without_repository_validation(sessions):
    with sessions.begin() as session:
        conversation_id = ConversationRepository(session).create().id

    with pytest.raises(IntegrityError, match="ck_messages_user_status"):
        with sessions.begin() as session:
            session.add(Message(
                conversation_id=conversation_id,
                position=0,
                role=MessageRole.USER,
                content="hello",
                status=MessageStatus.STREAMING,
            ))


def test_concurrent_appends_get_distinct_ordered_positions(sessions):
    with sessions.begin() as session:
        conversation_id = ConversationRepository(session).create().id

    barrier = Barrier(4)

    def append_message(index: int) -> int:
        barrier.wait(timeout=10)
        with sessions.begin() as session:
            return ConversationRepository(session).add_message(
                conversation_id, role=MessageRole.USER, content=f"message {index}"
            ).position

    with ThreadPoolExecutor(max_workers=4) as executor:
        positions = list(executor.map(append_message, range(4)))

    assert sorted(positions) == [0, 1, 2, 3]
    with sessions() as session:
        messages = ConversationRepository(session).list_messages(conversation_id)
        assert [message.position for message in messages] == [0, 1, 2, 3]
        assert {message.content for message in messages} == {
            f"message {index}" for index in range(4)
        }


def test_missing_conversation_and_invalid_inputs_do_not_create_messages(sessions):
    with sessions.begin() as session:
        repository = ConversationRepository(session)
        with pytest.raises(LookupError):
            repository.add_message("missing", role=MessageRole.USER, content="hello")
        with pytest.raises(ValueError):
            repository.create("   ")
        with pytest.raises(ValueError):
            repository.create("x" * 201)
        conversation = repository.create()
        with pytest.raises(ValueError):
            repository.add_message(conversation.id, role=MessageRole.USER, content=" \n")
        with pytest.raises(ValueError):
            repository.list_conversations(limit=0)
        assert repository.list_messages(conversation.id) == []


def test_pagination_and_conversation_recency(sessions):
    with sessions.begin() as session:
        repository = ConversationRepository(session)
        older = repository.create("older")
        newer = repository.create("newer")
        for content in ["first", "second", "third"]:
            repository.add_message(older.id, role=MessageRole.USER, content=content)

        assert [chat.id for chat in repository.list_conversations(limit=1)] == [older.id]
        assert [
            chat.id for chat in repository.list_conversations(limit=1, offset=1)
        ] == [newer.id]
        page = repository.list_messages(older.id, limit=1, offset=1)
        assert [message.content for message in page] == ["second"]


def test_migration_matches_models_and_can_be_reapplied(engine, migration_config):
    command.check(migration_config)
    # This fixture is an isolated temporary database, never the user's chat file.
    command.downgrade(migration_config, "base")
    assert "messages" not in inspect(engine).get_table_names()
    assert "conversations" not in inspect(engine).get_table_names()
    command.upgrade(migration_config, "head")
    assert {"conversations", "messages"} <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1


def test_relative_database_path_does_not_follow_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = Settings(_env_file=None, database_path="data/other.db")
    assert settings.database_path == PROJECT_ROOT / "data" / "other.db"
