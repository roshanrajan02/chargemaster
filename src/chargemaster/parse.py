"""Normalize hospital MRFs into one long-format table, streaming.

Handles the three shapes CMS template v3.0.0 actually appears in:

  * wide CSV   -- 12 id columns, gross/cash/min/max, then a repeating
                  9-column block per payer-plan (MD Anderson: 1,277 columns)
  * JSON       -- nested standard_charge_information -> standard_charges ->
                  payers_information
  * zip        -- containing either of the above

Output is one row per (item x setting x payer-plan), written to Parquet.

Two constraints drive the design:

1. Some MRFs are 1.9 GB of JSON. json.load() on those would need tens of GB of
   RAM, so anything over LARGE_JSON streams through ijson instead.
2. Total national volume is ~1 TB raw but compresses to a small fraction as
   Parquet. --discard deletes each source file once parsed, bounding peak disk
   so the whole corpus can be processed on a laptop.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sys
import zipfile
from typing import Iterator

import pyarrow as pa
import pyarrow.parquet as pq

csv.field_size_limit(1 << 31)

LARGE_JSON = 200_000_000        # stream anything above this
BATCH = 50_000                  # rows per parquet write

# Preference order when an item carries several codes. Standard codes that
# cross-walk between hospitals rank above internal ones.
CODE_RANK = {"CPT": 0, "HCPCS": 1, "MS-DRG": 2, "APR-DRG": 3, "DRG": 4,
             "APC": 5, "ICD": 6, "NDC": 7, "CDT": 8, "RC": 9, "LOCAL": 10}

SCHEMA = pa.schema([
    ("source_file", pa.string()), ("hospital_name", pa.string()),
    ("location_name", pa.string()), ("state", pa.string()),
    ("last_updated", pa.string()), ("version", pa.string()),
    ("description", pa.string()),
    ("code", pa.string()), ("code_type", pa.string()), ("all_codes", pa.string()),
    ("setting", pa.string()), ("billing_class", pa.string()),
    ("gross_charge", pa.float64()), ("discounted_cash", pa.float64()),
    ("min_charge", pa.float64()), ("max_charge", pa.float64()),
    ("payer_name", pa.string()), ("plan_name", pa.string()),
    ("negotiated_dollar", pa.float64()), ("negotiated_percentage", pa.float64()),
    ("methodology", pa.string()),
])

STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT "
             "NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())


def _f(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(str(v).replace("$", "").replace(",", "").strip())
    except ValueError:
        return None


_STR_FIELDS = {f.name for f in SCHEMA if pa.types.is_string(f.type)}


def _coerce(rec: dict) -> dict:
    """Some publishers emit arrays where the spec implies a scalar.

    CommonSpirit, for example, ships location_name as
    ['CHI Saint Joseph Health - Flaget Memorial Hospital']. Arrow rejects a list
    for a string column, so flatten before the table is built.
    """
    for k in _STR_FIELDS:
        v = rec.get(k)
        if isinstance(v, (list, tuple)):
            rec[k] = "; ".join(str(x) for x in v if x is not None) or None
        elif v is not None and not isinstance(v, str):
            rec[k] = str(v)
    return rec


def _state(addr: str) -> str | None:
    for m in re.finditer(r"\b([A-Z]{2})\b", addr or ""):
        if m.group(1) in STATES:
            return m.group(1)
    return None


def _pick_code(codes: list[tuple[str, str]]) -> tuple[str, str, str]:
    """Choose the most cross-walkable code; keep the rest for reference."""
    clean = [(c, (t or "").upper()) for c, t in codes if c]
    if not clean:
        return "", "", ""
    best = min(clean, key=lambda ct: CODE_RANK.get(ct[1], 99))
    return best[0], best[1], ";".join(f"{t}:{c}" for c, t in clean)


# --------------------------------------------------------------------------- CSV

def parse_csv(path: str, raw: io.TextIOBase) -> Iterator[dict]:
    rd = csv.reader(raw)
    try:
        meta_keys, meta_vals, hdr = next(rd), next(rd), next(rd)
    except StopIteration:
        return
    meta = dict(zip(meta_keys, meta_vals))
    hospital = meta.get("hospital_name", "")
    location = meta.get("location_name", "") or hospital
    state = _state(meta.get("hospital_address", "")) or next(
        (k.split("|")[1] for k in meta if k.startswith("license_number|")), None)
    base = {"source_file": os.path.basename(path), "hospital_name": hospital,
            "location_name": location, "state": state,
            "last_updated": meta.get("last_updated_on"), "version": meta.get("version")}

    idx = {c: i for i, c in enumerate(hdr)}
    code_slots = [(idx[f"code|{i}"], idx[f"code|{i}|type"])
                  for i in range(1, 8) if f"code|{i}" in idx and f"code|{i}|type" in idx]

    # CMS permits two CSV shapes. "Wide" repeats a 9-column block per payer-plan
    # (MD Anderson: 1,277 columns). "Tall" carries payer_name / plan_name as
    # columns with one row per payer-plan-code (Baylor Scott & White: 29 columns).
    # Handling only wide silently drops every negotiated rate from tall files.
    is_tall = "payer_name" in idx and "standard_charge|negotiated_dollar" in idx
    payer_cols = []
    for c, i in idx.items():
        m = re.match(r"standard_charge\|(.+)\|(.+)\|negotiated_dollar$", c)
        if m:
            payer, plan = m.group(1), m.group(2)
            payer_cols.append((payer, plan, i,
                               idx.get(f"standard_charge|{payer}|{plan}|negotiated_percentage"),
                               idx.get(f"standard_charge|{payer}|{plan}|methodology")))
    g, dc = idx.get("standard_charge|gross"), idx.get("standard_charge|discounted_cash")
    mn, mx = idx.get("standard_charge|min"), idx.get("standard_charge|max")
    desc, setting, bclass = idx.get("description"), idx.get("setting"), idx.get("billing_class")

    def cell(row, i):
        return row[i] if i is not None and i < len(row) else None

    if is_tall:
        P, PL = idx["payer_name"], idx.get("plan_name")
        ND = idx["standard_charge|negotiated_dollar"]
        NP = idx.get("standard_charge|negotiated_percentage")
        MT = idx.get("standard_charge|methodology")
        for row in rd:
            if len(row) < 10:
                continue
            code, ctype, allc = _pick_code([(cell(row, c), cell(row, t)) for c, t in code_slots])
            payer = cell(row, P)
            yield {**base, "description": cell(row, desc), "code": code,
                   "code_type": ctype, "all_codes": allc,
                   "setting": cell(row, setting), "billing_class": cell(row, bclass),
                   "gross_charge": _f(cell(row, g)), "discounted_cash": _f(cell(row, dc)),
                   "min_charge": _f(cell(row, mn)), "max_charge": _f(cell(row, mx)),
                   "payer_name": payer or None, "plan_name": cell(row, PL),
                   "negotiated_dollar": _f(cell(row, ND)),
                   "negotiated_percentage": _f(cell(row, NP)),
                   "methodology": cell(row, MT)}
        return

    for row in rd:
        if len(row) < 10:
            continue
        code, ctype, allc = _pick_code([(cell(row, c), cell(row, t)) for c, t in code_slots])
        common = {**base, "description": cell(row, desc), "code": code,
                  "code_type": ctype, "all_codes": allc,
                  "setting": cell(row, setting), "billing_class": cell(row, bclass),
                  "gross_charge": _f(cell(row, g)), "discounted_cash": _f(cell(row, dc)),
                  "min_charge": _f(cell(row, mn)), "max_charge": _f(cell(row, mx))}
        emitted = False
        for payer, plan, di, pi, mi in payer_cols:
            d, p = _f(cell(row, di)), _f(cell(row, pi))
            if d is None and p is None:
                continue
            emitted = True
            yield {**common, "payer_name": payer, "plan_name": plan,
                   "negotiated_dollar": d, "negotiated_percentage": p,
                   "methodology": cell(row, mi)}
        if not emitted:      # keep gross/cash even with no payer rates
            yield {**common, "payer_name": None, "plan_name": None,
                   "negotiated_dollar": None, "negotiated_percentage": None,
                   "methodology": None}


# -------------------------------------------------------------------------- JSON

def _open_json_bytes(path: str):
    """Binary handle positioned past any UTF-8 BOM. ijson rejects the BOM bytes."""
    h = open(path, "rb")
    if h.read(3) != b"\xef\xbb\xbf":
        h.seek(0)
    return h


def _json_items(path: str, fh) -> Iterator[tuple[dict, dict]]:
    """Yield (meta, item). Streams via ijson when the file is large."""
    if os.path.getsize(path) > LARGE_JSON:
        import ijson
        head = {}
        bom = 3 if open(path, "rb").read(3) == b"\xef\xbb\xbf" else 0
        with open(path, "rb") as h:
            for k in ("hospital_name", "location_name", "last_updated_on", "version"):
                h.seek(bom)
                try:
                    head[k] = next(ijson.items(h, k), None)
                except Exception:
                    head[k] = None
            h.seek(bom)
            try:
                head["hospital_address"] = next(ijson.items(h, "hospital_address"), None)
            except Exception:
                head["hospital_address"] = None
        with _open_json_bytes(path) as h:
            for it in ijson.items(h, "standard_charge_information.item"):
                yield head, it
    else:
        d = json.load(fh)
        head = {k: d.get(k) for k in
                ("hospital_name", "location_name", "last_updated_on", "version", "hospital_address")}
        for it in d.get("standard_charge_information") or []:
            yield head, it


def parse_json(path: str, fh) -> Iterator[dict]:
    for head, it in _json_items(path, fh):
        addr = head.get("hospital_address")
        addr = " ".join(str(a) for a in addr) if isinstance(addr, list) else (addr or "")
        base = {"source_file": os.path.basename(path),
                "hospital_name": head.get("hospital_name"),
                "location_name": head.get("location_name") or head.get("hospital_name"),
                "state": _state(addr), "last_updated": head.get("last_updated_on"),
                "version": head.get("version")}
        code, ctype, allc = _pick_code(
            [(str(c.get("code") or ""), c.get("type") or "")
             for c in (it.get("code_information") or [])])
        for sc in it.get("standard_charges") or []:
            common = {**base, "description": it.get("description"), "code": code,
                      "code_type": ctype, "all_codes": allc,
                      "setting": sc.get("setting"), "billing_class": sc.get("billing_class"),
                      "gross_charge": _f(sc.get("gross_charge")),
                      "discounted_cash": _f(sc.get("discounted_cash")),
                      "min_charge": _f(sc.get("minimum")), "max_charge": _f(sc.get("maximum"))}
            payers = sc.get("payers_information") or []
            if not payers:
                yield {**common, "payer_name": None, "plan_name": None,
                       "negotiated_dollar": None, "negotiated_percentage": None,
                       "methodology": None}
            for p in payers:
                yield {**common, "payer_name": p.get("payer_name"),
                       "plan_name": p.get("plan_name"),
                       "negotiated_dollar": _f(p.get("standard_charge_dollar")),
                       "negotiated_percentage": _f(p.get("standard_charge_percentage")),
                       "methodology": p.get("methodology")}


# ------------------------------------------------------------------------ driver

def _lead(b: bytes) -> bytes:
    """First meaningful byte, ignoring a UTF-8 BOM and leading whitespace.

    Publishers emit both. A BOM defeats a naive `{` check, which silently routes
    JSON into the CSV parser and yields zero rows -- no error, just an empty
    parquet that the resume check then treats as a finished facility.
    """
    if b.startswith(b"\xef\xbb\xbf"):
        b = b[3:]
    return b.lstrip()[:1]


def parse_any(path: str) -> Iterator[dict]:
    with open(path, "rb") as fh:
        head = fh.read(64)
    magic = head[:2]
    stripped = _lead(head)
    # Zip members must be STREAMED, never read whole. The obvious `inner.read()`
    # materializes the decompressed member and then doubles it again as a str for
    # StringIO -- a 3 GB CSV inside a zip becomes 10+ GB resident, and several
    # parse workers doing that at once exhausted a 16 GB machine's swap.
    if magic == b"PK":
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n.endswith("/") or n.startswith("__MACOSX"):
                    continue
                with z.open(n) as inner:
                    sniff = inner.read(64)          # peek only
                lead = _lead(sniff)
                if lead in (b"{", b"["):
                    tmp = path + ".inner.json"
                    with z.open(n) as inner, open(tmp, "wb") as t:
                        shutil.copyfileobj(inner, t, 1 << 20)
                    try:
                        with open(tmp, encoding="utf-8-sig", errors="replace") as t:
                            yield from parse_json(tmp, t)
                    finally:
                        os.remove(tmp)
                else:
                    with z.open(n) as inner:
                        yield from parse_csv(path, io.TextIOWrapper(
                            inner, encoding="utf-8", errors="replace", newline=""))
        return
    if stripped in (b"{", b"["):
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            yield from parse_json(path, fh)
    else:
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:
            yield from parse_csv(path, fh)


def to_parquet(path: str, out_dir: str) -> tuple[int, int]:
    """Parse one MRF to Parquet. Returns (rows, bytes_written)."""
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, re.sub(r"\.[^.]+$", "", os.path.basename(path)) + ".parquet")
    writer, batch, rows = None, [], 0
    try:
        for rec in parse_any(path):
            batch.append(_coerce(rec))
            if len(batch) >= BATCH:
                tbl = pa.Table.from_pylist(batch, schema=SCHEMA)
                writer = writer or pq.ParquetWriter(out, SCHEMA, compression="zstd")
                writer.write_table(tbl)
                rows += len(batch)
                batch = []
        if batch:
            tbl = pa.Table.from_pylist(batch, schema=SCHEMA)
            writer = writer or pq.ParquetWriter(out, SCHEMA, compression="zstd")
            writer.write_table(tbl)
            rows += len(batch)
    finally:
        if writer:
            writer.close()
    return rows, (os.path.getsize(out) if os.path.exists(out) else 0)



def peak_rss_gb() -> float:
    """Peak resident set for this process, in GB. Diagnostic for OOM hunting."""
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9


def _worker(path: str, out_dir: str, discard: bool) -> tuple[int, int, int]:
    """Parse one file in a subprocess. Returns (rows, parquet_bytes, raw_bytes)."""
    raw = os.path.getsize(path)
    n, w = to_parquet(path, out_dir)
    # Jetsam killed two runs without saying which file did it. Surface any parse
    # whose footprint is disproportionate to its input so the culprit is nameable.
    peak = peak_rss_gb()
    if peak > 1.5:
        print(f"  HIGH-RSS {peak:.2f} GB peak  raw {raw/1e9:.2f} GB  "
              f"{os.path.basename(path)[:50]}", flush=True)
    if discard and os.path.exists(path):
        os.remove(path)
    return n, w, raw


if __name__ == "__main__":
    src = "data/transparency/mrfs"
    dst = "data/parquet"
    discard = "--discard" in sys.argv
    only = None
    if "--only" in sys.argv:
        only = int(sys.argv[sys.argv.index("--only") + 1])

    files = [os.path.join(src, f) for f in sorted(os.listdir(src))
             if not f.endswith((".part", ".parquet"))]
    files = [f for f in files if os.path.getsize(f) > 0]
    if only:
        files = files[:only]

    todo = []
    for f in files:
        stem = re.sub(r"\.[^.]+$", "", os.path.basename(f))
        if not os.path.exists(os.path.join(dst, stem + ".parquet")):
            todo.append(f)
    # Largest first: long jobs start early so the tail does not serialize behind them.
    todo.sort(key=os.path.getsize, reverse=True)

    workers = int(os.environ.get("PARSE_WORKERS", max(2, (os.cpu_count() or 4) - 2)))
    print(f"parsing {len(todo)} files across {workers} workers", flush=True)

    done = rows_tot = raw_tot = pq_tot = 0
    from concurrent.futures import ProcessPoolExecutor, as_completed
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_worker, f, dst, discard): f for f in todo}
        for fut in as_completed(futs):
            f = futs[fut]
            try:
                n, w, raw = fut.result()
            except Exception as e:
                print(f"  FAIL {os.path.basename(f)[:52]}: {type(e).__name__}: {str(e)[:70]}", flush=True)
                continue
            done += 1; rows_tot += n; raw_tot += raw; pq_tot += w
            print(f"  {n:>9,} rows  {raw/1e6:8.1f}MB -> {w/1e6:6.1f}MB  {os.path.basename(f)[:46]}", flush=True)
    ratio = (raw_tot / pq_tot) if pq_tot else 0
    print(f"\n{done} files | {rows_tot:,} rows | {raw_tot/1e9:.2f} GB raw -> {pq_tot/1e9:.3f} GB parquet ({ratio:.0f}x)")
