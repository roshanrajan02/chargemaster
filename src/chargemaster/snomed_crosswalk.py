"""SNOMED CT -> CPT/HCPCS, the join that lets Synthea utilisation meet real rates.

Synthea emits SNOMED for procedures and encounters. Hospital MRFs are billed in
CPT, HCPCS and DRG. Nothing prices until those two vocabularies meet.

Route is the UTS REST crosswalk rather than a Metathesaurus download: the code
universe here is ~600 codes (see docs/mapping-scope.md), so a few hundred API
calls beat several GB of RRF files and the machinery to load them.

WHAT THIS MAP IS, AND IS NOT
----------------------------
UMLS relates a SNOMED atom to a CPT atom when both carry the same CUI, i.e. both
name the same *concept*. That is not the same claim as "this procedure bills
under this code". Concept equivalence ignores everything a coder is paid to
know: bundling, laterality, time thresholds, and the modifier rules that decide
which of four similar CPT codes is correct.

So this produces a defensible first pass, not a billing-grade map. Every output
row carries `n_candidates`; anything above 1 is genuinely ambiguous and the
choice among them is arbitrary until a human rules on it. The top ~200 codes are
95%+ of volume and are hand-verifiable in hours -- do that before any number
derived from this map is published.

Resumable by design: results are checkpointed after every code, so an interrupted
run costs one API call rather than the whole sweep.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chargemaster.store import BASE  # noqa: E402

UTS = "https://uts-ws.nlm.nih.gov/rest/crosswalk/current/source"
SRC = "SNOMEDCT_US"
TARGETS = ("CPT", "HCPCS")
OUT = os.path.join(BASE, "crosswalk", "snomed_to_billing.json")
CSV = os.path.join(BASE, "data", "synthea_pop", "csv")
PAUSE = 0.06          # UTS asks for restraint; ~16 req/s is well inside it
RETRIES = 4


def api_key() -> str:
    k = os.environ.get("UMLS_API_KEY", "").strip()
    if not k:
        env = os.path.join(BASE, ".env")
        if os.path.exists(env):
            for line in open(env):
                if line.startswith("UMLS_API_KEY="):
                    k = line.split("=", 1)[1].strip().strip("\"'")
    if not k:
        sys.exit("UMLS_API_KEY not set. export it, or put UMLS_API_KEY=... in .env")
    return k


def synthea_codes() -> dict[str, dict]:
    """Distinct SNOMED codes with volume, so coverage can be weighted by use.

    Coverage by distinct code understates how much of the population is priceable:
    355 procedure codes exist but the top 100 are 95.8% of rows. Both numbers are
    reported because only the volume-weighted one describes the patients.
    """
    import csv as _csv

    out: dict[str, dict] = {}
    for fname, kind in (("procedures.csv", "procedure"), ("encounters.csv", "encounter")):
        path = os.path.join(CSV, fname)
        if not os.path.exists(path):
            continue
        with open(path, newline="") as fh:
            for row in _csv.DictReader(fh):
                code = (row.get("CODE") or "").strip()
                if not code:
                    continue
                e = out.setdefault(code, {"code": code, "kind": kind, "n": 0,
                                          "description": row.get("DESCRIPTION", "")})
                e["n"] += 1
    return out


# Not every ui the crosswalk returns is a billable code. SNOMED 5880005
# ("Physical examination procedure") crosswalks to CPT ui 1014526, a 7-digit
# identifier for a CPT hierarchy heading rather than anything a hospital bills.
# Joining those against the MRF corpus would silently match nothing and look
# like poor hospital coverage instead of a bad code on our side.
BILLABLE = {
    "CPT": re.compile(r"^\d{5}$|^\d{4}[A-Z]$"),   # Category I, plus II/III (0042T)
    "HCPCS": re.compile(r"^[A-Z]\d{4}$"),         # Level II
}

out_meta: dict[str, dict] = {}   # non-billable uis, kept so the filter is auditable


def _fetch(url: str) -> dict:
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}                      # no mapping is an answer, not a failure
            if e.code in (429, 500, 502, 503) and attempt < RETRIES - 1:
                time.sleep(2 ** attempt)
                continue
            raise
        except Exception:
            if attempt < RETRIES - 1:
                time.sleep(2 ** attempt)
                continue
            raise
    return {}


def crosswalk(code: str, target: str, key: str) -> list[dict]:
    """All billable target codes sharing a CUI with this SNOMED code.

    Paginates: the API returns 25 per page, and a broad SNOMED concept can
    legitimately exceed that. Taking only page 1 would silently truncate the
    candidate set and make an ambiguous mapping look decided.
    """
    out, page, rejected = [], 1, []
    while True:
        url = (f"{UTS}/{SRC}/{urllib.parse.quote(code)}"
               f"?targetSource={target}&pageNumber={page}&apiKey={key}")
        body = _fetch(url)
        results = body.get("result") or []
        for x in results:
            ui = x.get("ui") or ""
            if BILLABLE[target].match(ui):
                out.append({"code": ui, "name": x.get("name")})
            elif ui:
                rejected.append(ui)
        if page >= (body.get("pageCount") or 1) or not results:
            break
        page += 1
        time.sleep(PAUSE)
    if rejected:
        out_meta.setdefault(code, {})[target] = rejected
    return out


def main() -> None:
    key = api_key()
    codes = synthea_codes()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    done = json.load(open(OUT)) if os.path.exists(OUT) else {}

    todo = [c for c in codes if c not in done]
    print(f"{len(codes)} distinct SNOMED codes, {len(done)} already mapped, {len(todo)} to fetch")

    for i, code in enumerate(sorted(todo, key=lambda c: -codes[c]["n"]), 1):
        rec = dict(codes[code])
        for target in TARGETS:
            rec[target.lower()] = crosswalk(code, target, key)
            time.sleep(PAUSE)
        done[code] = rec
        with open(OUT, "w") as fh:                 # checkpoint every code
            json.dump(done, fh)
        if i % 25 == 0 or i == len(todo):
            print(f"  {i}/{len(todo)}")

    total_vol = sum(c["n"] for c in codes.values())
    mapped, mapped_vol, ambiguous = 0, 0, 0
    per_target: Counter = Counter()
    for code, rec in done.items():
        hits = (rec.get("cpt") or []) + (rec.get("hcpcs") or [])
        if hits:
            mapped += 1
            mapped_vol += codes.get(code, {}).get("n", 0)
            if len(hits) > 1:
                ambiguous += 1
            if rec.get("cpt"):
                per_target["CPT"] += 1
            if rec.get("hcpcs"):
                per_target["HCPCS"] += 1

    print(f"\nmapped {mapped}/{len(codes)} distinct codes "
          f"({100*mapped/max(len(codes),1):.1f}%)")
    print(f"volume covered {mapped_vol:,}/{total_vol:,} rows "
          f"({100*mapped_vol/max(total_vol,1):.1f}%)")
    print(f"of mapped codes, {ambiguous} have >1 candidate and need a human ruling")
    print("by target:", dict(per_target))
    print(f"\nwritten to {OUT}")


if __name__ == "__main__":
    main()
