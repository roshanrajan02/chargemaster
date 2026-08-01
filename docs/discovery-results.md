# Discovery: cms-hpt.txt sweep

CMS publishes **no central index** of hospital MRF URLs -- the only price-transparency
dataset in the CMS catalog is "Hospital Price Transparency Enforcement Activities and
Outcomes." The per-domain `cms-hpt.txt` file is the discovery mechanism by design.

Leverage point: health systems publish **one** discovery file covering every facility
they own, so probing system domains yields far more facilities than probing hospitals
individually.

## Results (TX, WA, national systems)

```
TX  27/33 systems  ->  272 facility MRFs
WA  16/24 systems  ->  163 facility MRFs
US   2/10 systems  ->  257 facility MRFs   (CommonSpirit 72, Encompass 185)
                      ---
                      692 facility MRFs
```

## Failure modes worth recording

| Mode | Meaning | Examples |
|---|---|---|
| `SOFT` | cms-hpt.txt returns 200 but contains no `mrf-url` | Ascension TX, Covenant, Kadlec, Yakima Valley |
| `HTTP 403` | Bot-blocked; a browser User-Agent is required | UW Medicine, EvergreenHealth, Tenet, Select Medical |
| `HTTP 404` | No file at the CMS-specified location | Trinity, LifePoint, UHS, Kindred, Ascension |
| `DEAD` | Domain does not resolve | Steward, Central Washington |

**A browser User-Agent materially changes results.** Houston Methodist and Memorial
Hermann both appeared non-compliant under a default curl UA and both resolve correctly
with a normal browser UA. Any compliance claim must control for this -- an earlier
reading here was wrong for exactly that reason.

## Houston metro baseline

CMS lists **77 hospitals** in the Houston metro (Harris, Fort Bend, Montgomery,
Brazoria, Galveston, Liberty, Chambers, Waller, Austin, San Jacinto counties):
53 acute care, 15 psychiatric, 4 critical access, 3 children's. Ownership skews
for-profit -- 37 proprietary vs 21 nonprofit.

93 Houston-metro facility MRFs found, ~37 GB total. HCA file sizes repeat exactly
(1908.2 MB x4, 1179.6 MB x5), suggesting one file per market referenced by many
facilities; dedup by content hash before downloading.
