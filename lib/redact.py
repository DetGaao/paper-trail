"""Secrets typed into a conversation go no further than the conversation.

People paste keys into agent sessions: "here is the token, try again". This
tool copies sentences out of those sessions into its index, its notes, the
prompts it sends a model, and the lines and commits `fix` writes. Every one of
those copies passes through `redact`, so there is one place to get this right.

Four formats are recognised, and nothing else:

1. **API keys with a published prefix** (`sk-ant-`, `ghp_`, `AKIA`, ...).
2. **A bearer token in an Authorization header**, as in a pasted curl command.
3. **The password in a connection string**, `scheme://user:PASSWORD@host`.
4. **A PEM private key block**, from its BEGIN line to its END line.

Each is recognised by its shape, so a match is a secret, not a guess. Nothing
is guessed from a word: "the token is refreshed", "password=true" and "the API
key is per-project" are decisions about secrets, and rewriting them would
quietly corrupt the findings this tool exists to show. The price is that a
password typed after the word "password" is not caught. The README says so.
"""

from __future__ import annotations

import re

MASK = "[redacted]"

KEY_FORMATS = re.compile(
    "|".join(
        [
            r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}",          # Anthropic, OpenAI
            r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}",    # Stripe secret and restricted
            r"\bgh[pousr]_[A-Za-z0-9]{20,}",              # GitHub tokens
            r"\bgithub_pat_[A-Za-z0-9_]{20,}",            # GitHub fine-grained tokens
            r"\bxox[abposr]-[A-Za-z0-9-]{10,}",           # Slack
            r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",             # AWS access key ids
            r"\bAIza[0-9A-Za-z_-]{35}",                   # Google API keys
            r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*",  # JWTs
        ]
    )
)

_TOKEN = r"[A-Za-z0-9._~+/=-]"

# The header name stays, so a sentence about a request still reads as one. A word
# after "Bearer" is not a token: it takes a digit or one of + / =, or sixteen
# characters of base64 or hex without a hyphen.
BEARER = re.compile(
    r"(?P<head>Authorization[\"']?\s*[:=]\s*[\"']?Bearer\s+)"
    rf"(?:(?={_TOKEN}*[0-9+/=]){_TOKEN}{{8,}}|[A-Za-z0-9._~+/=]{{16,}})",
    re.IGNORECASE,
)

# `scheme://user:PASSWORD@host`, and `redis://:PASSWORD@host` with no user. The
# password runs up to the LAST @ in the address, so one that holds an @ or a slash
# is masked whole. A user name may hold an @ too. A web address with a port and a
# path (`https://example.com:443/x@y`) reads like user:password up to here, so a
# "password" that is a port followed by a slash is left alone.
_URL_CHARS = r"[^\s\"'`<>]"
CONNECTION_PASSWORD = re.compile(
    rf"(?P<head>\b[A-Za-z][A-Za-z0-9+.-]*://[^\s:/\"'`<>]*:)(?P<password>{_URL_CHARS}+)"
    rf"(?=@[^\s@\"'`<>]+)"
)


def _connection_password(match: re.Match) -> str:
    if re.match(r"\d{1,5}/", match.group("password")):
        return match.group(0)
    return match.group("head") + MASK


# A block is its BEGIN line, a body, and its END line. Between them only what a
# key block holds: base64, the colon-and-comma header lines of an old encrypted
# key, whitespace, and a literal backslash-n, as in a key pasted inside JSON. The
# header quoted in a line of code (a `startswith(...)` naming the BEGIN line)
# has a quote or a bracket after it, so it hides nothing, and neither does prose
# that names both ends. A block cut off before its END line, as a trimmed quote
# is, loses its body lines and no more. The longest key block is a few thousand
# characters, so the search for the END line is capped, and a thousand BEGIN lines
# in one prompt cannot make it slow.
_BLOCK = r"[A-Za-z0-9+/=:,\s\\-]"
PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    rf"(?:(?={_BLOCK}{{0,12000}}?[A-Za-z0-9+/=]{{16,}}){_BLOCK}{{0,12000}}?-----END [A-Z0-9 ]*PRIVATE KEY-----"
    r"|(?:(?:\s|\\n)*[A-Za-z0-9+/=]{16,})+)"
)


def redact(text: str) -> str:
    """The text with every secret in the four recognised formats replaced by `[redacted]`."""
    if not text:
        return text
    text = PRIVATE_KEY.sub(MASK, text)
    text = KEY_FORMATS.sub(MASK, text)
    text = BEARER.sub(lambda m: m.group("head") + MASK, text)
    return CONNECTION_PASSWORD.sub(_connection_password, text)
