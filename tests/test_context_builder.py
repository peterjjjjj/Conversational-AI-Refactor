from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from context_builder import STYLE_PROMPT_V1, build_messages
from history import ChatHistory


class ContextBuilderTest(unittest.TestCase):
    def test_replay_same_chat_with_two_styles(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "chat.db"
            with closing(ChatHistory(path)) as store:
                chat = store.create_conversation("Project")
                other_chat = store.create_conversation("Dinner")
                store.add_message(chat, "user", "hey 😂  ")
                store.add_message(other_chat, "user", "pizza tonight?")
                store.add_message(chat, "assistant", "hey")
                store.add_message(chat, "user", "where were we?")

            with closing(ChatHistory(path)) as reopened:
                turns = reopened.messages(chat)

        for style in (STYLE_PROMPT_V1, "Use a formal tone."):
            with self.subTest(style=style):
                self.assertEqual(build_messages(style, turns), [
                    {"role": "system", "content": style},
                    {"role": "user", "content": "hey 😂  "},
                    {"role": "assistant", "content": "hey"},
                    {"role": "user", "content": "where were we?"},
                ])
