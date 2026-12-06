"""Nothing goes to a model without the person's say-so.

Three commands send text off to a model runner: `explain`, `why --explain` and
`fix`. Before this gate existed, only `explain` said anything first, and what it
said under-counted: a cached finding whose conversation had moved on was sent
again without being mentioned, `why --explain` sent source code silently, and
`fix` sent every rules file under a one-line "Sorting N".

These run the real command in a world of its own. The runner is a fake that
runs here but is not declared local, so the tool must treat it as a cloud
runner — the strict case. No terminal is attached, which is how a schedule or
an agent runs it.
"""

import json
import re
import unittest
from pathlib import Path

from lib import consent, explain, index
from tests.helpers import REPO, World, agent, granted, permit, runner, user


class TheGateItself(unittest.TestCase):
    def outgoing(self, local=False):
        return consent.Outgoing(
            purpose="explain", runner=runner("claude", "sonnet", local=local),
            prompts=["one prompt", "and another"], projects=["alpha", "beta", "alpha"],
            items=3, unit="extract", contents="the conversation around one finding.",
        )

    def test_it_states_what_leaves_before_anything_else(self):
        said = []
        consent.gate(self.outgoing(), at_terminal=True, unattended_cloud=False,
                     ask=lambda _q: "y", say=said.append)
        text = said[0]
        self.assertIn("3 extracts", text)
        self.assertIn(f"{len('one prompt') + len('and another'):,} characters", text)
        self.assertIn("alpha, beta", text)
        self.assertIn("`claude`", text)
        self.assertIn("cloud runner", text)

    def test_a_person_at_the_terminal_is_asked_and_anything_but_yes_sends_nothing(self):
        for answer in ("", "n", "no", "maybe"):
            with self.subTest(answer=answer):
                with self.assertRaises(consent.NotSent):
                    consent.gate(self.outgoing(), at_terminal=True, unattended_cloud=True,
                                 ask=lambda _q: answer, say=lambda *_: None)
        permission = consent.gate(self.outgoing(), at_terminal=True, unattended_cloud=False,
                                  ask=lambda _q: "y", say=lambda *_: None)
        self.assertTrue(permission.covers("one prompt"))

    def test_with_no_one_there_a_cloud_runner_is_refused_unless_the_setting_allows(self):
        with self.assertRaises(consent.NotSent):
            consent.gate(self.outgoing(), at_terminal=False, unattended_cloud=False,
                         say=lambda *_: None)
        consent.gate(self.outgoing(), at_terminal=False, unattended_cloud=True,
                     say=lambda *_: None)

    def test_with_no_one_there_a_local_runner_goes_ahead(self):
        said = []
        consent.gate(self.outgoing(local=True), at_terminal=False, unattended_cloud=False,
                     say=said.append)
        self.assertIn("nothing leaves this machine", said[0])

    def test_a_runner_is_local_only_when_its_program_is_named_and_its_model_is_not_hosted(self):
        self.assertTrue(consent.is_local("ollama run {model}", "qwen3:32b", ["ollama"], environ={}))
        self.assertFalse(consent.is_local("claude -p {prompt}", "sonnet", ["ollama"]))
        self.assertFalse(consent.is_local("ollama run {model}", "gpt-oss:120b-cloud", ["ollama"],
                                          environ={}))

    def test_local_or_cloud_is_decided_from_the_command_that_runs_not_the_model_setting(self):
        # The model setting is only used where the template says {model}. A hosted
        # model named in the command itself is cloud, whatever the setting holds.
        self.assertFalse(consent.is_local("ollama run gpt-oss:120b-cloud --think=false",
                                          "qwen3:32b", ["ollama"], environ={}))
        # And a hosted name in a setting the command never uses sends nothing.
        self.assertTrue(consent.is_local("ollama run qwen3:32b", "gpt-oss:120b-cloud", ["ollama"],
                                         environ={}))

    def test_ollama_pointed_at_another_machine_is_cloud(self):
        for host, local in [("http://gpu.example.com:11434", False), ("10.0.0.7:11434", False),
                            ("127.0.0.1:11434", True), ("http://localhost:11434", True),
                            ("[::1]:11434", True), ("", True)]:
            with self.subTest(host=host):
                self.assertEqual(
                    consent.is_local("ollama run {model}", "qwen3:32b", ["ollama"],
                                     environ={"OLLAMA_HOST": host}),
                    local)

    def test_the_only_door_out_opens_only_for_what_was_stated(self):
        permission = granted("definitely-not-run", ["what was stated"])
        with self.assertRaises(consent.NotSent):
            explain.run_model("something else entirely", permission)


