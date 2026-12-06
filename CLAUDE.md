# Paper Trail

Read this, then only the one file you are changing.


## What this is

A tool that reads agent session transcripts and pulls out three things: what was
put off, what rules were laid down, and what was decided — then joins each of
them to the commits that followed, so you can point at a file and get the
conversation that decided it.

It is given away free. That is a constraint on the code, not a footnote: no
dependency beyond the Python standard library, no account, no key, and nothing
that phones anywhere, so it installs nowhere and runs anywhere. Anything that
would make a stranger set something up before the tool works is the wrong
answer.

## Where things are

| File | What it is |
|---|---|
| `_config/settings.env` | Every number that changes results. No code defaults. |
| `_config/projects.txt`, `_config/repos.txt` | The two allowlists, both default deny: which projects' transcripts may be read, and which repositories may be opened with git and named. Nothing else is read. Machine state: `setup` writes them and git ignores them; a fresh clone gets the `.example.txt` files. |
| `lib/discovery.py` | Which files may be opened. The safety boundary. |
| `lib/transcripts.py` | Streaming reader for both agents' formats; tells typed messages from plumbing. |
| `lib/signals.py` | The patterns. Every one quoted from a real message. |
| `lib/index.py` | Building findings, and deciding what was picked back up. |
| `lib/provenance.py` | Git, and the rules for claiming a commit. The clocks live here. |
| `lib/why.py` | The reverse lookup: file → commits → the conversation. |
| `lib/consent.py` | The gate every send passes: states what leaves, asks, or refuses a cloud runner with no one there. |
| `lib/redact.py` | The one function that masks four exact formats (known API keys, bearer tokens, connection-string passwords, PEM private keys) in anything stored, sent or written. It guesses nothing from words like password. |
| `lib/explain.py` | Windows, prompt, cache, the no-invention rules, and `run_model`: the only door out, which opens only for prompts a `consent.Permission` names. |
| `lib/notes.py` | Markdown output and the terminal report. |
| `bin/paper-trail` | The CLI. Plain argparse, stdlib only. |
| `lib/setup.py` | First run: survey the machine, write both lists switched off. |
| `lib/places.py` | Where config and state live, and the two variables that move them. |
| `install.sh` | One symlink. There is nothing else to install, ever. |

## What not to do

