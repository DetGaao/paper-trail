"""Settings must be stated, not guessed.

The failure this prevents: a threshold quietly defaults, the run finds less than
it should, and the output looks like a clean bill of health rather than a
misconfiguration. A tool that stops and names the missing line cannot do that.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.config import Settings, SettingNotStated  # noqa: E402


class ASettingThatChangesResultsRefusesToDefault(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.empty = Path(self.tmp.name) / "empty.env"
        self.empty.write_text("# nothing here\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_importing_settings_is_always_safe(self):
        Settings(settings_file=self.empty, environ={})  # must not raise

    def test_using_an_unstated_setting_raises(self):
        settings = Settings(settings_file=self.empty, environ={})
        with self.assertRaises(SettingNotStated):
            settings.stale_after_days

    def test_the_error_names_the_setting_and_where_to_put_it(self):
        settings = Settings(settings_file=self.empty, environ={})
        with self.assertRaises(SettingNotStated) as caught:
            settings.followup_terms
        message = str(caught.exception)
        self.assertIn("PT_FOLLOWUP_TERMS", message)
        self.assertIn("Fix:", message)

    def test_a_value_in_the_file_is_used(self):
        path = Path(self.tmp.name) / "some.env"
        path.write_text("PT_STALE_AFTER_DAYS=14\n", encoding="utf-8")
        settings = Settings(settings_file=path, environ={})
        self.assertEqual(settings.stale_after_days, 14)

    def test_the_environment_beats_the_file(self):
        path = Path(self.tmp.name) / "some.env"
        path.write_text("PT_STALE_AFTER_DAYS=14\n", encoding="utf-8")
        settings = Settings(settings_file=path, environ={"PT_STALE_AFTER_DAYS": "3"})
        self.assertEqual(settings.stale_after_days, 3)

    def test_an_empty_environment_value_does_not_count_as_stated(self):
        path = Path(self.tmp.name) / "some.env"
        path.write_text("PT_STALE_AFTER_DAYS=14\n", encoding="utf-8")
        settings = Settings(settings_file=path, environ={"PT_STALE_AFTER_DAYS": ""})
        self.assertEqual(settings.stale_after_days, 14)

    def test_a_value_that_is_not_a_number_is_refused_rather_than_coerced(self):
        path = Path(self.tmp.name) / "some.env"
        path.write_text("PT_STALE_AFTER_DAYS=soon\n", encoding="utf-8")
        settings = Settings(settings_file=path, environ={})
        with self.assertRaises(SettingNotStated):
            settings.stale_after_days

    def test_a_value_that_only_ends_in_a_quote_keeps_it(self):
        # A runner whose last argument is quoted. Stripping each end on its
        # own took the closing quote and left a command that cannot be split.
        path = Path(self.tmp.name) / "some.env"
        path.write_text('PT_EXPLAIN_COMMAND=llm -m {model} "Answer this: {prompt}"\n'
                        'PT_EXPLAIN_MODEL="claude-sonnet-5"\n', encoding="utf-8")
        settings = Settings(settings_file=path, environ={"PT_LOCAL_RUNNERS": "ollama"})
        runner = settings.runner("explain")
        self.assertEqual(runner.command, 'llm -m {model} "Answer this: {prompt}"')
        self.assertEqual(runner.model, "claude-sonnet-5", "a matching pair is still removed")


if __name__ == "__main__":
    unittest.main()
