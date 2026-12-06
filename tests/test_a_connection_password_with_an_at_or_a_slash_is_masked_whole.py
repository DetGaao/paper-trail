"""A password in a database address is masked whole, whatever it holds.

Passwords made with `openssl rand -base64` hold slashes, and some hold an @. The
password runs up to the last @ of the address, so no tail of it goes out.
"""

import unittest

from lib.redact import MASK, redact


class AConnectionPasswordIsMaskedWhole(unittest.TestCase):
    def test_a_password_with_an_at_sign(self):
        self.assertEqual(
            redact("DATABASE_URL=postgres://admin:p@ssw0rd@db.example.com:5432/app"),
            f"DATABASE_URL=postgres://admin:{MASK}@db.example.com:5432/app")

    def test_a_password_with_a_slash(self):
        cleaned = redact("postgres://admin:Ab3/xY9+zQ@db.example.com/app")
        self.assertNotIn("Ab3", cleaned)
        self.assertNotIn("xY9", cleaned)
        self.assertIn("@db.example.com/app", cleaned)

    def test_a_user_name_with_an_at_sign(self):
        cleaned = redact("postgresql://admin@srv:Passw0rd@srv.example.com/db")
        self.assertNotIn("Passw0rd", cleaned)

    def test_a_web_address_with_a_port_and_a_path_is_left_alone(self):
        said = "open https://example.com:443/x@y and http://localhost:8080/health"
        self.assertEqual(redact(said), said)

    def test_running_it_twice_changes_nothing_more(self):
        once = redact("postgres://admin:p@ssw0rd@db.example.com/app")
        self.assertEqual(redact(once), once)


if __name__ == "__main__":
    unittest.main()
