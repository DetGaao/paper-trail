"""What the tests use in place of a real runner and a person at the terminal.

No test sends anything anywhere. A runner here is a local fake, and the gate is
the real one, told nobody is at the terminal: a local runner goes through, which
is the rule being relied on, not a shortcut around it.
"""

from lib import consent


def runner(command: str = "fake-model", model: str = "m", local: bool = True) -> consent.Runner:
    return consent.Runner(command=command, model=model, local=local, setting="TEST")


def permit(outgoing: consent.Outgoing) -> consent.Permission:
    return consent.gate(outgoing, at_terminal=False, unattended_cloud=False, say=lambda *_: None)


def granted(command: str, prompts: list, model: str = "m") -> consent.Permission:
    """A permission for exactly these prompts, through the real gate."""
    return permit(consent.Outgoing(purpose="test", runner=runner(command, model), prompts=prompts,
                                   projects=["p"], items=len(prompts), unit="item",
                                   contents="a test."))


# --- a whole machine of its own, for running the real command ---------------

import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
COMMAND = [sys.executable, str(REPO / "bin" / "paper-trail")]

# A model that runs here and answers every kind of question this tool asks.
# Each call is written to a log, so a test can tell whether anything was sent;
# PT_FAKE_FAIL_ON_CALL makes that numbered call exit 1, after answering nothing.
FAKE_MODEL = '''\
import json, os, sys
prompt = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
log = os.environ["PT_FAKE_LOG"]
calls = sum(1 for _ in open(log)) + 1 if os.path.exists(log) else 1
with open(log, "a") as out:
    out.write(json.dumps(prompt) + "\\n")
if str(calls) == os.environ.get("PT_FAKE_FAIL_ON_CALL"):
    sys.exit(1)
count = prompt.count("=== ITEM ")
if "Three rungs" in prompt:
    print(json.dumps([{"n": n, "rung": 2, "line": "Find the tool yourself before asking.",
                       "because": "no rule covered it", "existing": ""}
                      for n in range(1, count + 1)]))
elif "=== THE COMMIT ===" in prompt:
    print(json.dumps({"chose": 1, "why": "the message names the change", "confidence": "high"}))
else:
    print(json.dumps([{"n": n, "what": "chose sqlite", "why": "one file beats a server",
                       "stated": True} for n in range(1, count + 1)]))
'''

def without_pt_settings(**own) -> dict:
    """The environment a test world runs in: this shell's, minus every PT_ variable,
    plus the test's own. Settings let the environment beat the file, so one left in
    would override the world's settings.env."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PT_")}
    env.update(own)
    return env


SAID_AT = "2026-06-02T02:10:00Z"
COMMITTED_AT = "2026-06-02T09:25:00+07:00"   # the same day, git's local clock


def user(text, when=SAID_AT, cwd=""):
    return {"type": "user", "cwd": cwd, "timestamp": when, "message": {"content": text}}


def agent(text, when=SAID_AT):
    return {"type": "assistant", "timestamp": when,
            "message": {"content": [{"type": "text", "text": text}]}}


class World:
    """Transcripts, a repository, config and state, all in one temporary folder.

    The explain runner is the fake model above. It runs on this machine, but the
    settings do not say so (PT_LOCAL_RUNNERS=ollama), so the tool treats it as a
    cloud runner: the strict case, which is the one that has to hold.
    """

    def __init__(self, rows=None, overrides=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.repo = self.home / "work" / "invoice-app"
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        (self.repo / "store.py").write_text("import sqlite3\n", encoding="utf-8")
        (self.repo / "CLAUDE.md").write_text("# invoice-app\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Keep it in one file: sqlite instead of postgres",
                 date=COMMITTED_AT)

        self.folder = re.sub(r"[^A-Za-z0-9-]", "-", str(self.repo))
        self.transcripts = self.home / "transcripts"
        self.session = self.transcripts / self.folder / "s1.jsonl"
        self.session.parent.mkdir(parents=True)
        self.write_session(rows if rows is not None else [
            user("We need a datastore for the invoice records", cwd=str(self.repo)),
            agent("Postgres means running a server. SQLite is one file on disk."),
            user("I'd rather use sqlite here, one file beats running a server for this",
                 cwd=str(self.repo)),
            user("I told you to find the CLI yourself before handing me the work",
                 cwd=str(self.repo)),
        ])

        tools = self.home / "tools"
        tools.mkdir()
        (tools / "model.py").write_text(FAKE_MODEL, encoding="utf-8")
        self.log = self.home / "calls.jsonl"
        self.config = self.home / "config"
        self.config.mkdir()
        settings = {
            "PT_EXPLAIN_COMMAND": f"{sys.executable} {tools / 'model.py'} {{prompt}}",
            "PT_EXPLAIN_MODEL": "fake",
            "PT_LOCAL_RUNNERS": "ollama",
            "PT_UNATTENDED_CLOUD_SENDS": "refuse",
            "PT_GLOBAL_RULES": str(self.home / "no-global-rules.md"),
        }
        settings.update(overrides or {})
        self.write_settings(settings)
        (self.config / "projects.txt").write_text(self.folder + "\n", encoding="utf-8")
        resolved = self.git("rev-parse", "--show-toplevel")
        (self.config / "repos.txt").write_text(f"{self.repo}\n{resolved}\n", encoding="utf-8")
        self.state = self.home / "state"
        self.env = without_pt_settings(**{
            "PT_CONFIG_DIR": str(self.config),
            "PT_STATE_DIR": str(self.state),
            "PT_TRANSCRIPTS_ROOT": str(self.transcripts),
            "PT_CODEX_ROOT": str(self.home / "codex"),
            "PT_FAKE_LOG": str(self.log),
        })

    def write_settings(self, values: dict) -> None:
        shipped = (REPO / "_config" / "settings.env").read_text(encoding="utf-8")
        lines = [line for line in shipped.splitlines() if line.split("=", 1)[0] not in values]
        lines += [f"{key}={value}" for key, value in values.items() if value is not None]
        (self.config / "settings.env").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def write_session(self, rows, path=None) -> None:
        path = path or self.session
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def git(self, *args, date=None):
        env = dict(os.environ, GIT_AUTHOR_NAME="S", GIT_AUTHOR_EMAIL="s@example.com",
                   GIT_COMMITTER_NAME="S", GIT_COMMITTER_EMAIL="s@example.com")
        if date:
            env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        return subprocess.run(["git", "-C", str(self.repo), *args], env=env,
                              capture_output=True, text=True).stdout.strip()

    def run(self, *args, **env):
        done = subprocess.run(COMMAND + list(args), env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL)
        return done.stdout + done.stderr

    def calls(self) -> list:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def close(self):
        self.tmp.cleanup()
