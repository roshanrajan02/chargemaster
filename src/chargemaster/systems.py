"""Health system domains for cms-hpt.txt discovery.

CMS publishes no central index of hospital MRF URLs -- the per-domain
cms-hpt.txt file is the discovery mechanism. Systems typically publish one
discovery file covering every facility they own, so probing system domains
yields far more facilities than probing hospitals individually.

Starting with TX and WA; national coverage grows by extending these lists.
"""

TX = [
    # Houston metro (verified working)
    ("MD Anderson", "mdanderson.org"),
    ("Houston Methodist", "houstonmethodist.org"),
    ("Memorial Hermann", "memorialhermann.org"),
    ("Texas Children's", "texaschildrens.org"),
    ("HCA Houston Healthcare", "hcahoustonhealthcare.com"),
    ("Harris Health System", "harrishealth.org"),
    ("UTMB Health", "utmbhealth.com"),
    ("Cornerstone Specialty", "cornerstonehospitals.com"),
    ("Menninger Clinic", "menningerclinic.org"),
    ("Texas Orthopedic Hospital", "texasorthopedic.com"),
    ("Woman's Hospital of Texas", "womanshospital.com"),
    # Statewide / other metros
    ("Baylor Scott & White", "bswhealth.com"),
    ("Texas Health Resources", "texashealth.org"),
    ("CHRISTUS Health", "christushealth.org"),
    ("Methodist Health System (Dallas)", "methodisthealthsystem.org"),
    ("Parkland Health", "parklandhospital.com"),
    ("UT Southwestern", "utswmed.org"),
    ("Cook Children's", "cookchildrens.org"),
    ("Driscoll Children's", "driscollchildrens.org"),
    ("University Health (San Antonio)", "universityhealth.com"),
    ("Covenant Health", "covenanthealth.org"),
    ("Hendrick Health", "hendrickhealth.org"),
    ("Midland Health", "midlandhealth.org"),
    ("Hospitals of Providence (El Paso)", "thehospitalsofprovidence.com"),
    ("University Medical Center El Paso", "umcelpaso.org"),
    ("Medical City Healthcare (HCA)", "medicalcityhealthcare.com"),
    ("St. David's HealthCare (HCA)", "stdavids.com"),
    ("Ascension Texas", "healthcare.ascension.org"),
    ("Tenet Health", "tenethealth.com"),
    ("Shannon Health", "shannonhealth.com"),
    ("Valley Baptist (Tenet)", "valleybaptist.net"),
    ("DHR Health", "dhrhealth.com"),
    ("Scott & White Temple", "sw.org"),
]

WA = [
    ("Providence (WA)", "providence.org"),
    ("Swedish Health Services", "swedish.org"),
    ("MultiCare Health System", "multicare.org"),
    ("UW Medicine", "uwmedicine.org"),
    ("Virginia Mason Franciscan Health", "vmfh.org"),
    ("Overlake Medical Center", "overlakehospital.org"),
    ("EvergreenHealth", "evergreenhealth.com"),
    ("PeaceHealth", "peacehealth.org"),
    ("Confluence Health", "confluencehealth.org"),
    ("Kadlec", "kadlec.org"),
    ("Seattle Children's", "seattlechildrens.org"),
    ("Skagit Regional Health", "skagitregionalhealth.org"),
    ("Astria Health", "astria.health"),
    ("Yakima Valley Memorial", "yakimamemorial.org"),
    ("Olympic Medical Center", "olympicmedical.org"),
    ("WhidbeyHealth", "whidbeyhealth.org"),
    ("Pullman Regional Hospital", "pullmanregional.org"),
    ("Samaritan Healthcare", "samaritanhealthcare.com"),
    ("Jefferson Healthcare", "jeffersonhealthcare.org"),
    ("Kittitas Valley Healthcare", "kvhealthcare.org"),
    ("Central Washington Hospital", "cwhs.com"),
    ("Tri-State Memorial", "tristatehospital.org"),
    ("Summit Pacific Medical Center", "summitpacificmedicalcenter.org"),
    ("MultiCare Deaconess (Spokane)", "multicaredeaconess.org"),
]

# Multi-state systems that also cover TX and WA facilities.
NATIONAL = [
    ("CommonSpirit Health", "commonspirit.org"),
    ("HCA Healthcare", "hcahealthcare.com"),
    ("Ascension", "ascension.org"),
    ("Trinity Health", "trinity-health.org"),
    ("Universal Health Services", "uhsinc.com"),
    ("LifePoint Health", "lifepointhealth.net"),
    ("Steward Health Care", "steward.org"),
    ("Select Medical", "selectmedical.com"),
    ("Encompass Health", "encompasshealth.com"),
    ("Kindred Healthcare", "kindredhealthcare.com"),
]

ALL = [(s, d, "TX") for s, d in TX] + [(s, d, "WA") for s, d in WA] + \
      [(s, d, "US") for s, d in NATIONAL]
