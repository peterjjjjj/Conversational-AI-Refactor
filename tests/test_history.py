from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from history import ChatHistory


class ChatHistoryTest(unittest.TestCase):
    def test_reopen_returns_only_the_selected_chat_in_order(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "history.db"
            history = ChatHistory(path)
            try:
                first = history.create_conversation("Weekend")
                second = history.create_conversation("Project")
                history.add_message(first, "user", "hey 😂  ")
                history.add_message(second, "user", "separate topic")
                history.add_message(first, "assistant", "what's up?")
            finally:
                history.close()

            reopened = ChatHistory(path)
            try:
                replies = reopened.messages(first)
                self.assertEqual(
                    [(reply.role, reply.content) for reply in replies],
                    [("user", "hey 😂  "), ("assistant", "what's up?")],
                )
                with self.assertRaises(KeyError):
                    reopened.add_message(999, "user", "unknown conversation")
            finally:
                reopened.close()
