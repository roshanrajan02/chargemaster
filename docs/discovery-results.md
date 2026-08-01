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

## Centralized MRF hosting (important structural finding)

Tenet-owned hospitals (Hospitals of Providence, Valley Baptist) publish a blocked
`cms-hpt.txt` on their own marketing domain, but the MRFs themselves live on a
vendor host: `mrfs.hyvehealthcare.com/TenetHealth/`. That host is fully open --
HTTP 200, no WAF.

**The block guards the discovery file, not the data.** So a hospital can appear
inaccessible while its prices are freely downloadable, if you can obtain the URL.

### Do not enumerate the vendor index

`mrfs.hyvehealthcare.com/TenetHealth/` serves a directory index, but its banner
states the contents are a **STAGING environment**: "NOT final and may contain
incomplete or inaccurate data... Do NOT share or publish links to these files...
Do NOT use these files for production or compliance purposes."

Policy for this project: **use only `mrf-url` values published in a hospital's own
`cms-hpt.txt`.** That is the URL the hospital legally attests to. Harvesting a
vendor's staging directory would violate the posted notice and risks publishing
figures from files the vendor has flagged as inaccurate.

## Confirmed inaccessible (human-verified)

| System | Finding |
|---|---|
| Select Medical | 403 to automated requests **and** blocked in a human browser. Potential 45 CFR 180.50 violation -- the file must be reachable "without any other impediment". |

Human verification matters: it separates bot-blocking from genuine inaccessibility.
Only the latter is defensible as a compliance finding.

## Correction: most "failures" were not non-compliance

Human verification collapsed category A from 5 systems to 1:

| System | Actual status |
|---|---|
| Hospitals of Providence (Tenet) | Recovered -- 5 MRFs via manual retrieval |
| Valley Baptist (Tenet) | Recovered -- 3 MRFs via manual retrieval |
| MultiCare Deaconess | **Not a failure** -- legacy domain 301s to multicare.org; already covered |
| Yakima Valley Memorial | **Not a failure** -- legacy domain post-merger; already covered |
| Select Medical | **Genuinely inaccessible** -- blocked to automated and human access alike |

**1 confirmed hard block out of 67 systems probed.**

### Methodological lesson

Three failure modes are indistinguishable to a script:

1. WAF blocking automated access (a compliance finding under 45 CFR 180.50)
2. Stale domains after acquisition or merger (my error, not theirs)
3. Genuine non-compliance

Only (1) and (3) are findings. Separating them required a human with a browser.
Any published compliance rate from this project must state that automated probing
alone overstates non-compliance -- here it did so by 5x.
