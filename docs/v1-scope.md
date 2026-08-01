# v1 scope

The thinnest thing that proves the thesis. Resist building the warehouse first — the finding comes before the infrastructure.

## Target output

One table:

| procedure | commercial rate | Medicare rate | chargemaster (uninsured) | spread |
|---|---|---|---|---|

…for the ~20 most common procedures in a single metro's synthetic population, plus the population-level roll-up: what this metro's care costs in aggregate under each payer scenario.

If the spread is as wide as expected, that table alone is the finding. Everything after is expansion.

## Steps

1. **Generate** a Synthea population for one metro. Census-accurate demographics, full lifespans, payer enrollment.
2. **Profile** it — what are the 20 most frequent billable procedures, by SNOMED code?
3. **Source** transparency files for 2–3 hospitals in that metro. Finding which ones are actually parseable is part of the work and worth documenting.
4. **Crosswalk** SNOMED → CPT/HCPCS for those 20 procedures. This is the hard part and the honest limiter.
5. **Join and report** — priced three ways, with the match rate stated.

## Metro: Houston, TX

Chosen deliberately, not for convenience:

- **Texas Medical Center** puts academic (MD Anderson, Baylor St. Luke's), large nonprofit system (Houston Methodist, Memorial Hermann), and for-profit chain (HCA Houston) hospitals in one market. Widest achievable price spread for identical procedures without crossing metros.
- **Texas has the highest uninsured rate in the US and did not expand Medicaid.** The coverage archetype where hospital choice matters most — uninsured, uncapped, billed at chargemaster — is a large share of this population rather than an edge case. Synthea's payer assignment will reflect that.
- Cancer care at MD Anderson versus a community hospital is the sharpest available version of the comparison.

**Hospitals** to be driven by which transparency files are actually parseable, not by which hospitals are interesting. Document the ones that fail — that list is itself a finding.

## Honest limitations to carry into every output

- Synthea utilization is modeled, not observed. It's realistic in aggregate, not predictive for any individual.
- Transparency files are frequently malformed, incomplete, or contain rates for services the hospital doesn't perform.
- The SNOMED → CPT crosswalk will not be complete. Report coverage, never quietly drop the misses.
- A negotiated rate is not a bill. Real bills involve deductibles, coinsurance, out-of-network surprises, and facility fees.
