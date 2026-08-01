"""Normalize payer name strings to canonical entities.

869 distinct strings across the corpus represent far fewer real payers. Nothing
comparative works until these are reconciled -- "United" and "United Healthcare"
must collapse, and any cross-hospital spread computed before that is wrong.

The hard case is Blue Cross Blue Shield. BCBS is a **federation of 30+ independent
licensees**; BCBS of Texas and Anthem BCBS are separate companies with separate
contracts. Collapsing them would be as wrong as leaving Aetna split. So:

  * national carriers  -> collapse aggressively
  * BCBS               -> preserve the licensee where stated; mark bare "BCBS"
                          ambiguous rather than guessing
  * regional plans     -> leave alone unless an explicit alias is known

Every row keeps its raw string. Normalization is additive, never destructive.
"""

from __future__ import annotations

import re

# Canonical entity -> patterns that map to it. Order matters: first match wins,
# so more specific patterns must precede general ones.
CANONICAL: list[tuple[str, list[str]]] = [
    # --- Blue Cross licensees: specific before generic -----------------------
    ("BCBS Anthem",        [r"\banthem\b"]),
    ("BCBS Texas",         [r"bcbs[\s\-_]*tx", r"blue\s*cross.*texas", r"\bbcbstx\b"]),
    ("BCBS Illinois",      [r"bcbs[\s\-_]*il", r"blue\s*cross.*illinois"]),
    ("BCBS Michigan",      [r"bcbs[\s\-_]*mi", r"blue\s*cross.*michigan"]),
    ("BCBS Florida",       [r"bcbs[\s\-_]*fl", r"florida\s*blue"]),
    ("BCBS California",    [r"blue\s*shield.*(california|\bca\b)", r"anthem.*california"]),
    ("BCBS Highmark",      [r"\bhighmark\b"]),
    ("BCBS Carefirst",     [r"\bcarefirst\b"]),
    ("BCBS Premera",       [r"\bpremera\b"]),
    ("BCBS Regence",       [r"\bregence\b"]),
    ("BCBS Wellmark",      [r"\bwellmark\b"]),
    ("BCBS Horizon",       [r"horizon.*blue"]),
    ("BCBS Excellus",      [r"\bexcellus\b"]),
    ("BCBS (unspecified)", [r"^bcbs$", r"^blue\s*cross.*$", r"^bc\s*bs$", r"^blues?$"]),

    # --- national carriers ---------------------------------------------------
    ("UnitedHealthcare",   [r"^united", r"\bunitedhealth", r"\buhc\b", r"\boptum\b",
                            r"\bwellmed\b", r"\bgolden\s*rule\b", r"\bsierra\s*health\b",
                            r"\bpeoples?\s*health\b", r"\boxford\s*health\b"]),
    ("Aetna",              [r"\baetna\b", r"\bcoventry\b"]),
    ("Cigna",              [r"\bcigna\b", r"\bevernorth\b", r"\ballegiance\b",
                            r"\bhealth\s*spring\b", r"\bbravo\s*health\b"]),
    ("Humana",             [r"\bhumana\b"]),
    ("Centene",            [r"\bcentene\b", r"\bambetter\b", r"\bsuperior\b",
                            r"\bwellcare\b", r"\bhealth\s*net\b", r"\bfidelis\b",
                            r"\bpeach\s*state\b", r"\bsunshine\s*health\b"]),
    ("Molina",             [r"\bmolina\b"]),
    ("Elevance",           [r"\belevance\b", r"\bamerigroup\b", r"\bunicare\b",
                            r"\bwellpoint\b", r"\bsimply\s*healthcare\b"]),
    ("Kaiser",             [r"\bkaiser\b"]),
    ("Oscar",              [r"\boscar\b"]),
    ("Bright Health",      [r"\bbright\s*health"]),
    ("Devoted Health",     [r"\bdevoted\b"]),
    ("Alignment Health",   [r"\balignment\b"]),
    ("Clover Health",      [r"\bclover\b"]),

    # --- government ----------------------------------------------------------
    ("Medicare",           [r"^medicare\b", r"\btraditional\s*medicare\b", r"\bcms\b"]),
    ("Medicare Advantage", [r"medicare\s*advantage", r"\bma\s*plan\b", r"\bmapd\b"]),
    ("Medicaid",           [r"^medicaid\b", r"\bstate\s*medicaid\b"]),
    ("TRICARE",            [r"\btricare\b", r"\bchampus\b"]),
    ("VA",                 [r"^va\b", r"veterans?\s*(affairs|administration|care)"]),
    ("Workers Comp",       [r"workers?\s*comp"]),

    # --- networks / TPAs (not insurers, but appear as payers) ----------------
    ("Multiplan",          [r"\bmultiplan\b", r"\bphcs\b"]),
    ("First Health",       [r"first\s*health"]),
    ("HealthSmart",        [r"health\s*smart"]),
    ("Healthcare Highways",[r"healthcare\s*highways"]),
    ("Three Rivers",       [r"three\s*rivers", r"\btrpn\b"]),
]

