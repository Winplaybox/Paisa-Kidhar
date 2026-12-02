#!/usr/bin/env bash
# Every 5 minutes: if the API's /readyz fails twice in a row, restart the containers. Logs to syslog (tag paisa-watchdog).
# Google review fails the app when the API is unreachable, so this is the self-healing for that exact failure.
set -u
PORT=$(cat /opt/paisa-api/port 2>/dev/null || echo 8100)
ok(){ curl -fsS -m 8 "http://127.0.0.1:$PORT/readyz" >/dev/null 2>&1; }
ok && exit 0
sleep 10; ok && exit 0
logger -t paisa-watchdog "readyz failed twice; restarting db + api"
docker start paisa-db >/dev/null 2>&1 || true
sleep 5; docker restart paisa-api >/dev/null 2>&1 || true
sleep 20; ok && logger -t paisa-watchdog "recovered" || logger -t paisa-watchdog "STILL DOWN after restart"
