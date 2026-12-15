#!/bin/bash
# Install / manage the recruitment agent's launchd jobs.
#
#   ./scripts/launchd.sh install       # load both jobs
#   ./scripts/launchd.sh uninstall     # unload both jobs
#   ./scripts/launchd.sh status        # show state
#   ./scripts/launchd.sh restart
set -euo pipefail

PROJ="/Users/mkazi/mk-gmail-handler"
AGENTS="$HOME/Library/LaunchAgents"
JOBS=("com.mkazi.recruitagent" "com.mkazi.recruitagent.dashboard" "com.mkazi.recruitagent.tunnel" "com.mkazi.recruitagent.site")

mkdir -p "$PROJ/logs"

install_jobs() {
  for job in "${JOBS[@]}"; do
    cp "$PROJ/deploy/$job.plist" "$AGENTS/$job.plist"
    launchctl bootout "gui/$(id -u)/$job" 2>/dev/null || true
    # macOS occasionally refuses bootstrap right after a bootout ("Input/output
    # error"); retry briefly instead of aborting the remaining jobs.
    ok=0
    for attempt in 1 2 3; do
      if launchctl bootstrap "gui/$(id -u)" "$AGENTS/$job.plist" 2>/dev/null; then ok=1; break; fi
      sleep 2
    done
    if [ "$ok" = "1" ]; then echo "loaded $job"; else echo "FAILED to load $job"; fi
  done
}

uninstall_jobs() {
  for job in "${JOBS[@]}"; do
    launchctl bootout "gui/$(id -u)/$job" 2>/dev/null || true
    rm -f "$AGENTS/$job.plist"
    echo "unloaded $job"
  done
}

status_jobs() {
  for job in "${JOBS[@]}"; do
    if launchctl print "gui/$(id -u)/$job" >/dev/null 2>&1; then
      echo "$job: loaded"
      launchctl print "gui/$(id -u)/$job" | grep -E "^\s+(state|last exit code|pid) " | sed 's/^/    /'
    else
      echo "$job: not loaded"
    fi
  done
  URL=$(grep -o "https://[a-z0-9-]*\.trycloudflare\.com" "$PROJ/logs/tunnel.log" 2>/dev/null | tail -1)
  TOK=$(cat "$PROJ/data/dashboard.token" 2>/dev/null | tr -d "\n")
  if [ -n "$URL" ]; then
    if [ -n "$TOK" ]; then echo "public site: $URL/?t=$TOK"; else echo "public site: $URL"; fi
  fi
}

case "${1:-status}" in
  install)   install_jobs ;;
  uninstall) uninstall_jobs ;;
  restart)   uninstall_jobs; install_jobs ;;
  status)    status_jobs ;;
  *) echo "usage: $0 {install|uninstall|restart|status}"; exit 2 ;;
esac
