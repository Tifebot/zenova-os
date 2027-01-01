#!/bin/sh
# Add this version's commit messages to the top of the published NOTES.txt.
# Usage: release-notes.sh <version> <output>. Commit subjects and bodies are what users read.
set -eu
old=$(mktemp -d)
gh release download zenova-os-update -p NOTES.txt -D "$old" 2>/dev/null || cp .github/release-notes-seed.txt "$old/NOTES.txt"
last=$(sed -n 's/^## [0-9.]* (\([0-9a-f]*\))$/\1/p' "$old/NOTES.txt" | head -n1)
git cat-file -e "${last:-none}^{commit}" 2>/dev/null || last=$(git rev-parse HEAD~1)
{
  printf '## %s (%s)\n' "$1" "$(git rev-parse --short HEAD)"
  git log --no-merges --format='- %s%n%w(0,2,2)%b' "$last..HEAD" -- config apps scripts
  printf '\n'
  cat "$old/NOTES.txt"
} > "$2"
