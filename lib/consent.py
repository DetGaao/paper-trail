"""Nothing goes to a model without the person's say-so.

Three commands send text to a model runner: `explain`, `why --explain` and
`fix` (sorting a repeat, and building a mechanism). Each of them builds every
prompt it will send first, hands them here, and gets back a `Permission` that
names exactly those prompts. `explain.run_model`, the only door out, refuses
anything a permission does not name. So a send cannot skip the statement, and
the statement cannot under-count what is sent.

Before every send the gate states what leaves: how many extracts, how many
characters, from which projects, to which runner, and whether that runner runs
on this machine or somewhere else. Then:

- **A person at the terminal is asked**, y/N, and anything but yes sends
  nothing.
- **With no one there** (`--quiet`, a schedule, a pipe), a
  local runner goes ahead, because nothing leaves the machine. A cloud runner
  is refused unless `PT_UNATTENDED_CLOUD_SENDS=allow` says otherwise.

A runner is local only when its program is named in `PT_LOCAL_RUNNERS`.
Everything else is treated as cloud, so a runner nobody thought about is asked
about rather than trusted.
"""

from __future__ import annotations

import hashlib
import os
import shlex
from dataclasses import dataclass

from .redact import redact


class NotSent(RuntimeError):
    """Raised when the gate said no. Nothing left the machine."""


def program_of(command: str) -> str:
    """The program a runner template starts, as it is written."""
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()
    return parts[0] if parts else ""


def resolved_command(command: str, model: str) -> list[str]:
    """The runner's template split into arguments, with `{model}` filled in.

    `{prompt}` is left as it is: it never decides where the text goes. This is
    the shape of the command that runs, which is what the local-or-cloud
    decision has to read, and `explain.build_command` starts from the same list.
    """
    return [part.replace("{model}", model) for part in shlex.split(command)]


def _is_this_machine(host: str) -> bool:
    """Does an OLLAMA_HOST value name this machine? Empty means ollama's own default."""
    host = host.strip().lower()
    if "://" in host:
        scheme, host = host.split("://", 1)
        if scheme == "unix":
            return True
    host = host.split("/", 1)[0]
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host in ("", "localhost", "::1", "0.0.0.0") or host.startswith("127.")


def is_local(command: str, model: str, local_programs: list[str],
             environ: dict | None = None) -> bool:
    """Does this runner keep everything on this machine?

    Judged from the command that will run, not from the settings that fed it:
    its program must be one named as local, and nothing in its arguments may
    name a hosted model (ollama's `-cloud` models run on ollama's servers). The
    model setting counts only where the template puts it in with `{model}`. An
    ollama pointed at another machine by OLLAMA_HOST is not local either. A
    command that cannot be split is not local; `run_model` will refuse it anyway.
    """
    try:
        argv = resolved_command(command, model)
    except ValueError:
        return False
    if not argv:
        return False
    program = os.path.basename(argv[0])
    if program not in {os.path.basename(p) for p in local_programs}:
        return False
    if any("cloud" in argument.lower() for argument in argv[1:]):
        return False
    host = (os.environ if environ is None else environ).get("OLLAMA_HOST", "")
    return program != "ollama" or _is_this_machine(host)


@dataclass(frozen=True)
class Runner:
    """One configured way of asking a model, and where it runs."""

    command: str
    model: str
    local: bool
    setting: str = ""       # the setting the command came from

    @property
    def program(self) -> str:
        return program_of(self.command) or "?"

    @property
    def where(self) -> str:
        if self.local:
            return "a local runner (PT_LOCAL_RUNNERS): nothing leaves this machine"
        return "a cloud runner: this text leaves this machine"


def _digest(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


@dataclass
class Outgoing:
    """Everything one command is about to send, described before it goes."""

    purpose: str            # "explain", "why --explain", "fix, sorting", "fix, building"
    runner: Runner
    prompts: list[str]
    projects: list[str]
    items: int              # how many extracts, commits or repeats the prompts carry
    unit: str               # what one item is called: "extract", "commit", ...
    contents: str           # one sentence: what each item holds

    def __post_init__(self):
        # Redacted here, so the statement counts what actually leaves.
        self.prompts = [redact(p) for p in self.prompts]

    @property
    def characters(self) -> int:
        return sum(len(p) for p in self.prompts)

    def statement(self) -> str:
        projects = sorted(set(self.projects))
        shown = ", ".join(projects[:6]) + (f" +{len(projects) - 6} more" if len(projects) > 6 else "")
        plural = "" if self.items == 1 else "s"
        return (
            f"\n  {self.purpose}: about to send {self.items} {self.unit}{plural} "
            f"({self.characters:,} characters, in {len(self.prompts)} request"
            f"{'' if len(self.prompts) == 1 else 's'}) from {len(projects)} "
            f"project{'' if len(projects) == 1 else 's'} to `{self.runner.program}` "
            f"({self.runner.model}).\n"
            f"    projects: {shown or '(none named)'}\n"
            f"    `{self.runner.program}` is {self.runner.where}.\n"
            f"    Each {self.unit} holds {self.contents}\n"
            f"    Known API keys, bearer tokens, connection-string passwords and private keys are replaced with [redacted] first.\n"
        )


@dataclass(frozen=True)
class Permission:
    """Leave to send exactly these prompts to exactly this runner."""

    runner: Runner
    digests: frozenset

    def covers(self, prompt: str) -> bool:
        return _digest(prompt) in self.digests


def gate(outgoing: Outgoing, at_terminal: bool, unattended_cloud: bool,
         ask=input, say=print) -> Permission:
    """State what leaves, then ask, or refuse, or let a local runner through."""
    if not outgoing.prompts:
        return Permission(outgoing.runner, frozenset())
    say(outgoing.statement())
    if at_terminal:
        try:
            answer = ask("  Send it? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            raise NotSent("Nothing was sent.")
    elif not outgoing.runner.local and not unattended_cloud:
        raise NotSent(
            f"Nothing was sent. No one is at the terminal to say yes, and "
            f"`{outgoing.runner.program}` is a cloud runner.\n"
            "  Run it again in a terminal to be asked, point the runner at a model on\n"
            "  this machine (and name its program in PT_LOCAL_RUNNERS), or set\n"
            "  PT_UNATTENDED_CLOUD_SENDS=allow to let it go ahead with no one there."
        )
    return Permission(outgoing.runner, frozenset(_digest(p) for p in outgoing.prompts))
