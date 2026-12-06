"""The shipped runners take the prompt on standard input, not as an argument.

An argument is visible to every other user of the machine in `ps` and
`/proc/<pid>/cmdline` for as long as the call runs, and one argument is limited
to 128 KB on Linux, which a batch of long messages in a three-byte language can
pass. Standard input has neither problem.
"""

import re
import sys
import unittest

from lib import consent, explain
from tests.helpers import REPO, World

SETTINGS = (REPO / "_config" / "settings.env").read_text(encoding="utf-8")
# The line that is set, and the commented examples a person copies from.
COMMANDS = re.findall(r"^#? *(?:#\s+)?PT_EXPLAIN_COMMAND=(.*)$", SETTINGS, re.MULTILINE)


class TheShippedRunners(unittest.TestCase):
    def test_every_shipped_template_and_example_sends_the_prompt_on_standard_input(self):
        self.assertGreaterEqual(len(COMMANDS), 4)
        for template in COMMANDS:
            with self.subTest(template=template):
                argv, wants_stdin = explain.build_command(template, "SECRET-PROMPT", "m")
                self.assertTrue(all("SECRET-PROMPT" not in part for part in argv))
                self.assertTrue(wants_stdin)

    def test_the_cloud_ones_are_still_called_cloud(self):
        for template in COMMANDS:
            if template.split()[0] in ("claude", "codex"):
                with self.subTest(template=template):
                    self.assertFalse(consent.is_local(template, "m", ["ollama"], environ={}))

    def test_a_runner_given_the_prompt_on_standard_input_gets_all_of_it(self):
        world = World(overrides={"PT_UNATTENDED_CLOUD_SENDS": "allow"})
        self.addCleanup(world.close)
        model = world.home / "tools" / "model.py"
        world.write_settings({
            "PT_EXPLAIN_COMMAND": f"{sys.executable} {model}", "PT_EXPLAIN_MODEL": "fake",
            "PT_UNATTENDED_CLOUD_SENDS": "allow", "PT_LOCAL_RUNNERS": "ollama",
            "PT_GLOBAL_RULES": str(world.home / "no-global-rules.md")})
        world.run("scan", "--quiet")
        out = world.run("explain", "--quiet")
        self.assertEqual(len(world.calls()), 1, out)
        self.assertIn("=== ITEM 1 ===", world.calls()[0])


if __name__ == "__main__":
    unittest.main()
