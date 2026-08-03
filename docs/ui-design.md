# UI design sketch

## The thesis the interface has to carry

A price on its own tells nobody anything. "$2,585" is not a finding. Everything
that landed in this project was **comparative**:

- 7.9x between payers for the same procedure at the same hospital
- chargemaster sitting 9.2x above the best negotiated rate
- your coverage bucket mattering more than your hospital choice

So the interface is a **comparison engine**, not a price lookup. A search box that
returns a number would be the obvious build and the least interesting result.

## Audiences, in priority order

1. **Curious engineers** -- the share-it audience. Need one striking number in the
   first five seconds and real SQL underneath if they want it.
2. **Someone facing a decision** -- specifically the uninsured, where hospital
   choice actually moves their bill.
3. **Researchers and journalists** -- need methodology, coverage rates, and export.

## The views

### 1. The Spread  (the flagship)

Pick a procedure -> what different payers pay **at one hospital**.

```
CPT 45378  Colonoscopy, diagnostic        MD Anderson
─────────────────────────────────────────────────────
chargemaster                     $3,006
Multiplan                        $2,585   ▓▓▓▓▓▓▓▓▓▓
Aetna PPO                        $1,910   ▓▓▓▓▓▓▓
KelseyCare MA                    $1,322   ▓▓▓▓▓
VA Care                          $1,092   ▓▓▓▓
Texas Children's                   $328   ▓
─────────────────────────────────────────────────────
7.9x spread · 74 of 118 payer-plans disclosed
```

This is the view nobody can currently produce. Lead with it.

### 2. The Market

Same procedure **across hospitals** in a metro. Answers "where is this cheapest,
and by how much."

### 3. Your Exposure  (the counterintuitive one)

Given a coverage archetype, split the same episode into what *you* pay vs what
*the insurer* pays.

| archetype | patient | insurer |
|---|---|---|
| ACA plan, in-network | capped at OOP max | varies 3-5x |
| ACA plan, out-of-network | often uncapped | -- |
| Original Medicare, no supplement | 20%, **uncapped** | 80% |
| Medicare Advantage | capped, narrow network | -- |
| Uninsured | **full chargemaster, uncapped** | none |

The finding: for a catastrophic episode an insured patient often pays the same
regardless of hospital, while the insurer's cost swings enormously -- and the
uninsured patient bears the entire swing. That inversion is the most shareable
thing in the dataset.

### 4. The Population  (post-Synthea join)

A demographically accurate metro population, priced. "What does Houston's care
cost, by payer mix?" The actuarial view -- and the only one that needs Synthea.

### 5. Coverage & Compliance

Which hospitals actually publish usable data. A byproduct of collection, but a
genuine public good: 183 dead links at one national system, one hospital blocking
human and automated access alike, and files ranging from 56 MB to 43.6 GB.

## Aggregation layer

Raw corpus is ~20 GB of Parquet -- far too much for a browser. Pre-aggregate into
small, static files. Sizes are estimates to be confirmed post-collection.

| table | grain | est. size | feeds |
|---|---|---|---|
| `rate_facts` | code x hospital x payer-plan | 2-4 GB | Spread (drill-down) |
| `code_hospital` | code x hospital: min/p25/median/p75/max, n_payers, gross, cash | 200-400 MB | Spread, Market |
| `code_market` | code x state/metro: hospital distribution | 50-100 MB | Market |
| `code_dict` | code -> description, volume rank | < 10 MB | search |
| `hospital_dim` | CCN, name, system, state, ownership, coverage % | < 1 MB | everything |
| `compliance` | system -> reachable, dead links, format, size | < 1 MB | view 5 |

Only `code_hospital` and smaller need to load for the default experience.
`rate_facts` is fetched by range request when a user drills in.

## Architecture

**DuckDB-WASM over static Parquet.** DuckDB compiles to WebAssembly and queries
remote Parquet via HTTP range requests -- it pulls only the byte ranges needed.
That means:

- no backend, no database server, no hosting cost beyond a CDN
- real SQL in the browser; power users get a query box
- the same Parquet files feed the MCP server, so both front doors share one
  artifact

Next.js static export -> any CDN. Parquet files alongside.

## Provenance: every figure must be traceable