| Do not | Because |
|---|---|
| Give a setting a default in code | A silent default looks like a clean result, not a misconfiguration. |
| Turn `projects.txt` into a blocklist | Then a new private project leaks the day it appears. |
| Delete a low-confidence finding | Mark it. A check that hides its own doubt is worse than no check. |
| Read the trimmed `subject` for logic | It ends mid-word. Use `sentence`. This bug shipped once already. |
| Write into a vault by default | `notes` writes to `output/` until someone passes `--out`. |
| Claim a commit on time alone | Several sessions run at once here. Time plus a mention is not evidence. |
| Group rules by shared words to find repeats | Tried, measured, failed: it built blobs of nine unrelated rules. A repeat is announced by the sentence itself. |
| Compare two timestamps as strings | Sessions write UTC, git writes local. `provenance.to_epoch` is the only comparison. |
| Put a person's name, a path on this machine or a private service in `CLAUDE.md` | `CLAUDE.md` ships in the public copy. That belongs in `CLAUDE.local.md`, which `publish.sh` leaves out, and `publish.sh` refuses an export that names this machine's home or drives. |
| Send text to a model without going through `consent.gate` | Every send states what leaves and asks first; with no one at the terminal a cloud runner is refused unless `PT_UNATTENDED_CLOUD_SENDS=allow`. `run_model` refuses a prompt its permission does not name, so build every prompt before asking. |
| Store, send or write text that has not passed `redact` | People paste keys into sessions. Messages are cleaned where they are read, windows where they are cut, prompts at the door, and the index on save and load. |
| Rebuild the index from the transcripts on disk | Claude Code deletes sessions after 30 days. `index.kept_from_before` carries forward findings whose transcript is gone; only revocation, or a session that was read again and no longer says it, drops one. |
| Let a model fill a gap | "Not stated" is a real answer and must survive to the output. A reason that reads well and was never said is worse than none. |
| Add an API key or an SDK for the model pass | It shells out to a runner the user already has. The command is a template in the settings; Claude Code, Codex and a local ollama model are all verified. |
| Assume the runner prints only the answer | Codex prints a banner, a token count and the answer twice; ollama paints cursor codes through it. `parse_answer` tries every `[` in the output, and the fullest valid answer wins. |
| Substitute the prompt before splitting the command | A transcript containing `; rm -rf` would become a command instead of a quote. Split first, substitute into the arguments after. |
| Key Codex sessions off anything but the working directory | Codex files by date. Its sessions take the name Claude Code would give the same directory (`discovery.project_key`), so one allowlist line covers a project's whole history whoever wrote it. Verified against 57 real folders, including the underscore case. |
| Attribute a commit without showing the diff | Then you are asking about a commit's title, and the answer is proximity wearing a better sentence. `why --explain` must be able to answer "none of these". |
| Read only the user's turns when explaining | Right everywhere else, wrong here. A decision is usually agreement with what an agent proposed, so the reason is in the assistant turn above it. |
| Commit `_config/projects.txt` or `repos.txt` | They name someone's private projects. A clone that carried them would hand that list to everyone who downloaded it. |
| Compare a path from a transcript with a path from git | Git answers with the resolved path, a session records what was typed. Under a symlink they never match and the tool goes silently empty. `repo_for_path` holds both spellings. |
| Pass a bare date to `git log --since` | Git fills in the current time of day, so commits from earlier that morning vanish with nothing to show for it. Use `provenance.since_stamp`. |
| Find a JSON key with `raw.find('"key":"')` | True of today's compact transcripts and false the day one is pretty-printed, and the failure reads as "nothing to find". |

## Three mechanisms that will confuse you

1. **Default deny, and it is enforced by omission.** `find_sessions` never
   descends into a directory that is not named in `projects.txt`. Some projects
   are absent from that file on purpose and must stay absent. The reasons are
   written in the file itself.

2. **A deferral can point backwards.** "Ok noted, let's pick that up next
   session" names nothing. What was deferred was in the message before it. A
   *strong* deferral may inherit its subject from the previous message; a weak
   one may not, because "start a new session" is how conversations end and
   letting it inherit promotes every wrap-up line into a dropped task.

3. **A repository being mentioned is not a claim on its commits.** A
   session-start hook prints fourteen launcher paths, so mentions are cheap. A
   session claims a commit only when one of the changed files was named in it
   (strong) or the commit is in the repository it was standing in (weak).

4. **One rare word beats three common ones.** Follow-up detection matches on
   shared words, but short subjects only carry two. A word appearing in five or
   fewer messages is treated as a name; seeing it again means the subject came
   back. The threshold was measured against the real corpus, not chosen.

## Before claiming anything works

```sh
python3 -m unittest discover -s tests -t .
/usr/bin/python3 -m unittest discover -s tests -t .   # the 3.9 macOS ships
bin/paper-trail scan && bin/paper-trail loops && bin/paper-trail why lib/notes.py
```

The last line runs against the real transcripts, not a fixture. Three of the four
defects found on the first build day showed only once real data went through: the
wrap-up flood, the mid-word truncation, and a threshold no real finding could
ever reach.

`tests/test_a_stranger_can_run_it.py` runs the real CLI end to end in a temporary
world of its own — its own transcripts, repository, config and state. It is the
only test that behaves like a person rather than calling functions, and it found
four bugs in one afternoon that the other 123 could not see: a JSON key matched
by hand, git and the transcripts disagreeing about symlinked paths, `--since`
swallowing a morning's commits, and a config that could not be moved.

The tests never call a model. `explain` is exercised against a fake CLI, which is
what makes the rails testable: an unstated reason staying empty, an invented item
number being dropped, a cached answer not being paid for twice.
