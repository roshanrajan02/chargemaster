# Parsing MRFs: what the files actually look like

## MD Anderson (CMS template v3.0.0, "wide" CSV, 121 MB)

Structure:

```
row 0   metadata column names (hospital_name, last_updated_on, version, EIN, NPIs, attestation)
row 1   metadata values
row 2   data header -- 1,277 columns
row 3+  31,501 data rows
```

Columns: 12 identifiers, then `gross` / `discounted_cash` / `min` / `max`, then a
repeating **9-column block per payer-plan**:

```
standard_charge|{payer}|{plan}|negotiated_dollar
standard_charge|{payer}|{plan}|negotiated_percentage
standard_charge|{payer}|{plan}|negotiated_algorithm
median_amount|{payer}|{plan}
10th_percentile|{payer}|{plan}
90th_percentile|{payer}|{plan}
count|{payer}|{plan}
standard_charge|{payer}|{plan}|methodology
additional_payer_notes|{payer}|{plan}
```

(1277 - 16) / 9 = **118 payer-plan combinations**, 25 distinct payers.

## Trap: standard codes are not in code|1

The template allows three code slots. Hospitals put their **internal** code first
and standard codes in slots 2 and 3:

| slot | contents |
|---|---|
| `code|1` | LOCAL 16,780 · NDC 14,310 · APC 391 |
| `code|2` | RC 23,587 · CPT 6,942 · CDT 394 · HCPCS 148 |
| `code|3` | HCPCS 11,025 · CPT 4,572 |

Reading only `code|1` suggests the file has no CPT/HCPCS and is therefore
uncrosswalkable. **Scanning all three slots finds a standard code on 73.3% of rows.**
Any parser must sweep every slot.

## First real result

MD Anderson, "HC COLONOSCOPY THRU STOMA", same hospital, same file:

```
GROSS (chargemaster)      $3,006.00
Texas Children's OP         $328.50   cheapest negotiated
VA Care OP                $1,092.62
KelseyCare MA             $1,322.64
Multiplan OP              $2,585.16   most expensive negotiated
                          ---------
SPREAD                        7.9x
gross vs cheapest             9.2x
```

74 of 118 payer-plans carry a dollar rate for this row. The remainder are blank or
expressed as percentages/algorithms, which CMS permits -- the attestation in row 1
addresses exactly this case.

## Trap 2: CMS permits TWO CSV shapes

Handling only "wide" silently drops every negotiated rate from "tall" publishers.

| | wide | tall |
|---|---|---|
| example | MD Anderson | Baylor Scott & White |
| columns | 1,277 | 29 |
| payer encoding | a repeating 9-column block **per payer-plan** | `payer_name` / `plan_name` **columns**, one row per payer-plan-code |
| detection | `standard_charge\|{payer}\|{plan}\|negotiated_dollar` columns exist | `payer_name` and `standard_charge\|negotiated_dollar` columns exist |

The failure is silent: a wide-only parser finds no payer columns in a tall file,
emits one gross/cash row per item, and reports success.

**Detected by comparing disclosure rates across source formats:**

```
JSON-sourced   48.2M rows   negotiated: 40.4M  (84%)
CSV-sourced    54.5M rows   negotiated:  0.9M  (1.7%)   <- implausible
```

Impact: **373 parquet files** covering systems including Encompass (185),
Baylor Scott & White (30), AdventHealth (23), Texas Health (22) and Memorial
Hermann (19) had zero negotiated rates and required re-processing.

A further 94 files sourced from JSON/zip also carry no negotiated rates -- those
appear to be genuine non-disclosure rather than a parsing gap.

**Lesson:** cross-check derived metrics by source format. A parser that reports
success while dropping the most valuable column is far more dangerous than one
that crashes.

### Fix verified on live data

Files parsed after the tall-format fix, CSV-sourced only:

```
before fix:  0.9M negotiated of 54.5M rows   (1.7%)
after fix:  33.6M negotiated of 46.2M rows   (72.7%)
```

Now consistent with JSON-sourced disclosure (84%), which is what it should have
been throughout. The bug was suppressing tens of millions of negotiated rates
while reporting success.
