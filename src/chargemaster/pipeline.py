"""Streaming download -> parse -> discard, so a ~650 GB corpus fits on a laptop.

Works in batches with a disk budget. Each batch is downloaded, parsed to
Parquet, and its raw files deleted before the next batch starts, so peak disk
stays near BATCH_GB rather than the corpus total. Parquet output persists.

Resumable: a facility whose .parquet already exists is skipped entirely, so
re-running after an interruption costs nothing.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chargemaster.parse import _worker  # noqa: E402

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
RAW = "data/transparency/mrfs"
PQ = "data/parquet"
LOG = "data/transparency/pipeline.log"
# The batch budget bounds staged bytes, but it also silently bounds PARALLELISM:
# 49 of the remaining files are 2-4 GB, and a 4 GB cap lets only one of them into
# a batch at a time, serializing 134 GB that could otherwise overlap. Measured
# parse cost is only 0.3x the input, so the earlier 5x figure -- a worker's
# cumulative high-water mark, not a per-file cost -- overstated the memory risk.
# 8 GB restores overlap; the supervisor absorbs a kill for the price of one batch.
BATCH_GB = float(os.environ.get("BATCH_GB", "8"))
WORKERS = 5
# 16 GB machine: each worker holds a 50k-row Arrow batch plus compression buffers,
# so core count is the wrong bound. 6 workers exhausted swap and the OS killed the
# run; 3 leaves headroom while still keeping parse off the critical path.
PARSE_WORKERS = int(os.environ.get("PARSE_WORKERS", "3"))
SOLO_PARSE_BYTES = float(os.environ.get("SOLO_PARSE_GB", "2")) * 1e9
PARSE_TIMEOUT = int(os.environ.get("PARSE_TIMEOUT", "3600"))

# Hosts that refuse a connection outright, from a HEAD probe of every outstanding
# URL on 2026-08-03: all 16 hang until timeout rather than answering. Each one
# then costs the full download ceiling, and with the tail down to a few dozen
# facilities that consumed an entire watchdog window per cycle -- long enough
# that md.utah.edu, which answers 200, was never once reached in any run.
#
# Deliberately NOT a general failure blocklist. 470 facilities that eventually
# succeeded had failed at least once first, and the whole 403 block (Hopkins,
# City of Hope, Nuvance) came back on retry. Only no-connection hosts and hard
# 404s belong here. SKIP_DEAD=0 retries them anyway.
SKIP_DEAD = os.environ.get("SKIP_DEAD", "1") == "1"
DEAD_HOSTS = {"rca.elevatepfs.com", "apps.para-hcfs.com", "baycare.org"}
DEAD_URLS = {
    "https://www.midlandhealth.org/Uploads/Public/Documents/Price",
    "https://sthpiprd.blob.core.windows.net/machine-readable-files/9152/"
    "841033516_uchealth-parkview-medical-center_standardcharges.csv",
}


# 20 min was calibrated when batches held many small files and something settled
# every few minutes. The tail is different: a single 2-4 GB solo parse runs well
# past 20 min on one worker -- the 2.3 GB Atrium file was still going at 25 --
# so the old default guaranteed a kill mid-parse and an identical retry forever.
# Kept under PARSE_TIMEOUT so a genuinely wedged pool is still the thing that
# trips first.
PROGRESS_TIMEOUT = int(os.environ.get("PROGRESS_TIMEOUT", "3000"))
_last_progress = time.time()


def watch_progress(interval: int = 60) -> None:
    """Exit if nothing has progressed for PROGRESS_TIMEOUT, so the supervisor restarts.

    A ProcessPoolExecutor whose worker dies mid-task can leave the parent parked
    on a lock forever: 0% CPU, no open sockets, no error, no exit. That is
    indistinguishable from healthy-but-slow unless something is watching the
    clock. Converting any stall into a non-zero exit is more robust than trying
    to enumerate the ways a pool can wedge.
    """
    import threading

    def loop():
        while True:
            time.sleep(interval)
            idle = time.time() - _last_progress
            if idle > PROGRESS_TIMEOUT:
                log(f"  STALLED {idle/60:.0f} min with no progress; exiting for restart")
                os._exit(75)

    threading.Thread(target=loop, daemon=True).start()


def watch_memory(interval: int = 20) -> None:
    """Log available memory as it falls.

    Three runs were killed by jetsam with nothing in the log to say why. A kill
    leaves no traceback and no exit message, so without a running sample there is
    no evidence afterwards about which phase was holding memory.
    """
    import subprocess
    import threading

    def loop():
        while True:
            try:
                out = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
                page = int(re.search(r"page size of (\d+)", out).group(1))
                free = int(re.search(r"Pages free:\s+(\d+)", out).group(1))
                inact = int(re.search(r"Pages inactive:\s+(\d+)", out).group(1))
                avail = (free + inact) * page / 1e9
                if avail < 2.5:
                    log(f"  MEM-LOW {avail:.2f} GB available")
            except Exception:
                pass
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True).start()


def mark_progress() -> None:
    """Stamp real forward motion. Deliberately NOT called by log(): the memory
    sampler logs every 20s, so a log-based heartbeat would mask a total stall."""
    global _last_progress
    _last_progress = time.time()


def log(m: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {m}"
    print(line, flush=True)
    with open(LOG, "a") as fh:
        fh.write(line + "\n")


def stem_for(rec: dict) -> str:
    r = rec["refs"][0]
    return re.sub(r"[^a-z0-9]+", "_", f"{r['system']}_{r['location']}".lower()).strip("_")[:80]


def ext_for(url: str) -> str:
    m = re.search(r"\.(json|csv|xlsx|xls|zip)(\?|$)", url, re.I)
    return m.group(1).lower() if m else "bin"


SOCK_TIMEOUT = 120        # per-read; a stalled server trips this fast
STALL_SECONDS = 300       # abort only if no bytes arrive for this long
MAX_SECONDS = 6 * 3600    # absolute backstop; a healthy file never reaches it

# A fixed wall-clock ceiling silently caps file SIZE, not just duration. At the
# ~3.4 MB/s these hosts deliver, the earlier 900s limit could not finish anything
# above ~3 GB, which quietly condemned all 50 files over 2 GB (178 GB, half the
# remaining corpus) to permanent TimeoutError and made healthy publishers like
# UPMC and Utah look dead. Progress, not elapsed time, is the right thing to
# police: a slow-but-advancing transfer is fine, a stalled one is not.


def download(rec: dict) -> str | None:
    path = os.path.join(RAW, f"{stem_for(rec)}.{ext_for(rec['url'])}")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    tmp = path + ".part"
    meta = tmp + ".meta"
    try:
        # Resume a partial transfer instead of restarting it. A 43.6 GB file is
        # ~3.7 h on these hosts, so any interruption -- watchdog, jetsam, a kill
        # -- used to throw away hours and begin again at zero, which is why that
        # file never landed. The .part is only ever non-empty after a 2xx, since
        # urlopen raises on 4xx/5xx before the file is opened, so partial bytes
        # are always real payload rather than a saved error page.
        have = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        headers = {"User-Agent": UA}
        if have:
            headers["Range"] = f"bytes={have}-"
            # If-Range makes the server decide: it returns 206 only if the file
            # is byte-for-byte what we started from, and a full 200 if it has
            # changed underneath us. Without the validator a monthly refresh
            # mid-download would splice two different files together and the
            # corruption would not surface until parse, if at all.
            if os.path.exists(meta):
                with open(meta) as fh:
                    v = fh.read().strip()
                if v:
                    headers["If-Range"] = v
        req = urllib.request.Request(rec["url"], headers=headers)
        started = last_byte = time.time()
        resp = urllib.request.urlopen(req, timeout=SOCK_TIMEOUT)
        resuming = have > 0 and resp.status == 206
        if have and not resuming:
            log(f"  resume declined ({resp.status}), restarting {os.path.basename(path)[:40]}")
        elif resuming:
            log(f"  resuming {os.path.basename(path)[:40]} at {have/1e9:.2f} GB")
        validator = resp.headers.get("ETag") or resp.headers.get("Last-Modified")
        if validator and not resuming:
            with open(meta, "w") as fh:
                fh.write(validator)
        with resp as r, open(tmp, "ab" if resuming else "wb") as fh:
            while True:
                chunk = r.read(1 << 20)
                now = time.time()
                if not chunk:
                    break
                fh.write(chunk)
                if now - started > MAX_SECONDS:
                    raise TimeoutError(f"exceeded {MAX_SECONDS}s")
                if now - last_byte > STALL_SECONDS:
                    raise TimeoutError(f"stalled {STALL_SECONDS}s")
                last_byte = now
                # Arriving bytes are forward motion. Without this the global
                # watchdog only ever hears about a download when it FINISHES,
                # so any transfer longer than PROGRESS_TIMEOUT is indistinguish-
                # able from a wedge. MAX_SECONDS allows 6 hours precisely so
                # huge files can land; the 43.6 GB Utah file needs ~3.7 h at the
                # 3.4 MB/s these hosts give, and was being killed at 50 min and
                # restarted from zero every cycle, discarding the .part each
                # time. STALL_SECONDS above still catches a socket gone quiet,
                # so nothing is masked -- only healthy slowness is tolerated.
                mark_progress()
        os.replace(tmp, path)
        if os.path.exists(meta):
            os.remove(meta)
        mark_progress()
        return path
    except Exception as e:
        # Keep the .part: it is resumable payload, and discarding it is exactly
        # what made the largest files unreachable. Drop it only when it holds
        # nothing worth resuming, so a zero-byte stub cannot pin a stale
        # validator and make the next attempt look like a resume.
        if os.path.exists(tmp) and os.path.getsize(tmp) == 0:
            os.remove(tmp)
            if os.path.exists(meta):
                os.remove(meta)
        log(f"  dl-fail {type(e).__name__} {rec['url'][:80]}")
        return None


if __name__ == "__main__":
    os.makedirs(RAW, exist_ok=True)
    os.makedirs(PQ, exist_ok=True)
    watch_memory()
    watch_progress()
    recs = json.load(open("data/transparency/national_mrf_urls.json"))

    # Resume on a VALID footer, not mere existence. A kill during parse leaves a
    # truncated .parquet behind; an existence check then treats that facility as
    # finished and skips it forever. Two facilities were silently lost this way
    # before the footer check replaced it. Reading a footer is cheap.
    import pyarrow.parquet as _pq

    def finished(stem: str) -> bool:
        p = os.path.join(PQ, stem + ".parquet")
        if not os.path.exists(p):
            return False
        try:
            _pq.ParquetFile(p).metadata
            return True
        except Exception:
            os.remove(p)                  # truncated: redo it
            log(f"  discarding truncated parquet {stem[:50]}")
            return False

    todo = [r for r in recs if not finished(stem_for(r))]

    def unreachable(rec: dict) -> bool:
        if not SKIP_DEAD:
            return False
        m = re.match(r"(?:https?://)?([^/]+)", rec["url"])   # some URLs omit the scheme
        return (m and m.group(1).lower() in DEAD_HOSTS) or rec["url"] in DEAD_URLS

    # Announce the drop rather than shrinking the work list quietly: a skipped
    # facility is missing coverage, and a silent skip reads as "collected".
    skipped = [r for r in todo if unreachable(r)]
    if skipped:
        from collections import Counter

        breakdown = Counter(
            re.match(r"(?:https?://)?([^/]+)", r["url"]).group(1).lower() for r in skipped
        )
        log(f"  skipping {len(skipped)} unreachable: "
            + ", ".join(f"{h} x{n}" for h, n in breakdown.most_common()))
        todo = [r for r in todo if not unreachable(r)]

    # Attach known content lengths so batches can be bounded by BYTES, not count.
    # File sizes are wildly skewed -- median 56 MB but one file is 43.6 GB -- so a
    # fixed file count gives no disk guarantee at all.
    sizes = {}
    for mf in ("data/transparency/all_mrf_manifest.json", "data/transparency/new_manifest.json"):
        if os.path.exists(mf):
            for r in json.load(open(mf)):
                if r.get("bytes"):
                    sizes[r["url"]] = r["bytes"]
    todo.sort(key=lambda r: sizes.get(r["url"], 0))     # small first: coverage early
    log(f"START {len(todo)}/{len(recs)} facilities | budget {BATCH_GB} GB/batch | "
        f"sizes known for {sum(1 for r in todo if r['url'] in sizes)}")

    batch, spent, rows_all, pq_all, n_done, n_fail = [], 0, 0, 0, 0, 0

    def flush(batch):
        global rows_all, pq_all, n_done, n_fail
        if not batch:
            return
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            futs = {ex.submit(download, rec): rec for rec in batch}
            results = []
            # Each download polices itself (stall + absolute cap), so the batch
            # only needs a backstop well above the slowest legitimate transfer.
            for fut in as_completed(futs, timeout=MAX_SECONDS + 1800):
                try:
                    results.append(fut.result())
                except Exception as e:
                    log(f"  dl-timeout {type(e).__name__}")
                    results.append(None)
        # Parsing was the real bottleneck, not bandwidth: downloads run 5-wide at
        # ~18 MB/s while a serial parse manages ~11 MB/s, and the two stages do not
        # overlap. Fanning the parse across cores makes download the limiter again.
        paths = [p for p in results if p]
        n_fail += len(results) - len(paths)

        def collect(futs):
            global rows_all, pq_all, n_done, n_fail
            # Bounded: an unbounded wait here is what parked the process for 19
            # minutes with no CPU, no sockets and no error to show for it.
            for fut in as_completed(futs, timeout=PARSE_TIMEOUT):
                p = futs[fut]
                try:
                    n, w, _ = fut.result()
                    rows_all += n
                    pq_all += w
                    n_done += 1
                except Exception as e:
                    n_fail += 1
                    log(f"  parse-fail {type(e).__name__}: {os.path.basename(p)[:44]} :: {str(e)[:90]}")
                finally:
                    # Any settled parse is forward motion, success included. Only
                    # the failure path stamped before, which was survivable while
                    # small files dominated: a batch downloaded often enough to
                    # keep the clock fresh. It stops being survivable at the tail,
                    # where todo is sorted small-first so only multi-GB solo
                    # parses remain -- nothing downloads, nothing fails, and a
                    # parse legitimately running longer than PROGRESS_TIMEOUT
                    # looks exactly like a wedge. The watchdog then kills it
                    # mid-parse and the restart repeats it forever.
                    mark_progress()
                    if os.path.exists(p):
                        os.remove(p)      # discard raw regardless

        # Concurrency alone is not a memory bound -- N workers on N multi-GB files
        # is what jetsam killed twice. Cap by input size too: anything genuinely
        # large parses alone, so peak footprint tracks one file, not PARSE_WORKERS.
        #
        # Workers are also recycled every few files. A 0.41 GB CSV drives a worker
        # to ~2 GB RSS and CPython does not return that to the OS, so long-lived
        # workers ratchet upward until the machine has nothing left to give.
        big = [p for p in paths if os.path.getsize(p) > SOLO_PARSE_BYTES]
        small = [p for p in paths if p not in set(big)]
        if small:
            with ProcessPoolExecutor(max_workers=PARSE_WORKERS) as ex:
                collect({ex.submit(_worker, p, PQ, True): p for p in small})
        for p in big:
            log(f"  solo parse {os.path.getsize(p)/1e9:.1f} GB {os.path.basename(p)[:44]}")
            with ProcessPoolExecutor(max_workers=1) as ex:
                collect({ex.submit(_worker, p, PQ, True): p})
        log(f"  [{n_done} done, {n_fail} failed] {rows_all:,} rows -> {pq_all/1e9:.2f} GB parquet")

    cap = BATCH_GB * 1e9
    for rec in todo:
        b = sizes.get(rec["url"], 300_000_000)          # assume ~median when unknown
        if b > cap:                                     # oversized: run it alone
            flush(batch); batch, spent = [], 0
            log(f"  oversized {b/1e9:.1f} GB -> solo batch")
            flush([rec])
            continue
        if spent + b > cap or len(batch) >= 40:
            flush(batch); batch, spent = [], 0
        batch.append(rec); spent += b
    flush(batch)

    log(f"DONE {n_done} facilities | {rows_all:,} rows | {pq_all/1e9:.2f} GB parquet | {n_fail} failed")
