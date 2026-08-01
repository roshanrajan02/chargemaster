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

## But hospitals do not publish negotiated drug rates

Across every hospital parsed so far:

```
NDC rows        1,006,358
  negotiated $          0
  gross charge  1,006,358
  cash price    1,006,358
  distinct payers       0
```

**Zero payer-negotiated dollars on drug rows.** This is a consistent publishing
pattern, not a parsing failure -- hospitals disclose chargemaster and cash prices
for drugs but not what each insurer pays.

CPT is only marginally better: 236,078 negotiated of 16.4M rows (~1.4%).

## What this means

For medications the answerable question is **"what is an uninsured patient charged?"**
not **"what does Aetna pay?"**

That is still the more consequential question in Texas, which has the highest
uninsured rate in the country and no out-of-pocket maximum protecting those patients.
But it is not the payer-comparison story, and any drug figure must be labeled as
gross/cash rather than negotiated.

## Consequence: NADAC becomes more important

CMS's National Average Drug Acquisition Cost gives real pharmacy acquisition prices
by NDC, free and weekly. Setting hospital gross charges against NADAC yields a
defensible markup ratio -- likely a stronger finding than payer spread would have
been, since the acquisition cost is a hard floor rather than a negotiated position.

Next: pull NADAC, join on NDC, compute markup distribution per drug per hospital.
