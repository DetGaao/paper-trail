"""Three things wear the `user` role. Only one of them is a decision.

If harness injections and agent dispatch prompts count as things a person said,
the output fills with "YOU ARE HEADLESS AND THERE IS NO NEXT TURN" and nobody
opens it twice.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import transcripts  # noqa: E402

MIN = 10
MAX = 2000


def _write(path: Path, records: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )


def _user(content, timestamp="2026-08-11T03:24:00Z"):
    return {"type": "user", "timestamp": timestamp, "message": {"content": content}}


class OnlyWhatAPersonTypedCounts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "session.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def _messages(self, records, min_chars=MIN, max_chars=MAX):
        _write(self.path, records)
        return list(
            transcripts.iter_typed_messages(self.path, "a-project", min_chars, max_chars)
        )

    def test_a_typed_message_is_kept(self):
        messages = self._messages([_user("Let's pick that up next session")])
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].text, "Let's pick that up next session")

    def test_a_tool_result_is_not_a_message(self):
        records = [_user([{"type": "tool_result", "content": "files listed"}])]
        self.assertEqual(self._messages(records), [])

    def test_a_system_reminder_is_not_a_message(self):
        records = [_user("<system-reminder>do the thing</system-reminder>")]
        self.assertEqual(self._messages(records), [])

    def test_a_pasted_skill_body_is_not_a_message(self):
        records = [_user("Base directory for this skill: /Users/x/.claude/skills/recap")]
        self.assertEqual(self._messages(records), [])

    def test_a_dispatch_prompt_is_not_a_message(self):
        records = [
            _user("YOU ARE HEADLESS AND THERE IS NO NEXT TURN. This is claude -p"),
            _user("Reply with exactly: DONE, and nothing else at all."),
        ]
        self.assertEqual(self._messages(records), [])

    def test_a_machine_adds_its_own_dispatch_vocabulary(self):
        """Only two openings ship in the code. A setup running its own agents has
        its own, and they name that setup as surely as its folders do, which is
        why they live in a file that is never published."""
        sentence = "Task 41 dispatched to the build agent, execute it in full."
        self.assertFalse(transcripts.is_machine_written(sentence, prefixes=()))
        self.assertTrue(
            transcripts.is_machine_written(sentence, prefixes=("task 41 dispatched to",))
        )

    def test_the_extra_openings_are_read_from_the_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "machine-prefixes.txt"
            path.write_text("# mine\nrun the nightly sweep\n\n", encoding="utf-8")
            prefixes = transcripts.read_machine_prefixes(path)
        self.assertIn("run the nightly sweep", prefixes)
        self.assertIn("you are headless", prefixes, "the shipped ones stay")

    def test_a_hook_banner_is_stripped_but_the_message_survives(self):
        records = [
            _user("[ambition-engine] Be the co-founder, not the order-taker\nLet's pick that up next session")
        ]
        messages = self._messages(records)
        self.assertEqual(len(messages), 1)
        self.assertNotIn("ambition-engine", messages[0].text)
        self.assertIn("next session", messages[0].text)

    def test_a_pasted_document_is_too_long_to_be_a_decision(self):
        records = [_user("x" * 5000)]
        self.assertEqual(self._messages(records), [])

    def test_a_one_word_reply_is_too_short_to_hold_a_finding(self):
        records = [_user("ok")]
        self.assertEqual(self._messages(records), [])

    def test_a_broken_line_does_not_stop_the_file(self):
        self.path.write_text(
            "{not json at all\n" + json.dumps(_user("Let's park that for now")) + "\n",
            encoding="utf-8",
        )
        messages = list(
            transcripts.iter_typed_messages(self.path, "a-project", MIN, MAX)
        )
        self.assertEqual(len(messages), 1)

    def test_assistant_turns_are_not_user_messages(self):
        records = [{"type": "assistant", "message": {"content": "I will do that next session"}}]
        self.assertEqual(self._messages(records), [])

    def test_a_session_that_opens_by_assigning_an_identity_was_started_by_a_script(self):
        records = [
            _user("You are Opportunity Scout running LOCALLY on this Mac. Read run.md."),
            _user("Right, that ran fine. Let's park the second leg for now."),
        ]
        messages = self._messages(records)
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].text.startswith("Right"))

    def test_the_same_words_later_in_a_conversation_are_a_person_talking(self):
        # "You are notoriously bad at estimating times" is the person, every time.
        # Fifteen messages in this corpus open that way after the first turn and
        # not one of them is machine-written.
        records = [
            _user("Let's look at the estimates for the swing trades again"),
            _user("You are notoriously bad at estimating times, so halve it"),
        ]
        messages = self._messages(records)
        self.assertEqual(len(messages), 2)

    def test_the_line_number_is_recorded_so_a_finding_can_be_checked(self):
        records = [_user("filler message that is long enough"), _user("Let's revisit this later on")]
        messages = self._messages(records)
        self.assertEqual(messages[1].line_number, 2)


if __name__ == "__main__":
    unittest.main()
