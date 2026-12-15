#!/bin/bash
# Install / manage the recruitment agent's launchd jobs.
#
#   ./scripts/launchd.sh install       # load both jobs
#   ./scripts/launchd.sh uninstall     # unload both jobs
#   ./scripts/launchd.sh status        # show state
#   ./scripts/launchd.sh restart
set -euo pipefail

PROJ="/Users/mkazi/mk-recruitment-agent"
AGENTS="$HOME/Library/LaunchAgents"
JOBS=("com.mkazi.recruitagent" "com.mkazi.recruitagent.dashboard")

mkdir -p "$PROJ/logs"

install_jobs() {
  for job in "${JOBS[@]}"; do
    cp "$PROJ/deploy/$job.plist" "$AGENTS/$job.plist"
    launchctl bootout "gui/$(id -u)/$job" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$AGENTS/$job.plist"
    echo "loaded $job"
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
}

case "${1:-status}" in
  install)   install_jobs ;;
  uninstall) uninstall_jobs ;;
  restart)   uninstall_jobs; install_jobs ;;
  status)    status_jobs ;;
  *) echo "usage: $0 {install|uninstall|restart|status}"; exit 2 ;;
esac