class EverySendIsStatedAndRefusedWithNoOneThere(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.addCleanup(self.world.close)
        self.world.run("scan", "--quiet")

    def test_explain(self):
        out = self.world.run("explain", "--quiet")
        self.assertIn("explain: about to send 1 extract", out)
        self.assertIn("cloud runner", out)
        self.assertIn("Nothing was sent", out)
        self.assertEqual(self.world.calls(), [])

    def test_explain_states_a_cached_finding_whose_conversation_changed(self):
        # Paid for once, then the session went on and the window around the
        # decision changed. Sending it again is a send like any other.
        self.world.run("explain", "--quiet", PT_UNATTENDED_CLOUD_SENDS="allow")
        self.assertEqual(len(self.world.calls()), 1)
        rows = [json.loads(line) for line in self.world.session.read_text().splitlines()]
        rows.insert(3, agent("Agreed. SQLite it is, with the file next to the app."))
        self.world.write_session(rows)
        out = self.world.run("explain", "--quiet")
        self.assertIn("about to send 1 extract", out)
        self.assertIn("Nothing was sent", out)
        self.assertEqual(len(self.world.calls()), 1)

    def test_why_explain(self):
        out = self.world.run("why", str(self.world.repo / "store.py"), "--explain")
        self.assertIn("why --explain: about to send 1 commit", out)
        self.assertIn("diff", out)
        self.assertIn("Nothing was sent", out)
        self.assertEqual(self.world.calls(), [])
        self.assertIn("Keep it in one file", out, "the plain answer still prints")

    def test_allowed_on_purpose_it_goes_ahead_and_still_says_what_went(self):
        out = self.world.run("explain", "--quiet", PT_UNATTENDED_CLOUD_SENDS="allow")
        self.assertIn("about to send 1 extract", out)
        self.assertEqual(len(self.world.calls()), 1)

    def test_a_runner_declared_local_goes_ahead_with_no_one_there(self):
        out = self.world.run("explain", "--quiet",
                             PT_LOCAL_RUNNERS=f"ollama {Path(__import__('sys').executable).name}")
        self.assertIn("nothing leaves this machine", out)
        self.assertEqual(len(self.world.calls()), 1)


class TheStatementNamesEverythingThePromptHolds(unittest.TestCase):
    """The y/N is only worth something if it describes what is sent. Each prompt is
    built from a list of parts, and the statement is written from the same list."""

    def setUp(self):
        self.world = World(overrides={"PT_UNATTENDED_CLOUD_SENDS": "allow"})
        self.addCleanup(self.world.close)
        self.world.run("scan", "--quiet")

    def test_explain_names_the_commits_that_followed_because_the_prompt_sends_them(self):
        session = self.world.home / "s.jsonl"
        self.world.write_session([user("we should use sqlite here, one file beats a server"),
                                  agent("Agreed.")], session)
        entry = index.Entry(kind="decision", confidence="strong", matched=["x"],
                            quote="we should use sqlite here", subject="we should use sqlite here",
                            project="-p", project_label="p", session="s",
                            timestamp="2026-06-02T02:10:00Z", line_number=1,
                            session_path=str(session),
                            changes=[{"subject": "CHANGEX", "files": ["fileX.py"]}])
        statements = []

        def watching(outgoing):
            statements.append((outgoing.prompts[0], outgoing.statement()))
            return permit(outgoing)

        try:
            explain.explain_entries([entry], self.world.home, runner("definitely-not-run"),
                                    watching, 1, 3, 1)
        except explain.ModelUnavailable:
            pass
        prompt, statement = statements[0]
        self.assertIn("Commits that followed: CHANGEX (fileX.py)", prompt)
        self.assertIn("commits that followed", statement)
        self.assertIn("file names", statement)

    def test_every_part_of_the_explain_prompt_is_one_the_statement_names(self):
        item = {"key": "k", "project": "PROJECTX", "day": "2026-06-02", "quote": "QUOTEX",
                "changes": "CHANGEX (fileX.py)", "conversation": [("user", "TURNX")]}
        prompt = explain.build_prompt([item])
        left = prompt.replace(explain.PROMPT_HEAD, "").replace("=== ITEM 1 ===", "")
        for says, render in explain.ITEM_PARTS:
            self.assertTrue(render(item), says)
            left = left.replace(render(item), "")
            self.assertIn(says, explain.item_contents())
        self.assertEqual(left.strip(), "", "the prompt holds something no part accounts for")

    def test_why_explain_names_the_author_and_the_whole_commit_message_it_sends(self):
        out = self.world.run("why", str(self.world.repo / "store.py"), "--explain")
        prompt = self.world.calls()[0]
        self.assertIn("Author: S <s@example.com>", prompt)
        statement = out.split("Each commit holds", 1)[1].split("\n", 1)[0]
        self.assertIn("author", statement)
        self.assertIn("email", statement)
        self.assertIn("commit message", statement)

    def test_every_part_of_the_attribution_prompt_is_one_the_statement_names(self):
        commit = type("C", (), {"short": "abc1234", "when": "2026-06-02", "subject": "SUBJECTX"})()
        message = type("M", (), {"timestamp": "2026-06-02T02:10:00Z", "text": "TEXTX"})()
        prompt = explain.build_attribution_prompt(commit, "DIFFX", [message])
        left = prompt.replace(explain.ATTRIBUTION_HEAD, "")
        for says, render in explain.ATTRIBUTION_PARTS:
            shown = render(commit, "DIFFX", [message])
            self.assertTrue(shown, says)
            left = left.replace(shown, "")
            self.assertIn(says.format(diff_chars="1,234"), explain.attribution_contents(1234))
        self.assertEqual(left.strip(), "", "the prompt holds something no part accounts for")


class ChoosingAModelHereCoversEverySend(unittest.TestCase):
    def test_the_shipped_settings_refuse_a_cloud_runner_with_no_one_there(self):
        shipped = (REPO / "_config" / "settings.env").read_text(encoding="utf-8")
        set_lines = {line.split("=", 1)[0] for line in shipped.splitlines()
                     if re.match(r"^PT_[A-Z_]+=", line)}
        self.assertIn("PT_UNATTENDED_CLOUD_SENDS", set_lines)
        self.assertIn("PT_UNATTENDED_CLOUD_SENDS=refuse", shipped)

    def test_doctor_checks_every_runner_setting(self):
        world = World()
        self.addCleanup(world.close)
        out = world.run("doctor")
        for name in ("PT_EXPLAIN_COMMAND", "PT_EXPLAIN_MODEL", "PT_LOCAL_RUNNERS",
                     "PT_UNATTENDED_CLOUD_SENDS"):
            self.assertIn(name, out)
        self.assertIn("cloud runner", out)

    def test_every_runner_setting_is_in_the_readme(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for name in ("PT_EXPLAIN_COMMAND", "PT_EXPLAIN_MODEL", "PT_LOCAL_RUNNERS",
                     "PT_UNATTENDED_CLOUD_SENDS"):
            self.assertTrue(name in readme, f"{name} is not in the README")


class NoPromiseSaysLessThanTheCodeDoes(unittest.TestCase):
    def test_no_file_claims_explain_is_the_only_thing_that_sends(self):
        for path in [REPO / "README.md", REPO / "bin" / "paper-trail", *sorted((REPO / "lib").glob("*.py"))]:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertFalse("only part of the tool that sends" in text)
                self.assertFalse("Nothing here needs an API key or a network" in text)


if __name__ == "__main__":
    unittest.main()
