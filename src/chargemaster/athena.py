"""SNOMED -> CPT/HCPCS via the OHDSI vocabulary, replacing the UTS crosswalk.

The UTS attempt (snomed_crosswalk.py) mapped 17 of 406 codes, 0.7% of procedure
volume, and a positive control confirmed the cause was the source rather than
the code: 30 of the top 30 codes by volume returned no CPT candidate at all.
UMLS CUI-sharing records that two vocabularies describe the same concept. It was
never built to answer "what does this bill as".

OHDSI's mapping was. CPT4 and HCPCS concepts carry curated 'Maps to' edges
pointing at standard SNOMED concepts, so traversing them backwards from a SNOMED
code yields the billing codes a human asserted correspond to it.

Two structural details this handles that a naive reverse join misses:

  * Synthea's SNOMED code may itself be non-standard. Then it has no inbound
    edges and looks unmappable, when in fact it maps forward to a standard
    SNOMED concept that does. Resolve to standard first, then traverse back.
  * Athena ships both directions of every edge ('Maps to' and its inverse
    'Mapped from'). Using only one silently halves what you find, because
    which direction is populated is not guaranteed uniform across vocabularies.

Deliberately NOT handled: MS-DRG. There is no mapping from a procedure code to
a DRG and there cannot be -- a DRG is the output of a grouper over an entire
admission. Inpatient stays need line-item pricing or a real grouper.

Usage:
    python src/chargemaster/athena.py /path/to/extracted/athena
"""

from __future__ import annotations

import csv
import json
import os
import sys
from collections import Counter

import duckdb

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chargemaster.store import BASE  # noqa: E402

OUT = os.path.join(BASE, "crosswalk", "snomed_to_billing_athena.json")
SYN = os.path.join(BASE, "data", "synthea_pop", "csv")
TARGETS = ("CPT4", "HCPCS")
REQUIRED = ("CONCEPT.csv", "CONCEPT_RELATIONSHIP.csv")


def synthea_volume() -> dict[str, dict]:
    """Distinct SNOMED codes with row counts, so coverage can be volume-weighted.

    Coverage by distinct code understates how much of the population is
    priceable; coverage by volume is the number that describes patients.
    """
    out: dict[str, dict] = {}
    for fname in ("procedures.csv", "encounters.csv"):
        path = os.path.join(SYN, fname)
        if not os.path.exists(path):
            continue
        with open(path, newline="") as fh:
            for row in csv.DictReader(fh):
                code = (row.get("CODE") or "").strip()
                if not code:
                    continue
                e = out.setdefault(code, {"n": 0, "description": row.get("DESCRIPTION", "")})
                e["n"] += 1
    return out


def check_cpt4_populated(con, vocab: str) -> None:
    """CPT4 ships without names until cpt4.jar is run with a UMLS key.

    Worth failing loudly on: the join still 'works' with empty names and every
    downstream table silently loses its human-readable side.
    """
    n = con.sql(f"""
        SELECT count(*) FROM read_csv('{vocab}/CONCEPT.csv', delim='\t', header=true,
                                      quote='', all_varchar=true)
        WHERE vocabulary_id = 'CPT4'
    """).fetchone()[0]
    if n == 0:
        print("WARNING: no CPT4 rows found. Did the download include CPT4?")
        return
    named = con.sql(f"""
        SELECT count(*) FROM read_csv('{vocab}/CONCEPT.csv', delim='\t', header=true,
                                      quote='', all_varchar=true)
        WHERE vocabulary_id = 'CPT4' AND coalesce(trim(concept_name), '') <> ''
    """).fetchone()[0]
    print(f"CPT4: {n:,} concepts, {named:,} with names")
    if named < n * 0.5:
        print("WARNING: most CPT4 names are blank -- run Athena's cpt4.jar with your")
        print("         UMLS API key to populate them before relying on descriptions.")


