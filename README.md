# Chargemaster

**The chargemaster is a lie.**

Every US hospital publishes a chargemaster — an official list price for every procedure it performs. Almost nobody pays those prices. Insurers pay negotiated rates that can be a fraction of them; the uninsured are often billed the full fiction. Since 2021, CMS has required hospitals and payers to publish their *actual* negotiated rates in machine-readable files. The data is public. It is also enormous, inconsistent, and effectively unusable.

Chargemaster makes it usable, by answering a question nobody can currently answer easily:

> **What does healthcare actually cost a real population — and how much does that depend on who's paying?**

## How it works

The people are simulated. The money is real.

1. **Population** — [Synthea](https://github.com/synthetichealth/synthea) generates a census-accurate synthetic population for a metro area: real demographics, real income distributions, realistic disease progression, and a lifetime of insurance enrollment (Medicare at 65, Medicaid by income, commercial by employment, uninsured spells).
2. **Utilization** — that population produces a realistic stream of encounters, procedures, medications, and labs. This is what care people actually consume.
3. **Real prices** — Synthea's own synthetic costs are discarded. In their place go actual negotiated rates from hospital and payer price-transparency files for that same metro.
4. **The join** — the same episode of care, priced under a commercial payer, under Medicare, and at the uninsured chargemaster rate.

The result is a working model of a local healthcare market, built entirely from public data, with no PHI anywhere in the pipeline.

## Questions it should answer

- Same patient, same care, same hospital — what does the bill look like under different payers?
- What is the uninsured penalty for an identical episode?
- Take a demographically accurate population in two different metros: what does identical utilization cost in each?
- Which procedures have the widest price variance, and where?

## What this is not

- **Not a price-comparison shopping tool.** Several of those exist. The interesting object here is the *population-level* model, not a lookup.
- **Not clinical advice, and not a real population.** Synthea patients are simulated. No real person's data is involved at any stage.
- **Not complete.** Synthea speaks SNOMED; transparency files speak CPT/HCPCS. The crosswalk between them is partial, and every published figure reports its match rate. Coverage honesty is a feature.

## Status

Early. Building v1: one metro, a few hospitals with parseable files, the ~20 most common procedures in the population.

## Stack

Synthea (population) · Spark (bundle parsing at scale) · dbt (FHIR to dimensional models, vocabulary mapping) · DuckDB (default distribution) · Airflow (scheduled refresh) · Postgres (staging and vocabularies)
