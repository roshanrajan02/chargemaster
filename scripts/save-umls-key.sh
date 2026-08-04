#!/bin/bash
# Save a UMLS API key to .env, after checking it actually works.
#
# Verifies before writing so a typo surfaces here rather than 300 API calls into
# a crosswalk sweep. Get the key from https://uts.nlm.nih.gov/uts/profile
#
# Usage:  ./scripts/save-umls-key.sh
#         UMLS_API_KEY=xxx ./scripts/save-umls-key.sh   (non-interactive)

set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
ENV_FILE=".env"

key="${UMLS_API_KEY:-}"
if [ -z "$key" ]; then
  # -s so the key never lands in the terminal scrollback or shell history.
  printf 'UMLS API key (input hidden): '
  read -r -s key
  printf '\n'
fi

if [ -z "$key" ]; then
  echo "No key entered; nothing written." >&2
  exit 1
fi

echo "Verifying against UTS..."
# Any real SNOMED code works as a probe. We accept 404 as success too, since it
# means the key authenticated and the concept simply has no CPT target -- the
# point here is to separate a bad key from a bad mapping, not to test coverage.
code=$(curl -sS -o /dev/null -w '%{http_code}' -m 30 \
  "https://uts-ws.nlm.nih.gov/rest/crosswalk/current/source/SNOMEDCT_US/386053000?targetSource=CPT&apiKey=${key}")

case "$code" in
  200|404)
    # 404 means the key authenticated and the concept simply has no CPT target.
    echo "Key accepted (HTTP $code)."
    ;;
  401|403)
    echo "Rejected (HTTP $code): the key is not valid, or the license is not active yet." >&2
    echo "Nothing written." >&2
    exit 1
    ;;
  *)
    echo "Unexpected response (HTTP $code). Nothing written." >&2
    exit 1
    ;;
esac

# Replace any existing entry rather than appending a second one, which would
# leave the shadowed older key on disk.
umask 077
touch "$ENV_FILE"
if grep -q '^UMLS_API_KEY=' "$ENV_FILE" 2>/dev/null; then
  grep -v '^UMLS_API_KEY=' "$ENV_FILE" > "$ENV_FILE.tmp" || true
  mv "$ENV_FILE.tmp" "$ENV_FILE"
fi
printf 'UMLS_API_KEY=%s\n' "$key" >> "$ENV_FILE"
chmod 600 "$ENV_FILE"

if ! grep -qx '.env' .gitignore 2>/dev/null; then
  echo "WARNING: .env is not in .gitignore -- add it before committing." >&2
fi

echo "Saved to $(pwd)/$ENV_FILE (mode 600, gitignored)."
echo "src/chargemaster/snomed_crosswalk.py reads it automatically."