The first serious objection to this project will be "you made these numbers up."
It has to be answerable in one click, from any figure on any screen.

`source_dim.parquet` (1,644 rows, 103 KB -- load it eagerly) resolves a
`source_file` to its citation:

```
stem | url | system | location | mrf_bytes | http_status | etag | retrieved_at
```

`code_hospital`, `code_hospital_payer`, and `hospital_dim` all carry `source_file`,
so any displayed rate joins straight to the hospital's own published file.

**What every price view must show:**

- the hospital's MRF URL, linked, exactly as the hospital published it
- `mrf_last_updated` -- the hospital's own stated date, not ours
- `retrieved_at` -- when we downloaded it, since MRFs change without notice
- n_payers and disclosure rate next to any spread

**Cite the hospital, not us.** The claim is "MD Anderson published this file, and
this is what row N of it says," which the reader can verify independently. A
figure that cannot be traced to a URL should not ship.

**Attribute the rule too.** CMS requires these files under 45 CFR 180.50. Saying so
tells a skeptical reader the data is a legal disclosure, not a scrape.

**Uncitable rows must be excluded, not fudged.** The aggregate build warns when a
parquet file has no URL in the manifest (currently 3). Those hospitals stay out of
the UI rather than appearing with a blank source.

**Methodology needs its own page**, linked from every view: outlier filtering,
the $1 floor, payer normalization and its confidence flags, and the coverage
caveat below. Anyone checking our work should be able to find the rules without
reading the code.

## Landmines

**CPT descriptions are AMA copyright.** We can publish CPT *codes* but not AMA's
descriptors. Hospital-supplied `description` text is the hospital's own -- but it
is frequently the AMA descriptor verbatim. Safest path: prefer HCPCS descriptions
(CMS, public domain), show hospital text with attribution, and never ship a
CPT->description dictionary as a standalone file.

**Data quality will produce false headlines.** Raw min/max yields a 210,518x
"spread" driven by a $0.31 placeholder. Every comparison must:
- floor negotiated rates (drop <= $1)
- require n_payers >= some threshold before quoting a spread
- prefer p25/p75 over min/max
- state the disclosure rate alongside every figure

**518 distinct payer names** for far fewer real payers. "BCBS-TX",
"BlueCrossBlueShield", "Blue Cross Blue Shield of Texas" are one entity. Cross-
hospital comparison is meaningless until these are normalized -- this is the
single biggest analytical task remaining after collection.

**Coverage is a convenience sample.** 2,112 facilities against 3,115 acute care
hospitals nationally, weighted toward large systems. Fine for "here is what
variation looks like"; not fine for state-vs-state claims. Say so in the UI.

## Build order

1. Payer normalization (blocks everything comparative)
2. Quality filters + `code_hospital` aggregate
3. View 1 (Spread) as a static prototype -- validates the whole stack
4. Views 2 and 5
5. Synthea join -> views 3 and 4

## Aggregation layer: built

```
code_hospital.parquet         3,216,658 rows   131.0 MB
code_hospital_payer.parquet  30,350,464 rows   262.3 MB
code_dict.parquet                48,576 rows     1.2 MB
hospital_dim.parquet                475 rows     0.0 MB
```

Sized correctly for DuckDB-WASM over HTTP range requests. Only `code_hospital`
and smaller need to load for the default experience.

### Outlier filtering is not optional

Source files contain impossible values. At Duke, code J7195 (coagulation factor)
lists the same payer twice -- once at $1,780.59 and once at $12,246,752.27.
Across the corpus, 16,943 rates exceed $1M (0.057%) spread over 139 hospitals.
They are rare, but they are always the *maximum*, so they destroy any max-based
statistic. An unfiltered "widest spread" query returned 6,160x.

A flat dollar ceiling is the wrong fix -- a heart transplant genuinely costs
$500k. Instead each code gets a reference price from its **cross-hospital
median**, and individual rates more than 50x away in either direction are
rejected. That rejected 1,455,069 rates (0.589%) and brought the widest
defensible spread to 270x, on items where that is plausible: bone marrow
transplant, eculizumab, nivolumab.

Every published figure must therefore carry: n_payers, disclosure rate, and the
fact that outlier filtering was applied.
