"""Fetch Houston-metro hospital MRFs discovered by discover.py.

Surveys sizes first (HEAD), then downloads under a budget. Many systems publish
nationally, so facilities are filtered to the Houston metro by location name.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import re
import urllib.error
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
OUT = "data/transparency/houston"

# Houston metro municipalities and facility names.
HOUSTON_HINTS = [
    "houston", "katy", "sugar land", "baytown", "willowbrook", "clear lake",
    "conroe", "pearland", "the woodlands", "woodlands", "cypress", "memorial city",
    "greater heights", "kingwood", "tomball", "spring", "humble", "friendswood",
    "alvin", "texas city", "league city", "angleton", "pasadena", "southwest",
    "northeast", "ben taub", "lyndon b johnson", "md anderson", "texas children",
    "woman's hospital of texas", "texas orthopedic", "menninger", "st. luke",
    "st luke", "sugarland", "atascocita", "deer park", "webster", "stafford",
]
EXCLUDE = ["north austin", "austin", "arizona", "little rock", "broken arrow",
           "huntington", "muskogee", "round rock", "san antonio", "dallas",
           "california", "nevada", "nebraska", "kentucky", "tennessee", "ohio",
           "washington", "colorado", "minnesota", "iowa", "utah", "north dakota"]


def is_houston(name: str) -> bool:
    n = name.lower()
    if any(x in n for x in EXCLUDE):
        return False
    return any(x in n for x in HOUSTON_HINTS)


def head(url: str) -> tuple[int | None, int | None, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            cl = r.headers.get("Content-Length")
            return r.getcode(), int(cl) if cl else None, r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, None, ""
    except Exception:
        return None, None, ""


def candidates() -> list[tuple[str, str, str]]:
    """(system, location, url) for Houston-metro facilities."""
    out = []
    for r in json.load(open("data/transparency/discovery.json")):
        if r["status"] != "ok":
            continue
        locs, urls = r["locations"], r["mrf_urls"]
        # pad so zip lines up when counts differ
        locs = locs + [""] * (len(urls) - len(locs))
        for loc, url in zip(locs, urls):
            label = loc or r["system"]
            if is_houston(label):
                out.append((r["system"], label.strip(), url))
    return out


def safe_name(system: str, loc: str, url: str) -> str:
    ext = re.sub(r"\?.*$", "", url).rsplit(".", 1)[-1].lower()
    if ext not in {"csv", "json", "zip", "xlsx", "xls"}:
        ext = "bin"
    base = re.sub(r"[^a-z0-9]+", "_", f"{system}_{loc}".lower()).strip("_")[:90]
    return f"{base}.{ext}"


def download(url: str, path: str) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=900) as r, open(path, "wb") as fh:
        n = 0
        while chunk := r.read(1 << 20):
            fh.write(chunk)
            n += len(chunk)
    return n


if __name__ == "__main__":
    import sys

    os.makedirs(OUT, exist_ok=True)
    cands = candidates()
    print(f"{len(cands)} Houston-metro facilities identified\n")

    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        sizes = list(ex.map(lambda c: head(c[2]), cands))

    rows = []
    for (system, loc, url), (code, size, ctype) in zip(cands, sizes):
        rows.append({"system": system, "location": loc, "url": url,
                     "http": code, "bytes": size, "content_type": ctype})
    rows.sort(key=lambda r: -(r["bytes"] or 0))

    total = sum(r["bytes"] or 0 for r in rows)
    for r in rows:
        mb = f"{r['bytes']/1e6:8.1f} MB" if r["bytes"] else "       ? "
        print(f"  {mb}  [{r['http']}] {r['location'][:46]:48s} {r['content_type'][:28]}")
    print(f"\nKnown total: {total/1e9:.2f} GB across {len(rows)} files")

    json.dump(rows, open("data/transparency/houston_manifest.json", "w"), indent=2)

    if "--download" in sys.argv:
        cap = int(os.environ.get("MAX_MB", "400")) * 1_000_000
        got = 0
        for r in rows:
            if r["http"] != 200:
                continue
            if r["bytes"] and r["bytes"] > cap:
                print(f"  SKIP (>{cap/1e6:.0f}MB) {r['location'][:50]}")
                continue
            path = os.path.join(OUT, safe_name(r["system"], r["location"], r["url"]))
            if os.path.exists(path):
                continue
            try:
                n = download(r["url"], path)
                got += n
                print(f"  OK {n/1e6:8.1f} MB  {r['location'][:50]}")
            except Exception as e:
                print(f"  FAIL {r['location'][:44]}: {type(e).__name__}")
        print(f"\nDownloaded {got/1e9:.2f} GB")
