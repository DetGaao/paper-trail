"""A test world runs on its own settings, never on the ones in the shell it was started from.

Settings let the environment beat the file. A developer with PT_EXPLAIN_COMMAND
exported would otherwise run the real cloud runner on fixture prompts from a suite
that says it never calls a model, or lose the strict cloud case the consent tests
need by exporting PT_LOCAL_RUNNERS.
"""

import os
import unittest
from unittest import mock

from tests.helpers import World, without_pt_settings

# A program that does not exist, so that even when this suite fails it sends nothing.
OUTER = {
    "PT_EXPLAIN_COMMAND": "no-such-model-program {prompt}",
    "PT_LOCAL_RUNNERS": "no-such-model-program",
    "PT_UNATTENDED_CLOUD_SENDS": "allow",
}


class ATestWorldStartsFromNoSettingsButItsOwn(unittest.TestCase):
    def test_nothing_from_the_outer_environment_reaches_a_test_world(self):
        with mock.patch.dict(os.environ, OUTER):
            world = World()
            self.addCleanup(world.close)
            for name in OUTER:
                self.assertNotIn(name, world.env)
            self.assertIn("PT_CONFIG_DIR", world.env)

    def test_the_explain_runner_is_the_worlds_own_fake_not_the_outer_one(self):
        with mock.patch.dict(os.environ, OUTER):
            world = World()
            self.addCleanup(world.close)
            world.run("scan", "--quiet")
            out = world.run("explain", "--quiet")
        self.assertIn("a cloud runner", out)
        self.assertIn("Nothing was sent", out)
        self.assertEqual(world.calls(), [])

    def test_the_helper_keeps_everything_that_is_not_a_paper_trail_setting(self):
        with mock.patch.dict(os.environ, {"PT_X": "1", "HOME": "/h"}):
            env = without_pt_settings(PT_Y="2")
        self.assertNotIn("PT_X", env)
        self.assertEqual((env["PT_Y"], env["HOME"]), ("2", "/h"))


if __name__ == "__main__":
    unittest.main()
