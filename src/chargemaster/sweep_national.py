"""National cms-hpt.txt discovery across all configured systems."""
import json, sys, collections
sys.path.insert(0, "src")
from chargemaster.discover import run
from chargemaster.systems import ALL_NATIONAL

seen=set(); targets=[]
for s,d,st in ALL_NATIONAL:
    if d in seen: continue
    seen.add(d); targets.append((s,d))
print(f"probing {len(targets)} unique domains\n", flush=True)
res = run(targets, workers=14)
ok=[r for r in res if r.status=="ok"]
ok.sort(key=lambda r:-len(r.mrf_urls))
for r in ok[:26]:
    print(f"  {len(r.mrf_urls):4d} MRFs  {r.system[:44]}")
print(f"\n{len(ok)}/{len(res)} systems reachable | {sum(len(r.mrf_urls) for r in ok)} facility MRFs")
print("failure modes:", dict(collections.Counter(r.status for r in res if r.status!="ok")))
json.dump([r.__dict__ for r in res], open("data/transparency/discovery_national.json","w"), indent=2)