def build(vocab: str) -> None:
    for f in REQUIRED:
        if not os.path.exists(os.path.join(vocab, f)):
            sys.exit(f"missing {f} in {vocab}")

    con = duckdb.connect()
    con.execute("SET memory_limit='6GB'")
    concept = (f"read_csv('{vocab}/CONCEPT.csv', delim='\t', header=true, "
               f"quote='', all_varchar=true)")
    rel = (f"read_csv('{vocab}/CONCEPT_RELATIONSHIP.csv', delim='\t', header=true, "
           f"quote='', all_varchar=true)")

    check_cpt4_populated(con, vocab)

    vol = synthea_volume()
    con.execute("CREATE TABLE syn (code VARCHAR, n BIGINT)")
    con.executemany("INSERT INTO syn VALUES (?, ?)",
                    [(c, v["n"]) for c, v in vol.items()])

    targets = "', '".join(TARGETS)
    con.execute(f"""
        CREATE TABLE cw AS
        WITH src AS (      -- Synthea's SNOMED code -> its concept row
            SELECT s.code AS syn_code, s.n, c.concept_id, c.standard_concept
            FROM syn s
            JOIN {concept} c
              ON c.concept_code = s.code AND c.vocabulary_id = 'SNOMED'
             AND c.invalid_reason IS NULL
        ),
        std AS (           -- non-standard SNOMED resolves forward to standard
            SELECT src.syn_code, src.n,
                   coalesce(r.concept_id_2, src.concept_id) AS std_id
            FROM src
            LEFT JOIN {rel} r
              ON r.concept_id_1 = src.concept_id
             AND r.relationship_id = 'Maps to'
             AND r.invalid_reason IS NULL
             AND src.standard_concept IS DISTINCT FROM 'S'
        ),
        edges AS (         -- both directions; Athena populates each separately
            SELECT concept_id_1 AS billing_id, concept_id_2 AS snomed_id
            FROM {rel}
            WHERE relationship_id = 'Maps to' AND invalid_reason IS NULL
            UNION
            SELECT concept_id_2 AS billing_id, concept_id_1 AS snomed_id
            FROM {rel}
            WHERE relationship_id = 'Mapped from' AND invalid_reason IS NULL
        )
        SELECT DISTINCT std.syn_code, std.n,
               b.concept_code AS billing_code, b.vocabulary_id, b.concept_name
        FROM std
        JOIN edges e ON e.snomed_id = std.std_id
        JOIN {concept} b
          ON b.concept_id = e.billing_id
         AND b.vocabulary_id IN ('{targets}')
         AND b.invalid_reason IS NULL
    """)

    # Record which vocabulary release produced these mappings. A crosswalk is a
    # dated artifact, not a fact: OHDSI revises 'Maps to' edges between releases,
    # so a rate attributed to a SNOMED code is only reproducible if the version
    # that made the link is recorded next to it. Same rule as source_dim carrying
    # the MRF URL behind every published figure.
    versions = {}
    vfile = os.path.join(vocab, "VOCABULARY.csv")
    if os.path.exists(vfile):
        for r in con.sql(f"""
            SELECT vocabulary_id, vocabulary_version FROM read_csv('{vfile}',
                   delim='\t', header=true, quote='', all_varchar=true)
            WHERE vocabulary_id IN ('SNOMED', 'CPT4', 'HCPCS')
        """).fetchall():
            versions[r[0]] = r[1]
        print("vocabulary versions:", versions)
    else:
        print("WARNING: no VOCABULARY.csv -- mappings will not carry a version")

    rows = con.sql("SELECT syn_code, billing_code, vocabulary_id, concept_name FROM cw").fetchall()
    out: dict[str, dict] = {"_meta": {"vocabulary_versions": versions,
                                      "source": os.path.basename(vocab.rstrip("/"))}}
    for syn_code, billing_code, vocab_id, name in rows:
        e = out.setdefault(syn_code, {"code": syn_code,
                                      "n": vol.get(syn_code, {}).get("n", 0),
                                      "description": vol.get(syn_code, {}).get("description", ""),
                                      "cpt": [], "hcpcs": []})
        key = "cpt" if vocab_id == "CPT4" else "hcpcs"
        e[key].append({"code": billing_code, "name": name})

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh)

    mapped = {k: v for k, v in out.items() if k != "_meta"}
    total_vol = sum(v["n"] for v in vol.values())
    mapped_vol = sum(v["n"] for v in mapped.values())
    ambiguous = sum(1 for v in mapped.values() if len(v["cpt"]) + len(v["hcpcs"]) > 1)
    per_vocab = Counter()
    for v in mapped.values():
        if v["cpt"]:
            per_vocab["CPT4"] += 1
        if v["hcpcs"]:
            per_vocab["HCPCS"] += 1

    print(f"\nmapped {len(mapped)}/{len(vol)} distinct codes "
          f"({100*len(mapped)/max(len(vol),1):.1f}%)")
    print(f"volume covered {mapped_vol:,}/{total_vol:,} rows "
          f"({100*mapped_vol/max(total_vol,1):.1f}%)")
    print(f"of mapped codes, {ambiguous} have >1 candidate and need a human ruling")
    print("by vocabulary:", dict(per_vocab))
    print(f"\nUTS baseline was 17 codes / 0.7% volume -- compare before trusting either")
    print(f"written to {OUT}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__.strip().splitlines()[-1])
    build(os.path.abspath(sys.argv[1]))
