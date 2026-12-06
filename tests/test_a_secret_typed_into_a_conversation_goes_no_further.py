"""A key pasted into a conversation stays in that conversation.

People paste keys into agent sessions all the time: "here is the token, try
again". This tool copies sentences out of those sessions into an index, into
notes, into prompts for a model and into files it writes in someone's
repository. Every one of those copies goes through one function, and these are
its tests: the formats it must catch, and the ordinary sentences it must leave
exactly as they were.
"""

import json
import tempfile
import unittest
from pathlib import Path

from lib import explain, index, notes, transcripts
from lib.redact import MASK, redact

# Made up, in the published shape of each format. None of them is a real key. Each is put together at run time,
# so this file holds no whole key-shaped string: secret scanners (GitHub's, the Bug Hunt's) would otherwise flag a
# test as a leak, and a public repository that sets them off looks like one.
def _k(*parts):
    return "".join(parts)


PLANTED = {
    "anthropic": _k("sk-", "ant-api03-", "Zq8vY2kP4mN7xR1tB6wE9uI3oA5sD0fG"),
    "openai": _k("sk-", "proj-", "4fT9xQ2mZ7vB1nK8wR3yH6jL0pC5dS"),
    "github": _k("ghp", "_", "0123456789abcdefghijABCDEFGHIJklmn"),
    "github fine-grained": _k("github", "_pat_", "11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz"),
    "slack": _k("xox", "b-", "1234567890-0987654321-AbCdEfGhIjKlMnOp"),
    "aws": _k("AK", "IA", "IOSFODNN7EXAMPLE"),
    "jwt": _k("ey", "JhbGciOiJIUzI1NiJ9.", "ey", "JzdWIiOiIxMjM0NTY3ODkwIn0.",
              "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"),
}

PRIVATE_KEY = _k(
    "-----", "BEGIN OPENSSH ", "PRIVATE KEY-----\n",
    "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW\n",
    "-----", "END OPENSSH ", "PRIVATE KEY-----",
)

# Ordinary sentences that use the same words. Changing any of them would quietly
# corrupt the findings this tool exists to show.
ORDINARY = [
    "Please make sure the auth token is refreshed before the deploy, and keep the "
    "password policy in the README.",
    "We decided the secret sauce is the join, not the model.",
    "The risk-free option is to ask before sending anything to a model.",
    "tokens used: 13,202",
    "I told you 3x: find the CLI before you hand me the work.",
    "Decided: the API key is per-project, not per-user.",
    "scope the token to read-only",
    "the session token is JWT-based now",
    "the token was short-lived",
    "set password=true in the form schema",
    "Bearer authentication is what the API wants, so use it.",
]


