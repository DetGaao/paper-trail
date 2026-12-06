"""Settings that refuse to guess.

Every number that can change which findings appear must be stated. Nothing
defaults. A tool that stops and names the setting it needs beats a tool that
quietly picks one for you, because a silently-defaulted threshold is invisible
in the output and shows up as "the search found nothing" months later.

The same mechanism as a dials file that refuses to guess, for the same reason.

Values are read from, in order:
  1. the process environment
  2. `_config/settings.env` at the repo root

Importing a Setting is always safe. Using one without a value raises and tells
you exactly which line to add.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import consent
from .places import config_dir


def _settings_file() -> Path:
    return config_dir() / "settings.env"


class SettingNotStated(RuntimeError):
    """Raised when a setting that changes results has no stated value."""


def _load_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = _unquoted(value.strip())
    return values


def _unquoted(value: str) -> str:
    """A value wrapped in one matching pair of quotes, without them.

    Only a matching pair. A command that ends in a quoted argument, such as
    `llm -m {model} "Answer this: {prompt}"`, keeps its closing quote; stripping
    each end on its own left it unbalanced and the runner could not be split.
    """
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


class Settings:
    """Reads settings once, then refuses to invent any it was not given."""

    def __init__(self, settings_file: Path | None = None, environ: dict | None = None):
        self._file_values = _load_file(settings_file or _settings_file())
        self._environ = os.environ if environ is None else environ

    def _raw(self, name: str) -> str | None:
        if name in self._environ and self._environ[name] != "":
            return self._environ[name]
        return self._file_values.get(name)

    def _require(self, name: str, why: str) -> str:
        value = self._raw(name)
        if value is None or value == "":
            raise SettingNotStated(
                f"{name} has no value, and it changes what you see.\n"
                f"  What it controls: {why}\n"
                f"  Fix: add `{name}=<value>` to {_settings_file()}, "
                f"or set it for one run: {name}=<value> paper-trail ..."
            )
        return value

    def integer(self, name: str, why: str) -> int:
        value = self._require(name, why)
        try:
            return int(value)
        except ValueError as exc:
            raise SettingNotStated(
                f"{name} is set to {value!r}, which is not a whole number."
            ) from exc

    def text(self, name: str, why: str) -> str:
        return self._require(name, why)

    # --- the settings this tool actually uses -------------------------------

    @property
    def stale_after_days(self) -> int:
        return self.integer(
            "PT_STALE_AFTER_DAYS",
            "how many days an unfinished item waits before it is called stale",
        )

    @property
    def context_chars(self) -> int:
        return self.integer(
            "PT_CONTEXT_CHARS",
            "how much of the original message is quoted in a finding",
        )

    @property
    def min_message_chars(self) -> int:
        return self.integer(
            "PT_MIN_MESSAGE_CHARS",
            "the shortest message that can hold a finding; below this it is noise",
        )

    @property
    def max_message_chars(self) -> int:
        return self.integer(
            "PT_MAX_MESSAGE_CHARS",
            "the longest message treated as something you typed; above this it is a "
            "pasted document, not a decision",
        )

    @property
    def followup_terms(self) -> int:
        return self.integer(
            "PT_FOLLOWUP_TERMS",
            "how many distinctive words a later message must share before it "
            "counts as having picked an unfinished item back up",
        )

    @property
    def rare_term_max_messages(self) -> int:
        return self.integer(
            "PT_RARE_TERM_MAX_MESSAGES",
            "how many messages a word may appear in and still count as rare "
            "enough that seeing it again means the same subject came back",
        )

    @property
    def join_lookback_minutes(self) -> int:
        return self.integer(
            "PT_JOIN_LOOKBACK_MINUTES",
            "how long after something was said a commit may still be called its "
            "result",
        )

    @property
    def commit_grace_minutes(self) -> int:
        return self.integer(
            "PT_COMMIT_GRACE_MINUTES",
            "how long after the last line of a session a commit still belongs "
            "to that session",
        )

    @property
    def codex_root(self) -> Path:
        return Path(
            self.text(
                "PT_CODEX_ROOT",
                "the folder holding Codex's own session files, if you use Codex",
            )
        ).expanduser()

    @property
    def why_candidates(self) -> int:
        return self.integer(
            "PT_WHY_CANDIDATES",
            "how many typed messages are offered when asking which one caused a commit",
        )

    @property
    def diff_chars(self) -> int:
        return self.integer(
            "PT_DIFF_CHARS", "how much of a commit's diff the model may read"
        )

    @property
    def explain_batch(self) -> int:
        return self.integer(
            "PT_EXPLAIN_BATCH", "how many decisions go into one request"
        )

    @property
    def explain_before(self) -> int:
        return self.integer(
            "PT_EXPLAIN_BEFORE",
            "how many turns before a decision the model may read",
        )

    @property
    def explain_after(self) -> int:
        return self.integer(
            "PT_EXPLAIN_AFTER",
            "how many turns after a decision the model may read",
        )

    # --- sending text to a model -----------------------------------------------

    # Which setting holds each runner's command and model, and whose pair it
    # uses when its own is not set. A runner that names a fallback uses the
    # explain runner until its own is stated, so choosing a model on this machine
    # for `explain` covers every send unless a second runner is named on purpose.
    RUNNERS = {
        "explain": ("PT_EXPLAIN_COMMAND", "PT_EXPLAIN_MODEL", ""),
    }

    def runner(self, which: str) -> "consent.Runner":
        """The runner for one kind of send: its command, model, and where it runs."""
        command_name, model_name, falls_back_to = self.RUNNERS[which]
        if falls_back_to and not self.stated(command_name):
            return self.runner(falls_back_to)
        command = self.text(
            command_name,
            "the command that sends text to a model; `{model}` and `{prompt}` are filled in",
        )
        model = self.text(model_name, f"which model {command_name} asks")
        return consent.Runner(
            command=command,
            model=model,
            local=consent.is_local(command, model, self.local_runners),
            setting=command_name,
        )

    def stated(self, name: str) -> bool:
        """Is this setting given a value anywhere? For settings that may be left out."""
        return bool(self._raw(name))

    @property
    def local_runners(self) -> list[str]:
        value = self.text(
            "PT_LOCAL_RUNNERS",
            "the programs that run a model on this machine; any runner whose program "
            "is not named here is treated as sending text off the machine",
        )
        return [part for part in value.replace(",", " ").split() if part]

    @property
    def unattended_cloud_sends(self) -> bool:
        value = self.text(
            "PT_UNATTENDED_CLOUD_SENDS",
            "whether a cloud runner may be sent text when no one is at the terminal "
            "to say yes (allow or refuse)",
        ).strip().lower()
        if value not in ("allow", "refuse"):
            raise SettingNotStated(
                f"PT_UNATTENDED_CLOUD_SENDS is set to {value!r}, which is neither "
                "`allow` nor `refuse`."
            )
        return value == "allow"

    @property
    def transcripts_root(self) -> Path:
        return Path(
            self.text(
                "PT_TRANSCRIPTS_ROOT",
                "the folder holding the agent session files to read",
            )
        ).expanduser()
