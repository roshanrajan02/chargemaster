"""Run cms-hpt.txt discovery across all configured health systems."""
import json, sys, collections
sys.path.insert(0, "src")
from chargemaster.discover import run
from chargemaster.systems import ALL

targets = [(s, d) for s, d, _ in ALL]
state_of = {d: st for _, d, st in ALL}
results = run(targets, workers=12)

by_state = collections.defaultdict(lambda: {"ok": 0, "fail": 0, "mrfs": 0})
for r in results:
    st = state_of[r.domain]
    if r.status == "ok":
        by_state[st]["ok"] += 1; by_state[st]["mrfs"] += len(r.mrf_urls)
    else:
        by_state[st]["fail"] += 1

order = {"ok": 0, "no_mrf_url": 1, "http_error": 2, "unreachable": 3}
results.sort(key=lambda r: (state_of[r.domain], order[r.status], r.system))
for r in results:
    mark = {"ok": "OK  ", "no_mrf_url": "SOFT", "http_error": "HTTP", "unreachable": "DEAD"}[r.status]
    extra = f"{len(r.mrf_urls):4d} MRFs" if r.mrf_urls else f"     {r.http_code or 'x'}"
    print(f"[{state_of[r.domain]}] {mark} {r.system[:34]:36s} {extra}")

print()
tot_mrf = 0
for st, c in sorted(by_state.items()):
    print(f"  {st}: {c['ok']}/{c['ok']+c['fail']} systems -> {c['mrfs']} facility MRFs")
    tot_mrf += c["mrfs"]
print(f"\nTOTAL: {tot_mrf} facility MRFs discovered")
json.dump([r.__dict__ for r in results], open("data/transparency/discovery_txwa.json", "w"), indent=2)