class TheOneFunction(unittest.TestCase):
    def test_every_published_key_format_is_masked(self):
        for name, key in PLANTED.items():
            with self.subTest(format=name):
                said = f"try again with {key} please"
                cleaned = redact(said)
                self.assertNotIn(key, cleaned)
                self.assertIn(MASK, cleaned)
                self.assertTrue(cleaned.startswith("try again with "))

    def test_a_private_key_block_is_masked_whole(self):
        cleaned = redact(f"here it is:\n{PRIVATE_KEY}\nthanks")
        self.assertNotIn("b3BlbnNzaC1rZXkt", cleaned)
        self.assertIn("thanks", cleaned)

    def test_a_private_key_inside_a_json_string_or_with_headers_is_masked_whole(self):
        body = "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW"
        begin, end = _k("-----", "BEGIN PRIVATE ", "KEY-----"), _k("-----", "END PRIVATE ", "KEY-----")
        in_json = f'{{"private_key": "{begin}\\n{body}\\n{end}\\n", "client_email": "svc@x"}}'
        encrypted = (_k("-----", "BEGIN RSA PRIVATE ", "KEY-----\n") + "Proc-Type: 4,ENCRYPTED\n"
                     "DEK-Info: AES-128-CBC,0123456789ABCDEF0123456789ABCDEF\n\n"
                     + body + "\n" + _k("-----", "END RSA PRIVATE ", "KEY-----"))
        for said in (in_json, f"here:\n{encrypted}\nthanks"):
            with self.subTest(said=said[:40]):
                cleaned = redact(said)
                self.assertNotIn(body, cleaned)
                self.assertNotIn("0123456789ABCDEF", cleaned)
        self.assertIn('"client_email": "svc@x"', redact(in_json))

    def test_prose_that_names_both_ends_of_a_key_block_is_left_alone(self):
        said = ("the file starts with " + _k("-----", "BEGIN PRIVATE ", "KEY-----") + " and ends with "
                + _k("-----", "END PRIVATE ", "KEY-----") + " and nothing else matters here")
        self.assertEqual(redact(said), said)

    def test_a_private_key_cut_off_before_its_end_is_still_masked(self):
        # A quote is trimmed. The END line may not have made it in.
        cleaned = redact(PRIVATE_KEY.split("\n-----END")[0])
        self.assertNotIn("b3BlbnNzaC1rZXkt", cleaned)

    def test_a_bearer_token_in_an_authorization_header_is_masked(self):
        token = _k("q8FzL2mPx9", "TvR4wK")
        for said in [
            f"Authorization: Bearer {token}",
            f'curl https://api.example.com/v1/me -H "Authorization: Bearer {token}"',
            f"curl -H 'Authorization: Bearer {token}' https://api.example.com",
            f'{{"Authorization": "Bearer {token}"}}',
        ]:
            with self.subTest(said=said):
                cleaned = redact(said)
                self.assertNotIn(token, cleaned)
                self.assertIn("Authorization", cleaned)
                self.assertIn(MASK, cleaned)

    def test_the_password_in_a_connection_string_is_masked_and_the_rest_kept(self):
        password = _k("Hunter", "22x")
        cleaned = redact(f"DATABASE_URL=postgres://admin:{password}@db.example.com:5432/app")
        self.assertNotIn(password, cleaned)
        self.assertEqual(cleaned, f"DATABASE_URL=postgres://admin:{MASK}@db.example.com:5432/app")

    def test_a_connection_string_with_no_user_is_masked_too(self):
        password = _k("Hunter", "22x")
        self.assertEqual(redact(f"REDIS_URL=redis://:{password}@cache.example.com:6379/0"),
                         f"REDIS_URL=redis://:{MASK}@cache.example.com:6379/0")

    def test_an_ordinary_word_after_the_word_bearer_is_not_a_token(self):
        said = "Authorization: Bearer followed by the token, as the docs say"
        self.assertEqual(redact(said), said)

    def test_a_web_address_with_a_port_is_not_taken_for_a_connection_string(self):
        said = "open http://localhost:8080/health and https://example.com:443/x@y"
        self.assertEqual(redact(said), said)

    def test_a_private_key_header_quoted_in_code_is_not_a_key(self):
        # No body follows, so nothing is hidden: a diff that names the header
        # must not lose the rest of the prompt.
        said = ('+ if pem.startswith("' + _k("-----", "BEGIN RSA PRIVATE ", "KEY-----") + '"):\n'
                "+     load(pem)\n[2] a candidate message that must survive")
        self.assertEqual(redact(said), said)

    def test_a_value_after_a_word_like_password_is_not_guessed_at(self):
        # Only four formats are recognised, and the README says so. A word
        # like password does not make what follows it a secret.
        for said in [
            "the staging password is Hunter2!x",
            "DB_PASSWORD=correcthorse",
            'passphrase = "correct horse battery staple"',
        ]:
            with self.subTest(said=said):
                self.assertEqual(redact(said), said)

    def test_an_ordinary_sentence_is_left_exactly_as_it_was(self):
        for said in ORDINARY:
            with self.subTest(said=said):
                self.assertEqual(redact(said), said)

    def test_running_it_twice_changes_nothing_more(self):
        once = redact(f"{PLANTED['github']} and postgres://a:hunter22@h/db and Authorization: Bearer abcdefgh12345")
        self.assertEqual(redact(once), once)


