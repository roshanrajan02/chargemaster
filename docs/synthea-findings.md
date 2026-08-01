# Synthea: what's actually in it

Verified against a 12-patient Houston, TX run (seed 42).

## Disease progression is real

Synthea's disease modules are state machines with probabilistic transitions gated on age, sex, and existing conditions. Patients progress over simulated decades. One 86-year-old from the test run:

```
1976  Prediabetes
1979  Diabetic kidney disease + CKD stage 1
1980  CKD stage 2 + microalbuminuria
2008  CKD stage 3 + proteinuria
2019  CKD stage 4 -> awaiting kidney transplant
2024  Renal transplant -> transplant rejection
```

48 years, clinically correct sequencing (microalbuminuria precedes proteinuria precedes stage progression), with comorbidities accumulating alongside (hypertension 1971, hyperlipidemia 1990, Alzheimer's 2016) and social determinants layered in (refugee status, social isolation, employment changes).

This is what makes cost projection possible: we can price a trajectory, not a snapshot.

## Cost and coverage structure

`ExplanationOfBenefit` carries what we need:

- `total` — submitted amount
- `payment` — what the payer paid
- `item[].adjudication` — **line-level** amounts using CMS Blue Button codes, including `line_coinsrnc_amt` (beneficiary coinsurance)
- `insurance[].coverage` — the payer

Sample EOB from the test patient (Medicare): submitted $3,666.90, paid $2,933.57, a $68.26 line item with $13.65 coinsurance. Standard Medicare 80/20.

Her lifetime: 1,546 EOBs, $822,664 billed, 1,533 Medicare claims and 13 uninsured. Payer enrollment transitions are tracked across decades.

**Note the archetype this surfaces**: Original Medicare has no out-of-pocket maximum. 20% of $822K is ~$164K of uncapped exposure. Coverage bucket matters more than hospital choice for this patient.

## Scale constraint (decide before generating large)

12 patients produced **85 MB** of FHIR JSON; a single 86-year-old accounted for 53 MB of it. Full lifespans are expensive to represent.

A Houston population at meaningful scale runs to hundreds of GB in FHIR. Options:

- **CSV export** — far smaller, loses resource nesting
- **Spark** over FHIR — heavier, keeps fidelity
- **Both** — FHIR for a small reference cohort, CSV for population aggregates

## Reminder

All prices above are **Synthea's synthetic costs**. They are placeholders. Replacing them with real negotiated rates from Houston transparency files is the entire point of this project.

## Synthea's cost model, inspected directly

Extracted from `synthea.jar`:

```
costs/encounters.csv     9 rows    every encounter type: MIN=75, MODE=75, MAX=75
costs/procedures.csv     3,079 rows  generic national min/mode/max, SNOMED-keyed
costs/medications.csv    190 rows    RxNorm-keyed
costs/*_adjustments.csv               small regional multipliers
```

**Every encounter costs exactly $75** -- telephone call, office visit, and inpatient
admission alike. Procedures carry min/mode/max ranges but they are generic national
estimates ("Prior costs update source" per the comments column). Nothing varies by
facility, and only 190 drugs have any cost at all.

Synthea consumes no CMS feed. These are static hand-maintained tables.

### Why this gap exists

Public CMS pricing data has existed for decades -- Physician Fee Schedule, IPPS/OPPS,
Part B ASP, NADAC. All of it is **Medicare** rates. What a hospital charges a
*commercial* payer was contractually confidential until the 2021 Hospital Price
Transparency rule.

So the new thing is not public pricing data. It is commercial negotiated rates, per
hospital, per payer -- and the ratio between those and Medicare is the story. That
data did not exist when Synthea's cost model was designed.
