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
