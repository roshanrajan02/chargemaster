"""Discover hospital price transparency files via the CMS-mandated cms-hpt.txt.

45 CFR 180 requires each hospital to publish a plain-text discovery file at the
root of its public website naming the machine-readable file (MRF) location.
This finds those files, parses them, and reports what is actually reachable.

Non-compliance is itself a finding: hospitals that 404, refuse connections, or
publish human-readable instructions instead of an mrf-url all get recorded.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict, field

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
TIMEOUT = 30


@dataclass
class Result:
    system: str
    domain: str
    status: str            # ok | no_mrf_url | http_error | unreachable
    http_code: int | None = None
    mrf_urls: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    note: str = ""


def _get(url: str) -> tuple[int | None, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.getcode(), r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # DNS failure, refused connection, TLS error, timeout
        return None, f"{type(e).__name__}: {e}"


def probe(system: str, domain: str) -> Result:
    """Try the CMS-specified location, with and without www."""
    last_code, last_body = None, ""
    for url in (f"https://www.{domain}/cms-hpt.txt", f"https://{domain}/cms-hpt.txt"):
        code, body = _get(url)
        last_code, last_body = code, body
        if code == 200 and body:
            mrfs = re.findall(r"mrf-url:\s*(\S+)", body)
            locs = re.findall(r"location-name:\s*(.+)", body)
            if mrfs:
                return Result(system, domain, "ok", code, mrfs, [l.strip() for l in locs])
            return Result(
                system, domain, "no_mrf_url", code,
                note="cms-hpt.txt present but contains no mrf-url (human-readable text only)",
            )
    if last_code is None:
        return Result(system, domain, "unreachable", None, note=last_body[:120])
    return Result(system, domain, "http_error", last_code)


def run(targets: list[tuple[str, str]], workers: int = 8) -> list[Result]:
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(lambda t: probe(*t), targets))


# Houston-area hospitals and systems.
HOUSTON: list[tuple[str, str]] = [
    ("MD Anderson", "mdanderson.org"),
    ("Houston Methodist", "houstonmethodist.org"),
    ("Memorial Hermann", "memorialhermann.org"),
    ("Baylor St. Luke's / CommonSpirit", "stlukeshealth.org"),
    ("CommonSpirit Health", "commonspirit.org"),
    ("Texas Children's", "texaschildrens.org"),
    ("HCA Houston Healthcare", "hcahoustonhealthcare.com"),
    ("Harris Health System", "harrishealth.org"),
    ("Kelsey-Seybold", "kelsey-seybold.com"),
    ("UTMB Health", "utmbhealth.com"),
    ("Memorial Hermann Surgical", "memorialhermannsurgical.com"),
    ("St. Joseph Medical Center", "sjmctx.com"),
    ("Woman's Hospital of Texas", "womanshospital.com"),
    ("Texas Orthopedic Hospital", "texasorthopedic.com"),
    ("Houston Physicians' Hospital", "houstonphysicianshospital.com"),
    ("Cornerstone Specialty", "cornerstonehospitals.com"),
    ("UT Physicians / UTHealth", "uth.edu"),
    ("Menninger Clinic", "menningerclinic.org"),
]


if __name__ == "__main__":
    results = run(HOUSTON)
    order = {"ok": 0, "no_mrf_url": 1, "http_error": 2, "unreachable": 3}
    results.sort(key=lambda r: (order[r.status], r.system))

    for r in results:
        mark = {"ok": "OK ", "no_mrf_url": "SOFT", "http_error": "HTTP", "unreachable": "DEAD"}[r.status]
        extra = f" ({len(r.mrf_urls)} MRFs)" if r.mrf_urls else f" {r.note or r.http_code or ''}"
        print(f"[{mark}] {r.system:36s} {r.domain:34s}{extra}")

    with open("data/transparency/discovery.json", "w") as fh:
        json.dump([asdict(r) for r in results], fh, indent=2)
    n_ok = sum(r.status == "ok" for r in results)
    print(f"\n{n_ok}/{len(results)} systems expose a machine-readable mrf-url")
