#!/bin/bash
# PF recorder watchdog: restart the recorder if it is not running.
# Recorder is the Rust binary (~/workspace/pf-recorder/pf-recorder, source in
# ~/workspace/pf-recorder-rust) since 2026-12-10; it dies on VM replacement,
# this keeps the gap <= ~10 min.
# Python fallback if the binary ever breaks:
#   cd ~/workspace/pf-recorder && nohup ~/workspace/.venv-ml/bin/python -u pf_recorder.py > recorder.log 2>&1 &
set -u
DIR=~/workspace/pf-recorder
LOG=$DIR/watchdog.log
BIN=$DIR/pf-recorder
if pgrep -x "pf-recorder" >/dev/null 2>&1; then
  echo "$(date -u +%FT%TZ) alive" >> "$LOG"
  exit 0
fi
LAST=$(ls -t $DIR/data/pfbook-*.jsonl 2>/dev/null | head -1)
if [ -n "$LAST" ]; then
  AGE=$(python3 -c "import json,time; r=json.loads(open('$LAST').readlines()[-1]); print(int(time.time()-float(r['_recv'])))" 2>/dev/null || echo 999999)
  if [ "$AGE" -lt 180 ]; then
    echo "$(date -u +%FT%TZ) no process but data fresh (${AGE}s) - not restarting" >> "$LOG"
    exit 0
  fi
fi
echo "$(date -u +%FT%TZ) restarting recorder (last age ${AGE:-?}s)" >> "$LOG"
cd "$DIR" && (setsid nohup "$BIN" > recorder.log 2>&1 < /dev/null &)
sleep 20
pgrep -x "pf-recorder" >/dev/null && echo "$(date -u +%FT%TZ) restarted ok" >> "$LOG" || echo "$(date -u +%FT%TZ) RESTART FAILED" >> "$LOG"