_COMPILED = [(canon, [re.compile(p, re.I) for p in pats]) for canon, pats in CANONICAL]


def clean(raw: str) -> str:
    """Strip formatting noise so patterns match consistently."""
    s = (raw or "").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[_]+", " ", s)
    s = re.sub(r"\s*[\|/]\s*", " ", s)      # plan qualifiers separated by | or /
    return s.strip(" -–—,.")


def canonical(raw: str) -> tuple[str, bool]:
    """Return (canonical_name, is_confident).

    is_confident is False when the string is recognizably a Blue Cross plan but
    the licensee is not stated -- those rows must not be compared across states.
    """
    s = clean(raw)
    if not s:
        return "", False
    for canon, pats in _COMPILED:
        if any(p.search(s) for p in pats):
            return canon, canon != "BCBS (unspecified)"
    return s, False          # unrecognized: keep as-is, flag as unnormalized



# Blue Cross licensees are state-chartered, so a bare "BCBS" at a Texas hospital
# is almost certainly BCBS of Texas. Resolving by the hospital's state recovers
# a large block of otherwise unusable rows -- but it is an inference, so callers
# must keep the confidence flag and exclude these from cross-state comparisons.
_BCBS_BY_STATE = {
    "TX": "BCBS Texas", "IL": "BCBS Illinois", "MI": "BCBS Michigan",
    "FL": "BCBS Florida", "CA": "BCBS California", "PA": "BCBS Highmark",
    "WA": "BCBS Premera", "OR": "BCBS Regence", "IA": "BCBS Wellmark",
    "NJ": "BCBS Horizon", "NY": "BCBS Excellus", "MD": "BCBS Carefirst",
}


def canonical_with_state(raw: str, state: str | None) -> tuple[str, bool, bool]:
    """Return (canonical_name, is_confident, was_state_inferred)."""
    name, conf = canonical(raw)
    if name == "BCBS (unspecified)" and state and state.upper() in _BCBS_BY_STATE:
        return _BCBS_BY_STATE[state.upper()], False, True
    return name, conf, False


def build_map(names: list[str]) -> dict[str, tuple[str, bool]]:
    return {n: canonical(n) for n in names if n}


if __name__ == "__main__":
    import sys
    sys.path.insert(0, "src")
    from chargemaster.store import connect, settled

    con, tbl = connect(settled())
    rows = con.execute(f"""select payer_name, count(*) n from {tbl}
                           where payer_name is not null and negotiated_dollar is not null
                           group by 1""").fetchall()
    total = sum(n for _, n in rows)

    mapped = {}
    for name, n in rows:
        canon, conf = canonical(name)
        mapped.setdefault(canon, [0, 0, conf])
        mapped[canon][0] += n
        mapped[canon][1] += 1

    known = {c for c, _ in CANONICAL}
    vol_known = sum(v[0] for c, v in mapped.items() if c in known)
    vol_conf = sum(v[0] for c, v in mapped.items() if v[2])

    print(f"distinct raw strings : {len(rows):,}")
    print(f"distinct canonical   : {len(mapped):,}")
    print(f"volume mapped to a known entity : {vol_known:,}/{total:,} ({100*vol_known/total:.1f}%)")
    print(f"volume confidently attributable : {vol_conf:,}/{total:,} ({100*vol_conf/total:.1f}%)")

    print("\nTOP CANONICAL ENTITIES")
    for c, (n, k, conf) in sorted(mapped.items(), key=lambda x: -x[1][0])[:18]:
        flag = "" if conf else "  <- ambiguous"
        print(f"  {n:>13,}  ({k:>3} raw strings)  {c}{flag}")

    print("\nLARGEST UNRECOGNIZED (candidates for the alias table)")
    for c, (n, k, conf) in sorted(
            ((c, v) for c, v in mapped.items() if c not in known),
            key=lambda x: -x[1][0])[:12]:
        print(f"  {n:>13,}  {c[:56]}")
