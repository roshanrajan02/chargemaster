#!/bin/bash
# Second pass: the running pipeline built its work list before 372 stale parquet
# files (tall-CSV bug victims) were quarantined, so it will not regenerate them.
# Wait for it to finish, then re-run -- pipeline.py skips any facility whose
# parquet already exists, so this only fetches what is genuinely missing.
cd /Users/roshanrajan/Learning/chargemaster
L=data/transparency/collection.log
say(){ echo "$(date +%H:%M:%S) $1" | tee -a $L; }

say "REPASS: waiting for primary pipeline"
while pgrep -f "pipeline.py" >/dev/null; do sleep 30; done
say "REPASS: primary finished, starting second pass for tall-CSV recoveries"
./.venv/bin/python src/chargemaster/pipeline.py >> $L 2>&1
say "REPASS COMPLETE"
