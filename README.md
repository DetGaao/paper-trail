# Paper Trail

Pulls the decisions back out of your agent transcripts.

Every conversation you have with a coding agent is saved to disk and never read
again. Buried in there is what you chose, what you turned down, the reason why,
and every single thing you said you would come back to and did not.

It reads **Claude Code and Codex**, and treats a project worked on with both as
one project.

Paper Trail reads those files and answers two questions.

**Why is this file like this?**

```sh
$ paper-trail why lib/notes.py

  abc3288  2026-08-21  The index page and the loops page now count the same thing
          changed lib/notes.py, alongside 1 other file
          said 2 min earlier · toolbox
          "Let me look at the file in more detail, but curious how you interprete the file?"
```

**And what have I been deciding?** Three notes, in your own vault:

| Note | What is in it |
|---|---|
| **Open loops** | Things you put off, that nothing since has picked up |
| **Standing rules** | Instructions you gave that were meant to hold, and the ones you had to give twice |
| **Decisions** | Explicit choices, newest first, each with the reason and the commits that followed |

Python 3.9 and the standard library. No API key, no account, no dependencies,
nothing to install but a symlink. It works on the Python macOS already ships.

**Reading, sorting and joining your transcripts happens entirely on your machine.** Two optional commands are different, and they are the only ones: `explain` and `why --explain` send text to a model runner you choose.
Before each send the tool says what is about to leave and asks you; with no one
at the terminal it refuses to send to a cloud runner at all. One runner below
keeps everything on your own machine. The details are in
[What leaves your machine](#what-leaves-your-machine). Everything else works
whether or not you ever use them.

Tested on macOS and Linux. Windows is not tested and `install.sh` is a POSIX
shell script; the Python underneath has POSIX path assumptions in about seven
places, so treat it as unsupported rather than broken.

## Get it going

```sh
git clone https://github.com/DetGaao/paper-trail && cd paper-trail
./install.sh          # one symlink into ~/.local/bin

paper-trail setup     # find what is on this machine — reads no messages
paper-trail scan      # read only what you allowed
paper-trail           # what it found, and what to type next
```

`setup` writes two lists of what is on your disk with **everything switched
off**. You open them and delete the `# ` in front of whatever Paper Trail may
read. That is the one deliberate step in this tool, and it is deliberate: these
are every conversation you have ever had with an agent, and some of them are
about things that are nobody else's business.

## Run it

```sh
paper-trail                     # what it found, and what to type next
```

That is the only command worth remembering. It prints what it has on you and the
command for each thing. The rest, in the order you would meet them:

```sh
paper-trail setup               # first run: find what is on this machine
paper-trail projects            # what is on disk, and what is allowed
paper-trail scan                # read the allowed sessions, build the index
paper-trail why <file>          # the conversation that decided this file
paper-trail loops               # what you dropped, oldest first
paper-trail rules               # the rules you had to give more than once
paper-trail explain             # recover WHY the decisions were made
paper-trail notes               # write the notes into a folder
paper-trail doctor              # check settings before blaming the data
```

`loops` and `rules` take `--new` to show only what arrived since the last scan.


`notes` writes to `output/vault/` by default. Point it at an Obsidian vault when
you have read what it produces:

```sh
paper-trail notes --out "/path/to/vault/Paper Trail"
```

It writes four notes, and it replaces only notes it wrote itself. If the folder
already holds a `Decisions.md` (or one of the other three names) that Paper
Trail did not write, nothing is written and it tells you which file is in the
way.

**What it found stays found.** Claude Code deletes old session files, after 30
days unless you change `cleanupPeriodDays`. A scan keeps the findings it made
before, marked "transcript deleted since", instead of losing every loop older
than a month. Taking a project out of `projects.txt` still removes its findings
at the next scan.

## Nothing is read unless you say so

There are two lists, and they answer different questions. `_config/projects.txt`
says which **conversations** may be read. `_config/repos.txt` says which **code**
may be opened with git and named in an answer. Both are default deny, and a path
outside them never enters the index at all.

`_config/projects.txt` lists the projects Paper Trail may open. **A project not
named there is never touched.** Not read, not counted, not mentioned in a note.

This is deliberately not a blocklist. A blocklist makes everything readable and
relies on you remembering to carve things out, so a new private project leaks
the moment it appears. Here, forgetting fails closed.

`paper-trail projects` lists what exists by counting files in directories.
It does not open them, so you can decide what to allow before anything is read. (Codex files its sessions by date, so for those it reads the first lines of each file to learn which directory it ran in, and nothing else.)

Taking a project back out works at once, not at the next scan: its findings, cached explanations and sessions stop being shown or sent the moment its line is gone. Its paid-for explanations are kept on disk, hidden, so allowing it again does not mean paying twice. Notes already written into a folder are files on your disk: run `notes` again to rewrite them without it.

## What leaves your machine

Only `explain` and `why --explain` send anything, and only to the runner you set. What each one sends:

| Command | What it sends |
|---|---|
| `explain` | For each decision: the project's name and the date, the sentence spotted, the subjects and file names of the commits that followed it, and the conversation around it, both sides of it, including the agent's replies, which the notes never show |
| `why --explain` | For each commit: its short id, date and subject, what `git show` prints for it (the author's name and email, the full commit message with any Co-authored-by lines, the changed files, and the diff, up to `PT_DIFF_CHARS` characters of source code), and the messages you typed before it |

**Every send is stated and asked about.** Before anything goes, the command
prints how many extracts and characters, from which projects, to which runner,
and whether that runner is local or cloud. At a terminal it then asks
`Send it? [y/N]`, and anything but yes sends nothing. With no one at the
terminal (`--quiet`, a scheduled job, a pipe or an agent running
it) a local runner goes ahead, because nothing leaves the machine, and a cloud
runner is refused unless you set `PT_UNATTENDED_CLOUD_SENDS=allow`.

**Four formats of secret are redacted first, and nothing else is.** Before anything is stored in the index, written to a note or sent to a model, these are replaced with `[redacted]`:

1. API keys with a published prefix: `sk-…`, `sk-ant-…`, `sk_live_…`, `ghp_…`,
   `github_pat_…`, `xox…`, `AKIA…`, `AIza…` and JWTs.
2. A bearer token in an `Authorization: Bearer …` header, as in a pasted curl command.
3. The password in a connection string: `scheme://user:PASSWORD@host`.
4. A PEM private key block, from its `BEGIN … PRIVATE KEY` line to its `END` line.

Anything else is not redacted. A password typed after the word "password", a
token in an environment variable, a passphrase: none of these has a shape that
tells it from an ordinary sentence, and guessing from the word would rewrite
real decisions ("the token is short-lived"). So this is a safety net for four
known shapes, not a licence to paste secrets.

**One choice of runner covers every send.** Pointing `explain` at a model on your machine keeps everything on it. The settings, all in `_config/settings.env`:

| Setting | What it decides |
|---|---|
| `PT_EXPLAIN_COMMAND`, `PT_EXPLAIN_MODEL` | The runner for `explain` and `why --explain` |
| `PT_LOCAL_RUNNERS` | The programs that run a model on this machine, such as `ollama`. Any runner whose program is not listed counts as cloud, and so does any command with "cloud" in it (a hosted ollama model) and ollama pointed at another machine with `OLLAMA_HOST` |
| `PT_UNATTENDED_CLOUD_SENDS` | `refuse` (as shipped) or `allow`: whether a cloud runner may be sent text when no one is at the terminal |

`paper-trail doctor` checks every one of them: which runner each send uses,
whether its program is installed, and whether it counts as local.

## Settings are stated, never guessed

Every number that changes what you see lives in `_config/settings.env` and has
no default in the code. Ask for one that is not set and the tool stops and tells
you which line to add.

A silently defaulted threshold is invisible in the output. It does not look like
a misconfiguration, it looks like a clean bill of health.

## Why, not just what

Everything above is deterministic — a phrase matched, two clocks compared, a path
found. That gets you *what* was decided and *where it landed*. It cannot get you
*why*, because the reason is rarely in the same sentence: it sits in the two or
three turns before, usually in the agent's reply that laid out the options.

`paper-trail explain` reads that window and recovers the reasoning. It shells out
to whichever model runner you already have, so there is still no API key, no SDK
and no dependency. Which model answers is not this tool's business — the command
is `PT_EXPLAIN_COMMAND` and `PT_EXPLAIN_MODEL` in the settings:

| Runner | Command | Model | Where it runs |
|---|---|---|---|
| Claude Code | `claude -p --model {model}` | `claude-sonnet-5` | cloud |
| Codex | `codex exec --skip-git-repo-check -m {model} -` | `gpt-5.5` | cloud |
| Your own machine | `ollama run {model} --think=false --nowordwrap` | `qwen3:32b` | local |

All three were run against real findings before they were written down. The last
one is worth knowing about: it is fully local, so nothing about your work leaves
the machine, and on a 32B model it answered faster than either cloud runner.

With no `{prompt}` in the line the prompt goes to the runner on standard input, which is how the three above take it: an argument would show your conversations to every other user of the machine in `ps`. Put `{prompt}` in the line only for a runner that cannot read it.
If the runner is not installed, everything else works and says so.

## Proximity, and then comprehension

Plain `why` answers from the clock: the last thing you typed before the commit
landed. That is free, instant, and right often enough to be useful — median gap
thirteen minutes.

`why --explain` asks a harder question. It hands the model **the commit's actual
diff** and every message you typed in the window before it, and asks which one
caused *this change*. It is allowed to answer "none of them", and it often
should: most commits follow from work already under way rather than from a
sentence.

```
  e4b3a45  2026-08-22  Why, not just what
          said 10 min earlier · toolbox · picked by reading the diff · high confidence
          "Ok, let's do the model pass so it explains why ..."
          because: Message 3 explicitly says 'let's do the model pass so it explains
          why' — this is exactly what the commit implements: lib/explain.py, and the
          model-pass rails described in the commit body.
```

The difference shows up when the nearest message is not the cause. On one commit
here it skipped past two closer messages to one typed ninety minutes earlier,
and on the next it said plainly that nothing in the conversation explained the
change and named what was in the diff instead. A confident wrong answer is worse
than an honest gap, so it is built to be able to give one.

It is held to one rule: **it never invents.** The prompt gives it the real
conversation and forbids anything not in it, and "the reason was not stated" is
a normal answer that appears in the output as such:

```
  b9fb3b9  2026-08-21  Ask a file why it is like this
          said 16 min earlier · toolbox
          "So what do you suggest doing next?"
          what: Michael asked what to do next, after being told the tool was built
                but three things were waiting on him.
          why:  not stated in the conversation
```

Answers are cached against the exact text they came from, so a re-scan costs
nothing and a conversation that changed is read again — stated and asked about
like any other send. Each batch's answers are saved as they arrive, so a failure
part way loses nothing already paid for.

## How the join works

A conversation happened between two timestamps. A commit landed at a timestamp.
If the conversation had its hands on that repository, the commit belongs to
whatever was said just before it. That is the whole mechanism: two clocks and a
set of file paths. No model, no embeddings, nothing to pay for.

Three things make it harder than that sounds, and all three are in
`lib/provenance.py`:

- **The clocks disagree.** Sessions stamp UTC, git stamps local time. Comparing
  them naively finds nothing, and finding nothing reads like an empty result
  rather than a broken comparison.
- **Work does not land in the repository you are standing in.** This tool was
  built in a session running somewhere else entirely.
- **Several conversations run at once.** A commit is claimed on the changed file
  being named in that session, or on the working directory, and never on a
  repository that was merely mentioned in passing.

## What it is honest about

- **A join is a strong hint, not a proof of cause.** Anything matched on the
  working directory rather than the changed file is marked `weak match`, and
  anything that landed hours after it was said says how many.
- **A repeat is announced, not inferred.** "Said more than once" holds the rules
  whose own words say so — *I told you*, *we agreed*, *how many times*, *you
  keep*. Grouping rules by shared words was tried against the real corpus and it
  merged nine unrelated rules into one blob.
- **Staleness is a signal, not a verdict.** "Nothing since mentioned this" is a
  guess about words, not knowledge about work. Every item shows its quote so you
  can disagree in two seconds.
- **Weak matches are marked, not deleted.** A pattern this simple gets things
  wrong. Hiding the ones it is unsure about would make the output look more
  reliable than it is.
- **Housekeeping is separated, not removed.** Most deferrals are "let's wrap up
  and start a new session", which postpones nothing. Those are listed at the
  bottom rather than dropped, because the rule that separates them is itself a
  guess.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

Every detection test uses a sentence really typed on this machine, quoted with
its date. They are regression anchors: if a pattern change stops catching those,
it has stopped catching the thing this was built for.

## Who made this

Built by [Michael Fellner](https://detgaao.com/team) at
[DETGAAO](https://detgaao.com) — revenue architecture and fractional marketing
leadership. Twenty years running digital P&L at Frederick's of Hollywood, Zappos,
Nasty Gal, Tastemade and DanceOne, most of it spent watching good decisions get
lost between the meeting and the commit. Hence this.
