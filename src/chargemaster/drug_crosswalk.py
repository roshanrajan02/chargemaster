"""Map Synthea's RxNorm drug codes to NDCs, then to real hospital prices.

This path needs no license. RxNav (NLM) publishes RXCUI -> NDC freely, and
hospital MRFs carry NDC-coded rows directly, so Synthea's medications can be
priced against real negotiated rates without touching UMLS or CPT.

Procedures are the licensed problem; drugs are not.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CACHE = os.path.join(BASE, "crosswalk", "rxcui_to_ndc.json")
UA = {"User-Agent": "chargemaster/0.1 (research; contact via repo)"}


def rxnav_ndcs(rxcui: str, retries: int = 3) -> list[str]:
    """RXCUI -> list of NDCs. Public NLM endpoint, no key required."""
    url = f"https://rxnav.nlm.nih.gov/REST/rxcui/{rxcui}/ndcs.json"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
            return d.get("ndcGroup", {}).get("ndcList", {}).get("ndc", []) or []
        except Exception:
            if attempt == retries - 1:
                return []
            time.sleep(1.5 * (attempt + 1))
    return []


def normalize_ndc(ndc: str) -> set[str]:
    """NDCs appear in several punctuations/lengths. Emit plausible variants.

    RxNav returns 11-digit unpunctuated. MRFs use 11-digit, 10-digit, and
    hyphenated 5-4-2 / 5-3-2 / 4-4-2 forms interchangeably.
    """
    d = "".join(ch for ch in ndc if ch.isdigit())
    out = {d}
    if len(d) == 11:
        out |= {
            f"{d[0:5]}-{d[5:9]}-{d[9:11]}",
            f"{d[0:5]}{d[5:9]}{d[9:11]}",
            d.lstrip("0"),
        }
    return {x for x in out if x}


def build(rxcuis: list[str], workers: int = 6) -> dict[str, list[str]]:
    cache = {}
    if os.path.exists(CACHE):
        cache = json.load(open(CACHE))
    todo = [c for c in rxcuis if c not in cache]
    print(f"{len(cache)} cached, {len(todo)} to fetch from RxNav", flush=True)

    def one(c):
        return c, rxnav_ndcs(c)

    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for i, (c, ndcs) in enumerate(ex.map(one, todo), 1):
                cache[c] = ndcs
                if i % 25 == 0:
                    print(f"  {i}/{len(todo)}", flush=True)
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(cache, open(CACHE, "w"), indent=1)
    return cache


if __name__ == "__main__":
    import duckdb

    con = duckdb.connect()
    meds = con.execute(f"""
        select CODE::VARCHAR rxcui, any_value(DESCRIPTION) descr, count(*) n
        from read_csv_auto('{BASE}/data/synthea_pop/csv/medications.csv')
        group by 1 order by n desc
    """).fetchall()
    print(f"Synthea distinct drugs: {len(meds)}\n")

    cache = build([m[0] for m in meds])
    mapped = sum(1 for m in meds if cache.get(m[0]))
    vol_tot = sum(m[2] for m in meds)
    vol_mapped = sum(m[2] for m in meds if cache.get(m[0]))
    print(f"\nRXCUI -> NDC coverage")
    print(f"  by distinct drug : {mapped}/{len(meds)}  ({100*mapped/len(meds):.1f}%)")
    print(f"  by volume        : {vol_mapped:,}/{vol_tot:,}  ({100*vol_mapped/vol_tot:.1f}%)")

    unmapped = [(m[1][:56], m[2]) for m in meds if not cache.get(m[0])][:8]
    if unmapped:
        print("\n  highest-volume unmapped:")
        for d, n in unmapped:
            print(f"    {n:>6,}  {d}")

    # Which of those NDCs actually appear in the hospital price data?
    pq = f"{BASE}/data/parquet/*.parquet"
    if len(os.listdir(f"{BASE}/data/parquet")) == 0:
        sys.exit(0)
    all_ndcs = set()
    for c, ndcs in cache.items():
        for n in ndcs:
            all_ndcs |= normalize_ndc(n)
    print(f"\nNDC variants to match: {len(all_ndcs):,}")
    con.execute("create temp table want(ndc varchar)")
    con.executemany("insert into want values (?)", [(x,) for x in all_ndcs])
    hit = con.execute(f"""
        select count(*) rows_, count(distinct p.code) codes_, count(distinct p.hospital_name) hosp
        from '{pq}' p join want w
          on replace(replace(p.code,'-',''),' ','') = replace(w.ndc,'-','')
        where p.code_type='NDC' and p.negotiated_dollar is not null
    """).fetchone()
    print(f"matched in price data: {hit[0]:,} priced rows | {hit[1]:,} distinct NDCs | {hit[2]} hospitals")
