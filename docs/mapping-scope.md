# Mapping scope: how big is the crosswalk problem?

Measured against a 1,129-patient Houston Synthea population (seed 7, CSV export).

## The code universe is small

```
PROCEDURES    164,351 rows    355 distinct SNOMED codes
MEDICATIONS    48,396 rows    253 distinct RxNorm codes
```

Coverage by rank:

| top N codes | procedures | medications |
|---|---|---|
| 25  | 75.9% | 79.5% |
| 50  | 87.6% | 90.7% |
| 100 | 95.8% | 97.7% |
| 200 | 99.5% | 99.9% |

**~600 codes total.** This is not an ontology-scale problem. Athena/OMOP will map
most automatically; hand-verifying the top 200 is hours of work, not weeks.

## The real problem is a mix mismatch, not the crosswalk

Highest-volume Synthea procedures are ambulatory care-management activities:

```
16,430  Depression screening
 9,838  Assessment of health and social care needs
 8,106  Renal dialysis
 7,252  Medication reconciliation
 6,024  Patient referral for dental care
 5,860  Dental consultation and report
 5,703  Oral health education
```

Two consequences:

1. **Screenings, assessments, and reconciliations are billed by primary care**, not
   hospitals. Most have no hospital chargemaster line at all.
2. **Dental procedures use CDT codes.** MD Anderson's MRF had 394 CDT rows; most
   hospitals have none.

Encounter mix confirms it:

```
ambulatory  31,747   \  ~75% -- largely not hospital-priced
wellness    13,511   /
outpatient   8,090   \
emergency    2,401    >  ~18% -- the hospital-priceable subset
inpatient      792   /
```

**Hospital MRFs price hospital services; Synthea generates mostly office visits.**

## Scoping decision

Price the hospital-facing subset (inpatient, outpatient, emergency) accurately
rather than inventing hospital prices for primary care. That subset is ~18% of
encounters but contains most of the spend.

The dialysis cohort demonstrates the case that works: 8,106 dialysis procedures and
Epoetin Alfa as the top drug (7,166 administrations) -- the same diabetic-nephropathy
population traced in synthea-findings.md, and both are genuinely hospital-billable.

## Licensing status

UMLS license requested, pending NLM review (~3 business days). Only CPT4 requires it.
SNOMED CT, HCPCS, RxNorm, NDC, LOINC and ICD are freely distributable from Athena, so
drug mapping and HCPCS-coded procedures can proceed immediately.
