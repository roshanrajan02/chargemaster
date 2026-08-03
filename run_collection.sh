#!/bin/bash
# Supervisor for the national collection.
#
# The pipeline is killed periodically by macOS jetsam. Available memory on this
# 16 GB machine sits around 2 GB with the agent session and browser resident, and
# a large parse is enough to cross the line. Rather than keep shrinking the
# pipeline to fit, treat the kill as routine and restart.
#
# Safe only because resume is exact: a facility is skipped solely when its parquet
# has a VALID footer, so a file truncated mid-write is redone rather than silently
# accepted. A kill therefore costs at most one batch of in-flight work.
#
# The previous version of this script announced COLLECTION COMPLETE whenever
# pipeline.py exited -- including when it was killed -- which reported success
# for a run that had 1,000 facilities left. Completion is now claimed only on a
# DONE line from the pipeline itself plus a zero exit status.

cd "$(dirname "$0")" || exit 1
MAX_STRIKES=40
LOG=data/transparency/collection.log
strikes=0

while [ "$strikes" -lt "$MAX_STRIKES" ]; do
  before=$(ls data/parquet/*.parquet 2>/dev/null | wc -l | tr -d ' ')

  ./.venv/bin/python src/chargemaster/pipeline.py >> "$LOG" 2>&1
  rc=$?

  after=$(ls data/parquet/*.parquet 2>/dev/null | wc -l | tr -d ' ')

  if [ "$rc" -eq 0 ] && tail -5 "$LOG" | grep -q "DONE "; then
    echo "$(date +%H:%M:%S) COLLECTION COMPLETE ($after parquet)" >> "$LOG"
    exit 0
  fi

  # A failed run that produced nothing is a bug, not memory pressure; restarting
  # it verbatim would just spin. Only unproductive attempts count toward the cap.
  if [ "$after" -le "$before" ]; then
    strikes=$((strikes + 1))
    echo "$(date +%H:%M:%S) supervisor: rc=$rc, no new parquet ($after), strike $strikes/$MAX_STRIKES" >> "$LOG"
  else
    strikes=0
    echo "$(date +%H:%M:%S) supervisor: rc=$rc, $before -> $after parquet, restarting" >> "$LOG"
  fi

  sleep 20   # let the OS reclaim before the next attempt
done

echo "$(date +%H:%M:%S) supervisor: giving up after $MAX_STRIKES unproductive restarts" >> "$LOG"
exit 1
