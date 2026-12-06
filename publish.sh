#!/bin/sh
# Build the copy that goes public.
#
#   ./publish.sh /tmp/paper-trail-public
#
# This repository is the working one and its history is private: commit messages
# quote real conversations, and early commits carry the author's own allowlist
# with the reasons written beside it. Git history is published in full, so the
# public copy is a fresh tree with one commit and no past — not this repo with
# its visibility flipped.
#
# What it does, in order:
#   1. exports the tracked files, minus the ones listed in
#      _config/export-leaves-out.txt, and strips the private parts out of the
#      files it shares with them
#   2. runs the whole test suite in the export
#   3. refuses if any term in _config/never-publish.txt appears anywhere
#   4. makes it a git repository with a single initial commit
#
# Step 3's list is deliberately NOT in this repository. Writing down the words
# you must never publish, in the thing you are about to publish, is its own leak.
# Put them in _config/never-publish.txt, which is gitignored, one per line.

set -eu

here=$(cd "$(dirname "$0")" && pwd)

# What the public copy is, made from a tree. Used on the export below, and by
# `./publish.sh --scrub <dir>` on a copy of the working tree, which is how the
# tests look at the public copy without committing first.
scrub() {
  tree=$1
  # What the public copy leaves out is one list, in one file: private notes and
  # working state, the allowlists, how this machine's agents are wired, and `fix`.
  list="$tree/_config/export-leaves-out.txt"
  if [ ! -f "$list" ]; then
    echo "No $list, so nothing says what the public copy leaves out."
    return 1
  fi
  while IFS= read -r path || [ -n "$path" ]; do
    case "$path" in
      ""|\#*) continue ;;
      /*|*..*) echo "$list names $path, which is not inside the export."; return 1 ;;
    esac
    rm -rf "${tree:?}/$path"
  done < "$list"

  # Shared files carry their private parts in the file itself. Lines and blocks
  # marked `pt:private-only` are dropped; a `pt:public-only:` line is the public
  # wording that stands in for a dropped block, and loses its marker.
  for file in README.md CLAUDE.md _config/settings.env; do
    awk '
      /pt:private-only:begin/ { skip = 1; next }
      /pt:private-only:end/   { skip = 0; next }
      skip                { next }
      /pt:private-only/       { next }
      /pt:public-only:/ {
        line = $0
        sub(/^.*pt:public-only: ?/, "", line)
        sub(/ ?-->[ \t]*$/, "", line)
        print ($0 ~ /^[ \t]*#/) ? (line == "" ? "#" : "# " line) : line
        next
      }
      { print }
    ' "$tree/$file" > "$tree/$file.public"
    mv "$tree/$file.public" "$tree/$file"
  done
  if grep -rnI --exclude=publish.sh -e "pt:private-only" -e "pt:public-only" "$tree"; then
    echo "A marker was left in the public copy, shown above."
    return 1
  fi
}

if [ "${1:-}" = "--scrub" ]; then
  scrub "${2:?usage: ./publish.sh --scrub <directory>}"
  exit
fi

target=${1:?usage: ./publish.sh <empty-directory>}

# This exports the last commit, not the working tree. A scrub you have made but
# not committed would not be in the export, and the export is the thing that gets
# published — so a dirty tree is a refusal, not a warning.
if [ -n "$(git -C "$here" status --porcelain)" ]; then
  echo "There are uncommitted changes. This publishes the last commit, so commit"
  echo "first — otherwise what ships is not what you are looking at."
  git -C "$here" status --short
  exit 1
fi

if [ -e "$target" ] && [ -n "$(ls -A "$target" 2>/dev/null)" ]; then
  echo "$target is not empty. Point this at somewhere new."
  exit 1
fi

mkdir -p "$target"
git -C "$here" archive HEAD | tar -x -C "$target"
scrub "$target"

# settings.env is the one config file that ships, so the file this machine reads
# is the file everyone downloads. It holds paths, and one absolute path typed
# into it publishes a home directory.
if grep -nE '^[A-Z_]+=(/|.*/(Users|home|Volumes)/)' "$target/_config/settings.env"; then
  echo
  echo "settings.env contains an absolute path, shown above. That would publish"
  echo "a directory from this machine. Use ~ or a relative path."
  exit 1
fi

# The same mistake, anywhere else in the tree. A path from this machine in a
# comment or an instructions file publishes a home directory just as surely.
# This machine's own home and drives, not every path: the docs and tests use
# made-up ones like /Users/you/code on purpose. The drive prefix is split so this
# line does not match itself.
if grep -rnIF -e "$HOME/" -e "/Volume""s/" "$target"; then
  echo
  echo "The export names a path on this machine, shown above. Nothing published."
  echo "Move it to a file publish.sh leaves out (CLAUDE.local.md), or make it relative."
  exit 1
fi

echo "Running the tests in the export ..."
# No bytecode: the tarball is built from this tree, and caches are not source.
( cd "$target" && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -t . -q ) || {
  echo "The export does not pass its own tests. Nothing published."
  exit 1
}

never="$here/_config/never-publish.txt"
if [ -f "$never" ]; then
  echo "Checking the export against $never ..."
  found=0
  while IFS= read -r term || [ -n "$term" ]; do
    [ -z "$term" ] && continue
    case "$term" in \#*) continue ;; esac
    if grep -ril -- "$term" "$target" >/dev/null 2>&1; then
      echo "  FOUND a term that must never be published: $(printf '%.3s' "$term")..."
      found=1
    fi
  done < "$never"
  if [ "$found" -eq 1 ]; then
    echo "Nothing published. Clean the working tree, then run this again."
    exit 1
  fi
  echo "  clean"
else
  echo "No $never — skipping the never-publish check."
  echo "  Make that file (one term per line) if there are words that must never ship."
fi

# A tarball of the same tree, for anyone who would rather click than clone.
dist="$here/dist"
mkdir -p "$dist"
tar -czf "$dist/paper-trail.tar.gz" -C "$target" .
sum=$(shasum -a 256 "$dist/paper-trail.tar.gz" | cut -d" " -f1)
printf '%s  paper-trail.tar.gz\n' "$sum" > "$dist/paper-trail.tar.gz.sha256"
echo "Tarball  $dist/paper-trail.tar.gz"
echo "SHA-256  $sum"

# The author of a public commit is public forever. A personal address in it
# collects spam and points people somewhere other than the business, so the
# release is signed with an address that is already published. Override with
# PT_RELEASE_NAME / PT_RELEASE_EMAIL.
name=${PT_RELEASE_NAME:-"Michael Fellner"}
email=${PT_RELEASE_EMAIL:-"michael@detgaao.ch"}

cd "$target"
git init -q -b main
git config user.name "$name"
git config user.email "$email"
git add -A
git commit -q -m "Paper Trail — pull the decisions back out of your agent transcripts"
echo "Signed as $name <$email>"
echo
echo "Built $target"
echo "  $(git -C "$target" ls-files | wc -l | tr -d ' ') files, one commit, no history."
echo
echo "It is a local repository with no remote. Publishing it is one step, and it"
echo "is yours to take."
