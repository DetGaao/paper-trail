#!/bin/sh
# Put `paper-trail` on your PATH. Nothing is compiled, downloaded or installed:
# this makes one symlink to the script already sitting in this folder.
#
#   ./install.sh            link into ~/.local/bin
#   ./install.sh /usr/local/bin   or wherever you keep things
#
# Requires python3, which macOS and every Linux already has. Nothing else, ever.

set -eu

here=$(cd "$(dirname "$0")" && pwd)
target=${1:-"$HOME/.local/bin"}

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is not on your PATH, and this tool is written in it. Nothing else is needed."
  exit 1
fi

# 3.9 on purpose: it is what macOS ships, and the whole suite passes on it. A
# giveaway that opens with "first install a newer Python" is a giveaway nobody
# tries.
version=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
case "$version" in
  3.9|3.1[0-9]|3.[2-9][0-9]) ;;
  *) echo "python3 is $version; this needs 3.9 or newer." ; exit 1 ;;
esac

mkdir -p "$target"
ln -sfn "$here/bin/paper-trail" "$target/paper-trail"
echo "Linked $target/paper-trail -> $here/bin/paper-trail"

case ":$PATH:" in
  *":$target:"*) ;;
  *)
    echo
    echo "$target is not on your PATH. Add this to your shell profile:"
    echo "  export PATH=\"$target:\$PATH\""
    ;;
esac

echo
echo "Next:"
echo "  paper-trail setup     find what is on this machine (reads no messages)"
echo "  paper-trail scan      read only what you allowed"
echo "  paper-trail           what it found, and what to type next"
