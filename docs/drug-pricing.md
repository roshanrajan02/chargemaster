# Drug pricing: what works and what does not

## The crosswalk works, with no license

`Synthea RXCUI -> RxNav -> NDC -> hospital MRF NDC rows`

RxNav (NLM) is public, keyless, and free. Measured against a 1,129-patient Houston
population:

```
RXCUI -> NDC coverage
  by distinct drug :  ~90%
  by volume        :  98.7%   (47,773 of 48,396 medication rows)
```

Unmapped residue is combination packs, implants, and a few discontinued products.

Both sides use 11-digit unpunctuated NDCs, so the join is direct. 36,336 matching
rows from just the first 8,000 RxNav NDCs tested.

## Hospitals DO publish negotiated drug rates

Random 250-file sample of the corpus, after the tall-CSV parser fix:

| code type | rows | negotiated | disclosure | distinct payers |
|---|---|---|---|---|
| HCPCS  | 93,427,875 | 65,680,206 | 70.3% | 2,513 |
| CPT    | 65,509,646 | 50,753,855 | 77.5% | 2,375 |
| NDC    | 16,646,223 | 12,418,152 | 74.6% |   680 |
| MS-DRG |  7,604,770 |  5,331,244 | 70.1% | 1,648 |

### Correction: this document previously claimed the opposite

An earlier version of this file reported **zero** negotiated dollars on NDC rows
across 1,006,358 rows, and ~1.4% on CPT, and concluded:

> "This is a consistent publishing pattern, not a parsing failure -- hospitals
> disclose chargemaster and cash prices for drugs but not what each insurer pays."

That was wrong, and the sentence explicitly ruling out a parsing failure was the
worst part of it. Both measurements predate the tall-CSV fix, when the parser
silently dropped every negotiated rate from tall-format CSV files. The output of a
broken parser was read as a fact about hospital behaviour, and a strategic pivot
was built on top of it.

The lesson generalises past this file: a measured zero is the *least* trustworthy
result a pipeline can produce, because it looks like a finding rather than an
error. Any future "nobody publishes X" claim needs a positive control -- find one
file that definitely contains X and confirm the pipeline sees it -- before the
claim leaves this repo.

## What this means

The payer-comparison question is answerable for drugs. "What does Aetna pay versus
BCBS for this NDC at this hospital" is supported by 12.4M negotiated drug rates
across 680 payers in the sample alone.

Uninsured exposure remains the more consequential angle in Texas, which has the
highest uninsured rate in the country and no out-of-pocket maximum protecting
those patients. But that is now a *choice* of framing rather than the only option
the data permits.

## NADAC: still worth pulling, for a different reason

CMS's National Average Drug Acquisition Cost gives real pharmacy acquisition prices
by NDC, free and weekly. Verified reachable: 16 annual datasets on
`data.medicaid.gov`, keyless, via
`/api/1/metastore/schemas/dataset/items`.

Its role changes. NADAC is no longer needed to rescue drug analysis; it enriches
it. Acquisition cost is a hard floor rather than a negotiated position, so it
supplies a markup denominator that negotiated rates alone cannot:

```
markup vs acquisition   = gross_charge     / nadac
negotiated vs floor     = negotiated_dollar / nadac    <- now available
cash vs floor           = discounted_cash   / nadac
```

The second row is the one that was thought impossible.

Next: pull NADAC, join on NDC, compute markup distribution per drug per hospital.
