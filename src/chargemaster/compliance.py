"""Build the compliance dataset: who actually publishes usable price data.

A byproduct of collection, but a genuine public good. GAO (GAO-25-106995) found
CMS lacks visibility into whether published files are complete and accurate;
roughly 40% of hospitals are estimated non-compliant. This measures it directly
from what we could and could not retrieve.

Every category is separated deliberately, because they are NOT the same thing and
conflating them inflates non-compliance:

  ok            -- cms-hpt.txt published, mrf-url present, file retrievable
  no_mrf_url    -- discovery file exists but names no machine-readable file
  http_error    -- nothing at the CMS-mandated location
  unreachable   -- domain does not resolve (often a defunct or merged system)
  blocked       -- WAF refuses automated access; arguably a 45 CFR 180.50
                   violation ("without any other impediment") but only when a
                   human browser is also refused

Automated probing alone overstated non-compliance 5x in this project. That
caveat ships with the data.
"""

from __future__ import annotations

import collections
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chargemaster.store import BASE  # noqa: E402

T = os.path.join(BASE, "data", "transparency")
OUT = os.path.join(BASE, "data", "agg")


def load(name: str):
    p = os.path.join(T, name)
    return json.load(open(p)) if os.path.exists(p) else []


def build() -> None:
    os.makedirs(OUT, exist_ok=True)
    systems: dict[str, dict] = {}

    for fname in ("discovery_txwa.json", "discovery_national.json"):
        for r in load(fname):
            s = systems.setdefault(r["system"], {
                "system": r["system"], "domain": r["domain"], "status": r["status"],
                "n_facilities": 0, "note": r.get("note", ""),
            })
            s["status"] = r["status"]
            s["n_facilities"] = max(s["n_facilities"], len(r.get("mrf_urls", [])))

    # retrieval outcomes per URL
    manifest = {r["url"]: r for r in load("all_mrf_manifest.json")}
    manifest.update({r["url"]: r for r in load("new_manifest.json")})

    per_system = collections.defaultdict(lambda: {"urls": 0, "reachable": 0, "dead": 0, "bytes": 0})
    for r in load("national_mrf_urls.json"):
        sysname = r["refs"][0]["system"]
        m = manifest.get(r["url"], {})
        d = per_system[sysname]
        d["urls"] += 1
        if m.get("http") == 200:
            d["reachable"] += 1
            d["bytes"] += m.get("bytes") or 0
        elif m.get("http"):
            d["dead"] += 1

    rows = []
    for name, s in systems.items():
        d = per_system.get(name, {})
        urls = d.get("urls", 0)
        reach = d.get("reachable", 0)
        rows.append({
            **s,
            "urls_published": urls,
            "urls_reachable": reach,
            "urls_dead": d.get("dead", 0),
            "pct_reachable": round(100 * reach / urls, 1) if urls else None,
            "total_gb": round(d.get("bytes", 0) / 1e9, 2),
        })

    # human-verified hard blocks
    manual = load("manual_discovery.json") or {}
    blocked = {b["system"] for b in (manual.get("confirmed_inaccessible") or [])}
    for r in rows:
        if r["system"] in blocked:
            r["status"] = "blocked_verified"

    rows.sort(key=lambda r: -(r["urls_published"] or 0))
    with open(os.path.join(OUT, "compliance.json"), "w") as fh:
        json.dump(rows, fh, indent=1)

    # ---- summary ------------------------------------------------------------
    by_status = collections.Counter(r["status"] for r in rows)
    tot_urls = sum(r["urls_published"] for r in rows)
    tot_reach = sum(r["urls_reachable"] for r in rows)
    tot_dead = sum(r["urls_dead"] for r in rows)

    print(f"systems probed        : {len(rows)}")
    for k, v in by_status.most_common():
        print(f"  {k:<20} {v:>4}")
    print(f"\nfacility URLs published : {tot_urls:,}")
    print(f"  retrievable           : {tot_reach:,} ({100*tot_reach/max(tot_urls,1):.1f}%)")
    print(f"  dead links            : {tot_dead:,} ({100*tot_dead/max(tot_urls,1):.1f}%)")

    worst = [r for r in rows if r["urls_published"] >= 5 and (r["pct_reachable"] or 100) < 60]
    if worst:
        print("\nSYSTEMS PUBLISHING MOSTLY DEAD LINKS (>=5 URLs, <60% retrievable)")
        for r in sorted(worst, key=lambda x: x["pct_reachable"] or 0)[:10]:
            print(f"  {r['pct_reachable']:>5.1f}%  {r['urls_dead']:>4} dead of {r['urls_published']:>4}"
                  f"   {r['system'][:44]}")

    big = sorted(rows, key=lambda r: -(r["total_gb"] or 0))[:6]
    print("\nLARGEST PUBLISHERS BY VOLUME (a usability problem in itself)")
    for r in big:
        print(f"  {r['total_gb']:>8.1f} GB  {r['urls_reachable']:>4} files  {r['system'][:44]}")


if __name__ == "__main__":
    build()
