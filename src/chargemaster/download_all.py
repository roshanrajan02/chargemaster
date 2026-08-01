"""Download every reachable MRF in the manifest.

Resumable: re-running skips files already complete on disk. Ordered
smallest-first so facility coverage builds fastest, and so a failure late in
the run still leaves a broad usable sample.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
OUT = "data/transparency/mrfs"
MANIFEST = "data/transparency/all_mrf_manifest.json"
LOG = "data/transparency/download.log"


def ext_for(url: str, ctype: str) -> str:
    m = re.search(r"\.(json|csv|xlsx|xls|zip)(\?|$)", url, re.I)
    if m:
        return m.group(1).lower()
    return {"application/json": "json", "text/csv": "csv", "application/zip": "zip",
            "application/vnd.ms-excel": "xls"}.get(ctype, "bin")


def name_for(rec: dict) -> str:
    ref = rec["refs"][0]
    stem = re.sub(r"[^a-z0-9]+", "_", f"{ref['system']}_{ref['location']}".lower()).strip("_")[:80]
    return f"{stem}.{ext_for(rec['url'], rec.get('ctype', ''))}"


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(LOG, "a") as fh:
        fh.write(line + "\n")


def fetch(rec: dict) -> tuple[str, int, str]:
    path = os.path.join(OUT, name_for(rec))
    want = rec.get("bytes")
    if os.path.exists(path) and want and os.path.getsize(path) == want:
        return "skip", 0, path
    tmp = path + ".part"
    try:
        req = urllib.request.Request(rec["url"], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=1800) as r, open(tmp, "wb") as fh:
            n = 0
            while chunk := r.read(1 << 20):
                fh.write(chunk)
                n += len(chunk)
        os.replace(tmp, path)
        return "ok", n, path
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        return f"fail:{type(e).__name__}", 0, rec["url"]


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    recs = [r for r in json.load(open(MANIFEST)) if r.get("http") == 200]
    recs.sort(key=lambda r: r.get("bytes") or 0)          # smallest first
    if "--limit-gb" in sys.argv:
        cap = float(sys.argv[sys.argv.index("--limit-gb") + 1]) * 1e9
        keep, run = [], 0
        for r in recs:
            b = r.get("bytes") or 0
            if run + b > cap:
                break
            keep.append(r); run += b
        recs = keep

    total = sum(r.get("bytes") or 0 for r in recs)
    log(f"START {len(recs)} files, {total/1e9:.1f} GB planned")

    done = got = failed = skipped = 0
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = {ex.submit(fetch, r): r for r in recs}
        for f in as_completed(futs):
            status, n, where = f.result()
            done += 1
            if status == "ok":
                got += n
            elif status == "skip":
                skipped += 1
            else:
                failed += 1
                log(f"  {status}  {where[:90]}")
            if done % 20 == 0 or done == len(recs):
                log(f"  [{done}/{len(recs)}] {got/1e9:.1f} GB fetched, {skipped} skipped, {failed} failed")

    log(f"DONE {got/1e9:.2f} GB new, {skipped} already present, {failed} failed")
