#!/bin/bash
# Finish data collection: wait for the first-batch download and parse to drain,
# then run the national pipeline (download -> parse -> discard) over everything
# remaining in national_mrf_urls.json.
cd /Users/roshanrajan/Learning/chargemaster
L=data/transparency/collection.log
say(){ echo "$(date +%H:%M:%S) $1" | tee -a $L; }

say "waiting for first-batch download to finish"
while pgrep -f "download_all.py" >/dev/null; do sleep 20; done
say "download finished"

say "waiting for parse backlog to drain"
while pgrep -f "parse.py --discard" >/dev/null; do sleep 20; done
say "parse finished"

say "PHASE 2: national pipeline starting"
./.venv/bin/python src/chargemaster/parse.py --discard >> $L 2>&1
say "residual parse done"
./.venv/bin/python src/chargemaster/pipeline.py >> $L 2>&1
say "COLLECTION COMPLETE"
