"""Recovering the reason behind a decision, and the rails around it.

The model itself cannot be tested here — these run offline, in milliseconds, and
call a fake. What is tested is everything that decides whether its answer is
believed: that a reason it did not find stays empty, that an item number it
invents cannot overwrite a different finding, that a cached answer is not paid
for twice, and that a missing CLI degrades instead of failing quietly.
"""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from lib import explain
from lib.index import Entry
from tests.helpers import World, granted, permit, runner


def fake_claude(directory: Path, payload: str, exit_code: int = 0) -> str:
    """A stand-in for the CLI that prints whatever the test wants."""
    script = directory / "fake-claude"
    script.write_text(
        "#!/bin/sh\ncat <<'ANSWER'\n" + payload + "\nANSWER\n" + f"exit {exit_code}\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def entry(line=5, session="s1"):
    return Entry(
        kind="decision",
        confidence="strong",
        matched=["id-rather"],
        quote="I'd rather have the flag on the recommendation",
        subject="s",
        project="-proj",
        project_label="proj",
        session=session,
        timestamp="2026-08-21T03:00:00Z",
        line_number=line,
    )


def transcript(root: Path, project="-proj", session="s1") -> Path:
    folder = root / project
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{session}.jsonl"
    rows = [
        {"type": "user", "message": {"content": "Should the flag block the idea or just mark it?"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Blocking would veto whole ideas on one signal. Marking keeps them visible."}]}},
        {"type": "user", "message": {"content": "ok"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Then I'll grade it."}]}},
        {"type": "user", "message": {"content": "I'd rather have the flag on the recommendation"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


class TheWindowShowsBothSidesOfTheConversation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = transcript(self.root)

    def test_the_agents_turns_are_included_because_that_is_where_the_reason_is(self):
        # Every other view in this tool reads only what the person typed. That
        # rule is wrong here: a decision is usually agreement with something an
        # agent proposed, so reading the user side alone returns "ok".
        rows = explain.window(self.path, 5, before=3, after=1)
        roles = {role for role, _text in rows}
        self.assertIn("assistant", roles)
        self.assertTrue(any("Blocking would veto" in text for _role, text in rows))

    def test_whoever_runs_it_is_the_person_in_the_prompt(self):
        # The prompt once called every user by the author's name. A stranger's
        # model was told it was reading someone else's conversation.
        prompt = explain.build_prompt([{
            "project": "p", "day": "2026-10-08", "quote": "ok, do that",
            "conversation": [("user", "ok, do that"), ("assistant", "Blocking it.")],
        }])
        self.assertIn("[PERSON] ok, do that", prompt)
        self.assertIn("[AGENT] Blocking it.", prompt)

    def test_a_missing_transcript_returns_nothing_rather_than_raising(self):
        self.assertEqual(explain.window(self.root / "gone.jsonl", 5, 3, 2), [])


class AnAnswerIsBelievedOnlyAsFarAsItGoes(unittest.TestCase):
    def test_json_wrapped_in_prose_and_backticks_is_still_read(self):
        raw = 'Here you go:\n```json\n[{"n": 1, "what": "x", "why": "y", "stated": true}]\n```\nHope that helps.'
        self.assertEqual(len(explain.parse_answer(raw, 1)), 1)

    def test_an_item_number_that_was_never_asked_about_is_dropped(self):
        # A hallucinated index would otherwise write one finding's reasoning
        # onto a different finding, which is worse than no answer.
        raw = '[{"n": 1, "what": "real"}, {"n": 7, "what": "invented"}]'
        rows = explain.parse_answer(raw, 2)
        self.assertEqual([r["n"] for r in rows], [1])

    def test_an_answer_that_is_not_json_at_all_returns_nothing(self):
        self.assertEqual(explain.parse_answer("I could not do that", 3), [])


class AReasonThatWasNotStatedStaysEmpty(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.root = self.dir / "projects"
        transcript(self.root)

    def _run(self, payload, cache=None):
        return explain.explain_entries(
            [entry()],
            self.root,
            runner(fake_claude(self.dir, payload)),
            permit,
            batch_size=8,
            before=3,
            after=2,
            cache=cache,
        )

    def test_a_reason_the_model_says_was_not_stated_is_not_kept(self):
        reasons, stats = self._run('[{"n":1,"what":"He chose to flag it","why":"probably speed","stated":false}]')
        reason = reasons[entry().key()]
        self.assertEqual(reason.why, "")
        self.assertFalse(reason.stated)
        self.assertEqual(stats["not_stated"], 1)
        self.assertEqual(reason.what, "He chose to flag it", "the decision itself is still recorded")

    def test_claiming_a_reason_while_giving_none_does_not_count_as_stated(self):
        reasons, _ = self._run('[{"n":1,"what":"x","why":"   ","stated":true}]')
        self.assertFalse(reasons[entry().key()].stated)

    def test_a_stated_reason_is_kept(self):
        reasons, stats = self._run('[{"n":1,"what":"Flag not block","why":"one signal should not veto an idea","stated":true}]')
        self.assertEqual(stats["explained"], 1)
        self.assertIn("veto", reasons[entry().key()].why)


class TheModelIsPaidForOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.root = self.dir / "projects"
        transcript(self.root)

    def test_an_answer_already_held_for_the_same_text_is_not_asked_again(self):
        good = fake_claude(self.dir, '[{"n":1,"what":"x","why":"y","stated":true}]')
        reasons, _ = explain.explain_entries(
            [entry()], self.root, runner(good), permit, 8, 3, 2
        )
        # Anything that runs now would fail loudly: the command does not exist.
        again, stats = explain.explain_entries(
            [entry()], self.root, runner("no-such-command"), permit, 8, 3, 2, cache=reasons
        )
        self.assertEqual(stats["cached"], 1)
        self.assertEqual(stats["calls"], 0)
        self.assertEqual(again[entry().key()].why, "y")

    def test_a_changed_conversation_invalidates_the_cached_reason(self):
        good = fake_claude(self.dir, '[{"n":1,"what":"x","why":"y","stated":true}]')
        reasons, _ = explain.explain_entries([entry()], self.root, runner(good), permit, 8, 3, 2)
        transcript(self.root)  # rewritten
        path = self.root / "-proj" / "s1.jsonl"
        path.write_text(path.read_text().replace("Blocking would veto", "Something else entirely"))
        _again, stats = explain.explain_entries(
            [entry()], self.root, runner(good), permit, 8, 3, 2, cache=reasons
        )
        self.assertEqual(stats["cached"], 0)
        self.assertEqual(stats["calls"], 1)


class WithoutTheCliEverythingElseStillWorks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "projects"
        transcript(self.root)

    def test_a_missing_command_says_so_instead_of_returning_nothing(self):
        with self.assertRaises(explain.ModelUnavailable) as caught:
            explain.explain_entries(
                [entry()], self.root, runner("definitely-not-installed"), permit, 8, 3, 2
            )
        self.assertIn("could not be started", str(caught.exception))
        self.assertFalse(caught.exception.ran, "it never started, so nothing was paid for")

    def test_a_command_that_fails_is_not_mistaken_for_an_empty_answer(self):
        directory = Path(self.tmp.name)
        broken = fake_claude(directory, "boom", exit_code=3)
        with self.assertRaises(explain.ModelUnavailable):
            explain.explain_entries([entry()], self.root, runner(broken), permit, 8, 3, 2)



class OnlyAStatedReasonCountsAsOne(unittest.TestCase):
    """Eight decisions the model called "not stated" are not eight reasons recovered.
    The home screen and the Decisions note must say so, and the note already does
    for each decision, line by line."""

    def setUp(self):
        self.world = World(overrides={"PT_UNATTENDED_CLOUD_SENDS": "allow"})
        self.addCleanup(self.world.close)
        self.world.run("scan", "--quiet")
        self.world.run("explain", "--quiet")
        self.cache = self.world.state / "reasons.json"
        self.assertIn("1 carry the reasoning", self.world.run(), "a stated reason counts")

    def say_it_was_not_stated(self):
        payload = json.loads(self.cache.read_text(encoding="utf-8"))
        for row in payload["reasons"].values():
            row.update(stated=False, why="")
        self.cache.write_text(json.dumps(payload), encoding="utf-8")

    def test_the_home_screen_does_not_count_a_reason_the_model_said_was_missing(self):
        self.say_it_was_not_stated()
        self.assertIn("0 carry the reasoning", self.world.run())

    def test_the_decisions_note_does_not_either(self):
        self.say_it_was_not_stated()
        vault = self.world.home / "vault"
        self.world.run("notes", "--out", str(vault))
        text = (vault / "Decisions.md").read_text(encoding="utf-8")
        self.assertIn("0 of them carry the reasoning", text)
        self.assertIn("not stated in the conversation", text)


if __name__ == "__main__":
    unittest.main()


class AnyRunnerWillDo(unittest.TestCase):
    """Which model answers is not this tool's business.

    All three templates below were run against real findings on 2026-08-22:
    Claude Code, Codex, and a model on the machine with nothing leaving it.
    """

    def test_the_prompt_goes_in_as_one_argument_however_long_it_is(self):
        argv, _ = explain.build_command("claude -p {prompt} --model {model}", "a b\nc", "M")
        self.assertEqual(argv, ["claude", "-p", "a b\nc", "--model", "M"])

    def test_a_template_without_a_prompt_slot_wants_it_on_standard_input(self):
        argv, _ = explain.build_command("ollama run {model} --think=false", "hello", "qwen")
        self.assertEqual(argv, ["ollama", "run", "qwen", "--think=false"])
        self.assertNotIn("hello", argv)

    def test_a_prompt_full_of_quotes_cannot_change_the_shape_of_the_command(self):
        # Substitution happens after the line is split, never before. Otherwise
        # a transcript containing `; rm -rf` would be a command, not a quote.
        argv, _ = explain.build_command(
            "claude -p {prompt}", '"; rm -rf / ; echo "', "M"
        )
        self.assertEqual(argv, ["claude", "-p", '"; rm -rf / ; echo "'])

    def test_an_empty_template_says_so_rather_than_running_nothing(self):
        with self.assertRaises(explain.ModelUnavailable):
            explain.build_command("   ", "p", "m")


class RunnersDecorateTheirAnswers(unittest.TestCase):
    """Every one of them prints something around the JSON, and a call that has
    already been paid for must not be thrown away over it."""

    ANSWER = '[{"n": 1, "what": "x", "why": "y", "stated": true}]'

    def test_a_banner_before_and_a_token_count_after_are_ignored(self):
        # Codex, verbatim in shape: banner, answer, token count, then the answer
        # again, then transport errors.
        raw = (
            "--------\nworkdir: /x\nmodel: gpt-5.5\n--------\nuser\n"
            + self.ANSWER
            + "\ntokens used\n13,202\n"
            + self.ANSWER
            + "\nERROR: fail to delete session\n"
        )
        rows = explain.parse_answer(raw, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["what"], "x")

    def test_cursor_codes_painted_through_the_answer_are_stripped(self):
        # `ollama run` word-wraps even when nothing is watching.
        raw = "Thinking...\n\x1b[2D\x1b[K" + self.ANSWER + "\x1b[K\n"
        self.assertEqual(len(explain.parse_answer(raw, 1)), 1)

    def test_the_fullest_answer_wins_when_several_are_printed(self):
        raw = '[{"n": 1}]\nthen the real one:\n[{"n": 1, "what": "x"}, {"n": 2, "what": "y"}]'
        rows = explain.parse_answer(raw, 2)
        self.assertEqual(len(rows), 2)


class WhichSentenceActuallyCausedThis(unittest.TestCase):
    """Attribution by reading the diff, and the rails that keep it honest.

    Proximity answers "what was said last". This answers "what caused this", and
    the difference only matters if the answer is allowed to be "none of these" —
    otherwise it is proximity again, wearing a better sentence.
    """

    class FakeCommit:
        sha = "a" * 40
        short = "aaaaaaa"
        when = "2026-08-21T10:41:09+07:00"
        subject = "Trim the lead noise off every clip"
        repo = "/repo"

    class FakeMessage:
        def __init__(self, text, when="2026-08-21T03:00:00Z"):
            self.text = text
            self.timestamp = when
            self.session = "s1"
            self.line_number = 1

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.candidates = [self.FakeMessage("morning"), self.FakeMessage("trim the noise")]

    def run_with(self, payload):
        commit, diff = self.FakeCommit(), "diff --git a/voice.py"
        prompt = explain.build_attribution_prompt(commit, diff, self.candidates)
        return explain.attribute(
            commit, diff, self.candidates, granted(fake_claude(self.dir, payload), [prompt]),
        )

    def test_it_can_point_at_one_message(self):
        verdict = self.run_with('{"chose": 2, "why": "names the trim", "confidence": "high"}')
        self.assertTrue(verdict.found_one)
        self.assertEqual(verdict.chose, 2)
        self.assertEqual(verdict.confidence, "high")

    def test_none_of_them_is_a_real_answer(self):
        # Most commits follow from work already under way. If this cannot come
        # back empty, it is proximity with extra steps.
        verdict = self.run_with('{"chose": 0, "why": "nothing here matches the diff", "confidence": "low"}')
        self.assertFalse(verdict.found_one)
        self.assertIn("nothing here", verdict.why)

    def test_a_message_number_that_does_not_exist_is_refused(self):
        verdict = self.run_with('{"chose": 9, "why": "made up", "confidence": "high"}')
        self.assertFalse(verdict.found_one)

    def test_confidence_is_low_unless_it_is_actually_high(self):
        verdict = self.run_with('{"chose": 1, "why": "x", "confidence": "quite sure"}')
        self.assertEqual(verdict.confidence, "low")

    def test_an_unreadable_answer_claims_nothing(self):
        self.assertFalse(self.run_with("I am afraid I cannot do that").found_one)

    def test_with_nothing_to_choose_from_it_does_not_ask(self):
        verdict = explain.attribute(
            self.FakeCommit(), "diff", [], granted("no-such-command", [])
        )
        self.assertFalse(verdict.found_one)

    def test_the_diff_is_in_the_question(self):
        prompt = explain.build_attribution_prompt(
            self.FakeCommit(), "diff --git a/voice.py\n+    trim(0.15)", self.candidates
        )
        self.assertIn("trim(0.15)", prompt, "asking without the diff is asking about a title")
        self.assertIn("[2]", prompt)
