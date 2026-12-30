#!/bin/sh
# Stops if something private is about to be in Git: keys, paths of a person, or text of a source.
# The private words, one regular expression on each line, are in .git/info/private-terms, outside the repository.
set -u
bad=0
files=$(git ls-files --cached --others --exclude-standard | grep -v '^scripts/scan-private.sh$')
look() {
  found=$(printf '%s\n' "$files" | tr '\n' '\0' | xargs -0 grep -lIiE -- "$1" 2>/dev/null)
  if [ -n "$found" ]; then echo "PRIVATE ($2):"; echo "$found"; bad=1; fi
}
look 'sk-ant-[a-z0-9]+-[A-Za-z0-9_-]{20,}' 'a key'
look '/(Users|home)/[a-z]' 'a path of a person'
look '[A-Za-z0-9._-]+@[A-Za-z0-9-]+\.(com|mx|org)' 'an email'
terms=$(git rev-parse --git-common-dir)/info/private-terms
if [ -f "$terms" ]; then
  while IFS= read -r term; do [ -n "$term" ] && look "$term" 'a private word'; done < "$terms"
fi
if printf '%s\n' "$files" | grep -E '^data/|(^|/)\.env$|\.pdf$'; then echo 'PRIVATE (a file that does not go in Git)'; bad=1; fi
[ $bad -eq 0 ] && echo "clean"
exit $bad
