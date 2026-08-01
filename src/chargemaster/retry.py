"""Tiered retry for hospitals whose cms-hpt.txt is blocked or incomplete.

Bot-blocking of price transparency files is a documented, systemic problem
(GAO-25-106995; Serif Health). CMS rule 45 CFR 180.50 requires these files be
accessible "without any other impediment", so a WAF that blocks automated
retrieval is arguably itself non-compliance. Every failure here is recorded
rather than silently dropped.

Tiers, cheapest first:
  1. python urllib + browser UA        (already tried by discover.py)
  2. system curl, HTTP/2, full browser header set
     -- curl's TLS fingerprint differs from python's, which defeats naive
        JA3-based blocking, and many WAFs flag HTTP/1.1 from a "browser"
  3. fetch the human-facing source-page-url and scrape it for MRF links
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass, field

HEADERS = [
    "-H", "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "-H", "Accept-Language: en-US,en;q=0.9",
    "-H", "Accept-Encoding: gzip, deflate, br",
    "-H", "Sec-Fetch-Dest: document",
    "-H", "Sec-Fetch-Mode: navigate",
    "-H", "Sec-Fetch-Site: none",
    "-H", "Sec-Fetch-User: ?1",
    "-H", "Upgrade-Insecure-Requests: 1",
    "-H", "Sec-CH-UA: \"Chromium\";v=\"126\", \"Not:A-Brand\";v=\"24\"",
    "-H", "Sec-CH-UA-Platform: \"macOS\"",
    "-H", "Cache-Control: max-age=0",
]

MRF_EXT = re.compile(r"\.(json|csv|xlsx|xls|zip)(\?|$)", re.I)
STANDARD_CHARGES = re.compile(r"standardcharges|standard_charges|standard-charges", re.I)


@dataclass
class Retry:
    system: str
    domain: str
    tier: str = "none"
    status: str = "still_blocked"
    mrf_urls: list[str] = field(default_factory=list)
    note: str = ""


def curl(url: str, timeout: int = 45) -> tuple[int, str]:
    """curl with HTTP/2 + a full browser header set."""
    cmd = ["curl", "-sSL", "--http2", "--compressed", "-m", str(timeout),
           "-w", "\n__HTTP_CODE__%{http_code}", *HEADERS, url]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 20)
        body = p.stdout
        m = re.search(r"__HTTP_CODE__(\d+)$", body)
        code = int(m.group(1)) if m else 0
        return code, body[: m.start()] if m else body
    except Exception as e:
        return 0, f"{type(e).__name__}"


def parse_hpt(body: str) -> tuple[list[str], list[str]]:
    return re.findall(r"mrf-url:\s*(\S+)", body), re.findall(r"source-page-url:\s*(\S+)", body)


def scrape_page(url: str) -> list[str]:
    """Last resort: pull MRF-looking links off the human-facing page."""
    code, body = curl(url, timeout=60)
    if code != 200:
        return []
    hrefs = re.findall(r'href=["\']([^"\']+)["\']', body, re.I)
    hits = []
    for h in hrefs:
        if MRF_EXT.search(h) and (STANDARD_CHARGES.search(h) or "transparen" in h.lower()):
            if h.startswith("//"):
                h = "https:" + h
            elif h.startswith("/"):
                base = re.match(r"(https?://[^/]+)", url)
                h = (base.group(1) if base else "") + h
            hits.append(h)
    return list(dict.fromkeys(hits))[:40]


def attempt(system: str, domain: str) -> Retry:
    # Tier 2 -- curl with HTTP/2 and full headers
    for host in (f"https://www.{domain}", f"https://{domain}"):
        code, body = curl(f"{host}/cms-hpt.txt")
        if code == 200 and body.strip():
            mrfs, pages = parse_hpt(body)
            if mrfs:
                return Retry(system, domain, "curl_http2", "recovered", mrfs)
            # Tier 3 -- file exists but names no MRF; scrape the page it points to
            for p in pages[:2]:
                found = scrape_page(p)
                if found:
                    return Retry(system, domain, "page_scrape", "recovered", found,
                                 note=f"scraped from {p[:70]}")
            return Retry(system, domain, "curl_http2", "no_mrf_url",
                         note="cms-hpt.txt reachable but names no mrf-url")
        if code in (403, 401):
            return Retry(system, domain, "curl_http2", "still_blocked",
                         note=f"WAF returned {code} despite full browser headers")
    return Retry(system, domain, "curl_http2", "not_found", note=f"last code {code}")


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "data/transparency/discovery_txwa.json"
    prior = json.load(open(src))
    failures = [(r["system"], r["domain"]) for r in prior if r["status"] != "ok"]
    print(f"retrying {len(failures)} failures\n")

    out = []
    for s, d in failures:
        r = attempt(s, d)
        out.append(r.__dict__)
        mark = {"recovered": "WIN ", "still_blocked": "WAF ",
                "no_mrf_url": "SOFT", "not_found": "404 "}[r.status]
        detail = f"{len(r.mrf_urls):3d} MRFs via {r.tier}" if r.mrf_urls else r.note[:56]
        print(f"[{mark}] {s[:32]:34s} {detail}")

    won = sum(x["status"] == "recovered" for x in out)
    gained = sum(len(x["mrf_urls"]) for x in out)
    print(f"\nrecovered {won}/{len(failures)} systems, +{gained} facility MRFs")
    json.dump(out, open("data/transparency/retry_results.json", "w"), indent=2)