def a_session(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "s1.jsonl"
    rows = [
        {"type": "assistant", "timestamp": "2026-08-21T02:59:00Z",
         "message": {"content": [{"type": "text",
                                  "text": f"I used {PLANTED['anthropic']} for the call."}]}},
        {"type": "user", "timestamp": "2026-08-21T03:00:00Z", "message": {"content": text}},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


class EveryCopyGoesThroughIt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.said = (f"I'd rather keep the key {PLANTED['github']} out of the repo, "
                     f"let's go with the vault for it")

    def test_what_a_person_typed_is_cleaned_as_it_is_read(self):
        path = a_session(self.root / "-proj", self.said)
        texts = [m.text for m in transcripts.iter_typed_messages(path, "-proj", 10, 2000)]
        self.assertEqual(len(texts), 1)
        self.assertNotIn(PLANTED["github"], texts[0])

    def test_an_index_written_before_this_existed_is_cleaned_when_saved_and_loaded(self):
        state = self.root / "index.json"
        old = index.Entry(kind="decision", confidence="strong", matched=["x"],
                          quote=self.said, subject=self.said[:90], project="-proj",
                          project_label="proj", session="s1",
                          timestamp="2026-08-21T03:00:00Z", line_number=2)
        state.write_text(json.dumps({"entries": [old.__dict__]}), encoding="utf-8")
        loaded = index.load(state, allowlist=["-proj"], repo_allowlist=[])
        self.assertNotIn(PLANTED["github"], loaded[0].quote)
        index.save(loaded, state, now="2026-08-22T00:00:00")
        self.assertNotIn(PLANTED["github"], state.read_text(encoding="utf-8"))

    def test_a_cached_model_answer_from_before_redaction_existed_is_cleaned_when_loaded_and_saved(self):
        cache = self.root / "explain.json"
        old = explain.Reason(key="-proj:s1:2:decision", what=f"use the key {PLANTED['github']}",
                             why=f"because {PLANTED['slack']} is the vault one",
                             rejected=f"never {PLANTED['aws']}", stated=True, source_hash="h")
        cache.write_text(json.dumps({"reasons": {old.key: old.__dict__}}), encoding="utf-8")
        loaded = explain.load_cache(cache, allowlist=["-proj"])
        shown = " ".join([loaded[old.key].what, loaded[old.key].why, loaded[old.key].rejected])
        for name in ("github", "slack", "aws"):
            self.assertNotIn(PLANTED[name], shown)
        fresh = explain.Reason(key="-proj:s1:5:decision", what=f"keep {PLANTED['openai']} out")
        explain.save_cache({fresh.key: fresh}, cache)
        written = cache.read_text(encoding="utf-8")
        for name in ("github", "slack", "aws", "openai"):
            self.assertNotIn(PLANTED[name], written)

    def test_the_notes_carry_no_key(self):
        state = self.root / "index.json"
        old = index.Entry(kind="decision", confidence="strong", matched=["x"],
                          quote=self.said, subject=self.said[:90], project="-proj",
                          project_label="proj", session="s1",
                          timestamp="2026-08-21T03:00:00Z", line_number=2)
        state.write_text(json.dumps({"entries": [old.__dict__]}), encoding="utf-8")
        written = notes.write_all(index.load(state, allowlist=["-proj"], repo_allowlist=[]),
                                  self.root / "vault", 7, 1)
        for path in written:
            self.assertNotIn(PLANTED["github"], path.read_text(encoding="utf-8"))

    def test_the_conversation_window_sent_to_explain_carries_no_key(self):
        # Both sides: the agent's turn is in the window too.
        path = a_session(self.root / "-proj", self.said)
        rows = explain.window(path, 2, before=3, after=1)
        joined = " ".join(text for _role, text in rows)
        self.assertNotIn(PLANTED["github"], joined)
        self.assertNotIn(PLANTED["anthropic"], joined)


if __name__ == "__main__":
    unittest.main()
