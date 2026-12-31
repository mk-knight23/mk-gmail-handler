#!/bin/bash
# Security check for MK Gmail Handler.
# Usage: bash scripts/security_check.sh   (also runs as a pre-commit hook)
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

fail=0
say() { printf '%-46s %s\n' "$1" "$2"; }

# 1. no secret-like filenames tracked
bad=$(git ls-files 2>/dev/null | grep -E '(^|/)(config\.yaml|google_client_secret\.json|\.env(\..*)?|.*\.pem|.*\.key|.*token.*\.json)$' | grep -v 'tokenstore.py' || true)
if [ -n "$bad" ]; then say "secret-like files tracked" "FAIL: $bad"; fail=1; else say "secret-like files tracked" "ok"; fi

# 2. secret content patterns in tracked files
pats='ya29\.[A-Za-z0-9_-]{20,}|client_secret"\s*:\s*"[^"]{16,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN (RSA |EC )?PRIVATE KEY-----'
hits=$(git grep -nEI "$pats" -- . 2>/dev/null | grep -v 'security_check.sh' || true)
if [ -n "$hits" ]; then say "secret content in tracked files" "FAIL"; echo "$hits" | head -5; fail=1; else say "secret content in tracked files" "ok"; fi

# 3. history never contained the OAuth client secret file
hist=$(git log --all --name-only --pretty=format: 2>/dev/null | grep -c 'google_client_secret' || true)
if [ "${hist:-0}" != "0" ]; then say "secret file in git history" "FAIL ($hist)"; fail=1; else say "secret file in git history" "ok"; fi

# 4. .gitignore covers sensitive paths
for p in config.yaml data/ logs/ google_client_secret.json .env; do
  if git check-ignore -q "$p" 2>/dev/null; then :; else say ".gitignore covers $p" "FAIL"; fail=1; fi
done
if [ "$fail" = "0" ]; then say ".gitignore coverage" "ok"; fi

# 4b. private candidate knowledge must never be tracked again
priv_tracked=$(git ls-files 2>/dev/null | grep -E '^knowledge/(answers\.json|profile\.json|resumes/)' || true)
if [ -n "$priv_tracked" ]; then say "private knowledge untracked" "FAIL: $priv_tracked"; fail=1; else say "private knowledge untracked" "ok"; fi
for p in knowledge/profile.json knowledge/answers.json knowledge/resumes/; do
  if git check-ignore -q "$p" 2>/dev/null; then :; else say ".gitignore covers $p" "FAIL"; fail=1; fi
done
if [ "$fail" = "0" ]; then say ".gitignore covers private knowledge" "ok"; fi
priv_hist=$(git log --all --name-only --pretty=format: -- knowledge 2>/dev/null | grep -cE 'knowledge/(answers\.json|profile\.json|resumes/)' || true)
if [ "${priv_hist:-0}" != "0" ]; then
  say "private knowledge in git history" "WARN ($priv_hist path references; history purge pending owner approval)"
else
  say "private knowledge in git history" "ok"
fi

# 5. file permissions on secrets and data dirs
if [ -f google_client_secret.json ]; then
  perm=$(stat -f '%OLp' google_client_secret.json 2>/dev/null || stat -c '%a' google_client_secret.json)
  if [ "$perm" != "600" ]; then say "google_client_secret.json mode" "WARN: $perm (want 600)"; chmod 600 google_client_secret.json && say "  -> fixed" "600"; else say "google_client_secret.json mode" "ok (600)"; fi
else
  say "google_client_secret.json" "absent (ok)"
fi
for d in data logs; do
  if [ -d "$d" ]; then
    p=$(stat -f '%OLp' "$d" 2>/dev/null || stat -c '%a' "$d")
    if [ "$p" != "700" ]; then chmod 700 "$d"; say "$d mode" "fixed -> 700 (was $p)"; else say "$d mode" "ok (700)"; fi
  fi
done

if [ "$fail" = "0" ]; then echo "SECURITY CHECK PASSED"; else echo "SECURITY CHECK FAILED"; fi
exit "$fail"
