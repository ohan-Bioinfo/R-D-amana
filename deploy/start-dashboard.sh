#!/usr/bin/env bash
# R&D LAN dashboard watchdog/launcher — run from the `lab` user crontab both at
# @reboot and every minute. Single-shot & idempotent: if the server is already
# serving :8080 it exits immediately; otherwise it launches server.py fully
# detached (own session) so it keeps running after cron reaps this script.
# Binds 0.0.0.0:8080, logs to deploy/dashboard.log.
set -u
cd /home/lab/storage/Data-Analysis-Muhannad || exit 1
LOG=/home/lab/storage/Data-Analysis-Muhannad/deploy/dashboard.log

# Already listening on :8080? nothing to do.
if ss -tln 2>/dev/null | grep -qE '(0\.0\.0\.0|\*|\[::\]):8080'; then
  exit 0
fi

echo "$(date -Is) starting dashboard on :8080" >> "$LOG"
PORT=8080 setsid /usr/bin/python3 server.py >> "$LOG" 2>&1 < /dev/null &
exit 0
