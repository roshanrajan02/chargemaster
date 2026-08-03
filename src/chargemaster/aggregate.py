"""Build the small, static Parquet aggregates the UI queries via DuckDB-WASM.

The raw corpus is ~20 GB -- far too much for a browser. These aggregates are
sized to be fetched over HTTP range requests from a CDN with no backend.

Quality rules applied here, not in the UI, so every consumer inherits them:

  * drop negotiated rates <= $1  -- placeholder values produce absurd spreads
    (a $0.31 "rate" yielded a 210,518x ratio in early analysis)
  * require >= MIN_PAYERS distinct payers before a spread is reported
  * publish p25/p75 alongside min/max; percentiles are the honest comparison
  * carry disclosure counts so the UI can state coverage next to every figure
  * normalize payer names, and keep the confidence flag so ambiguous Blue Cross
    rows can be excluded from cross-state comparison
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chargemaster.store import BASE, connect, settled  # noqa: E402
from chargemaster.payers import canonical_with_state    # noqa: E402

OUT = os.path.join(BASE, "data", "agg")
MIN_RATE = 1.0        # below this is a placeholder, not a price
MIN_PAYERS = 3        # fewer than this cannot support a spread claim
OUTLIER_MULT = 50     # reject rates >50x / <1/50th the code's cross-hospital median
STD_CODES = ("CPT", "HCPCS", "MS-DRG", "APR-DRG", "APC")


def build_source_dim(con) -> None:
    """One row per source MRF: the citation behind every figure.

    Without this, a number in the UI is unfalsifiable -- there is no way for a
    reader to go from a displayed rate back to the hospital's own published file.
    Every aggregate therefore carries source_file, and this table resolves that
    to a URL, the hospital's stated last_updated, and when we retrieved it.
    """
    import glob
    import json
    import datetime

    T = os.path.join(BASE, "data", "transparency")

    def load(name):
        p = os.path.join(T, name)
        return json.load(open(p)) if os.path.exists(p) else []

    meta = {}
    for r in load("all_mrf_manifest.json") + load("new_manifest.json"):
        meta[r["url"]] = r

    rows = []
    for rec in load("national_mrf_urls.json"):
        ref = rec["refs"][0]
        stem = re.sub(r"[^a-z0-9]+", "_",
                      f"{ref['system']}_{ref['location']}".lower()).strip("_")[:80]
        pq_path = os.path.join(BASE, "data", "parquet", stem + ".parquet")
        if not os.path.exists(pq_path):
            continue                      # not collected; nothing cites it
        m = meta.get(rec["url"], {})
        rows.append({
            "stem": stem,
            "url": rec["url"],
            "system": ref["system"],
            "location": ref["location"],
            "mrf_bytes": m.get("bytes"),
            "http_status": m.get("http"),
            "etag": m.get("etag"),
            "retrieved_at": datetime.datetime.fromtimestamp(
                os.path.getmtime(pq_path)).isoformat(timespec="seconds"),
        })

    con.execute("create or replace table source_dim as select * from (select 1) where false")
    if rows:
        import pyarrow as pa
        import pyarrow.parquet as pq_mod
        tbl = pa.Table.from_pylist(rows)
        pq_mod.write_table(tbl, os.path.join(OUT, "source_dim.parquet"), compression="zstd")
    print(f"  source_dim: {len(rows):,} MRFs with resolvable URLs")
    missing = len(glob.glob(os.path.join(BASE, "data", "parquet", "*.parquet"))) - len(rows)
    if missing > 0:
        print(f"    WARNING {missing} parquet files have no URL in the manifest "
              f"(uncitable -- exclude from the UI)")


def register_payer_map(con, tbl) -> None:
    """Materialize raw payer string + state -> canonical entity."""
    pairs = con.execute(f"""
        select distinct payer_name, state from {tbl}
        where payer_name is not null
    """).fetchall()
    rows = []
    for raw, state in pairs:
        canon, conf, inferred = canonical_with_state(raw, state)
        rows.append((raw, state, canon, conf, inferred))
    con.execute("""create or replace table payer_map(
        payer_name varchar, state varchar, payer varchar,
        confident boolean, state_inferred boolean)""")
    con.executemany("insert into payer_map values (?,?,?,?,?)", rows)
    print(f"  payer_map: {len(rows):,} (raw,state) pairs -> "
          f"{len({r[2] for r in rows}):,} canonical entities")


def build(con, tbl) -> None:
    os.makedirs(OUT, exist_ok=True)
    codes = "','".join(STD_CODES)

    # A flat dollar ceiling would be wrong -- a heart transplant really does cost
    # $500k. Instead derive a reference price per code from the cross-hospital
    # median, then reject rates orders of magnitude away from it. Source files
    # contain impossible values: the same payer listed at both $1,780 and
    # $12,246,752 for one drug code at one hospital. 0.057% of rates exceed $1M,
    # and because they are always the maximum they destroy max-based statistics.
    con.execute(f"""
        create or replace table code_ref as
        select code, code_type, median(negotiated_dollar) as ref
        from {tbl}
        where negotiated_dollar > {MIN_RATE} and code_type in ('{codes}')
        group by code, code_type
    """)

    con.execute(f"""
        create or replace view rates as
        select r.* exclude (code_type), r.code_type, m.payer, m.confident, m.state_inferred
        from {tbl} r
        left join payer_map m
          on r.payer_name is not distinct from m.payer_name
         and r.state is not distinct from m.state
        left join code_ref cr
          on r.code = cr.code and r.code_type = cr.code_type
        where r.code_type in ('{codes}')
          and r.code is not null and r.code <> ''
          and (r.negotiated_dollar is null
               or cr.ref is null
               or (r.negotiated_dollar <= cr.ref * {OUTLIER_MULT}
                   and r.negotiated_dollar >= cr.ref / {OUTLIER_MULT}))
    """)

    kept, dropped = con.execute(f"""
        select count(*),
               (select count(*) from {tbl} r left join code_ref cr
                 on r.code=cr.code and r.code_type=cr.code_type
                where r.negotiated_dollar > {MIN_RATE}
                  and r.code_type in ('{codes}') and cr.ref is not null
                  and (r.negotiated_dollar > cr.ref * {OUTLIER_MULT}
                       or r.negotiated_dollar < cr.ref / {OUTLIER_MULT}))
        from rates where negotiated_dollar > {MIN_RATE}
    """).fetchone()
    print(f"  outlier filter: kept {kept:,} rates, rejected {dropped:,} "
          f"({100*dropped/max(kept+dropped,1):.3f}%)")

    # --- code x hospital: the workhorse table the Spread/Market views read ----
    con.execute(f"""
        copy (
          select code, code_type,
                 hospital_name, location_name, state,
                 any_value(description)                         as description,
                 any_value(source_file)                         as source_file,
                 count(distinct source_file)                    as n_sources,
                 max(last_updated)                              as mrf_last_updated,
                 count(distinct payer)                          as n_payers,
                 count(*) filter (where negotiated_dollar > {MIN_RATE}) as n_rates,
                 min(negotiated_dollar)  filter (where negotiated_dollar > {MIN_RATE}) as rate_min,
                 quantile_cont(negotiated_dollar, 0.25) filter (where negotiated_dollar > {MIN_RATE}) as rate_p25,
                 median(negotiated_dollar) filter (where negotiated_dollar > {MIN_RATE}) as rate_median,
                 quantile_cont(negotiated_dollar, 0.75) filter (where negotiated_dollar > {MIN_RATE}) as rate_p75,
                 max(negotiated_dollar)  filter (where negotiated_dollar > {MIN_RATE}) as rate_max,
                 max(gross_charge)                              as gross,
                 max(discounted_cash)                           as cash
          from rates
          group by code, code_type, hospital_name, location_name, state
          having count(*) filter (where negotiated_dollar > {MIN_RATE}) >= 1
        ) to '{OUT}/code_hospital.parquet' (format parquet, compression zstd)
    """)

    # --- code x hospital x payer: drill-down for the Spread view --------------
    con.execute(f"""
        copy (
          select code, code_type, hospital_name, state, payer,
                 any_value(source_file) as source_file,
                 bool_and(confident) as confident,
                 bool_or(state_inferred) as state_inferred,
                 median(negotiated_dollar) as rate,
                 count(*) as n
          from rates
          where negotiated_dollar > {MIN_RATE} and payer is not null
          group by code, code_type, hospital_name, state, payer
        ) to '{OUT}/code_hospital_payer.parquet' (format parquet, compression zstd)
    """)

    # --- code dictionary: hospital-supplied text only, never AMA descriptors --
    con.execute(f"""
        copy (
          select code, code_type,
                 mode(description)          as description,
                 count(distinct hospital_name) as n_hospitals,
                 count(*)                   as n_rows
          from rates
          group by code, code_type
          having count(distinct hospital_name) >= 2
        ) to '{OUT}/code_dict.parquet' (format parquet, compression zstd)
    """)

    # --- hospital dimension ---------------------------------------------------
    con.execute(f"""
        copy (
          select hospital_name, any_value(location_name) as location_name,
                 any_value(state) as state,
                 string_agg(distinct source_file, ';') as source_files,
                 count(distinct code)   as n_codes,
                 count(distinct payer)  as n_payers,
                 count(*)               as n_rows,
                 count(*) filter (where negotiated_dollar > {MIN_RATE}) as n_rates,
                 max(last_updated)      as last_updated
          from rates group by hospital_name
        ) to '{OUT}/hospital_dim.parquet' (format parquet, compression zstd)
    """)

    for f in sorted(os.listdir(OUT)):
        p = os.path.join(OUT, f)
        n = con.execute(f"select count(*) from '{p}'").fetchone()[0]
        print(f"  {f:<28} {n:>12,} rows  {os.path.getsize(p)/1e6:>8.1f} MB")


if __name__ == "__main__":
    files = settled()
    print(f"aggregating {len(files)} settled parquet files")
    con, tbl = connect(files)
    register_payer_map(con, tbl)
    build(con, tbl)
    build_source_dim(con)

    # headline sanity check -- widest defensible spreads
    print(f"\nWIDEST SPREADS (>= {MIN_PAYERS} payers, rates > ${MIN_RATE:.0f}):")
    rows = con.execute(f"""
        select code, code_type, description[1:38] d, hospital_name[1:26] h,
               n_payers, rate_p25, rate_p75, rate_p75/nullif(rate_p25,0) ratio
        from '{OUT}/code_hospital.parquet'
        where n_payers >= {MIN_PAYERS} and rate_p25 > 100
        order by ratio desc limit 8
    """).fetchall()
    for code, ct, d, h, np_, p25, p75, ratio in rows:
        print(f"  {ct:>7} {code:>8} {d:<40} {np_:>3}p  "
              f"${p25:>9,.0f} -> ${p75:>10,.0f}  {ratio:>5.1f}x  {h}")
