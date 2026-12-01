"""Draw the in-the-wild image sample from the sampling-frame snapshot (scripts/sample_frame.py).

Frame:      Docker Hub official images (library/*), snapshot results/sampling/official_images_<date>.json
Eligible:   (1) updated within the 12 months before the snapshot;
            (2) a `latest` tag that includes a linux/amd64 image (checked against the Docker Hub tags API);
            (3) not already measured: neither a corpus target nor the base image of one (EXCLUDE_IN_CORPUS);
            (4) not `scratch` (an empty base, no files).
Strata:     the image's first Docker Hub category; images without a category form their own stratum.
Allocation: proportional to the number of eligible images per stratum, at least 1 each, N in total
            (largest-remainder rounding).
Selection:  within a stratum, the most-pulled eligible images.
Output:     results/sampling/sample_<date>.json (selected images and the full eligibility table with reasons).

Usage: python scripts/sample_images.py [--n 30] [--frame results/sampling/official_images_YYYYMMDD.json]
"""
from __future__ import annotations

import argparse
import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "sampling"
UA = {"User-Agent": "sbom-study-sampling"}
# Official repositories already in the corpus as a scanned target or as the base image of one (targets.yaml)
EXCLUDE_IN_CORPUS = {"postgres", "mysql", "ghost", "mongo", "debian", "ubuntu", "alpine", "python", "node", "nginx",
                     "eclipse-temurin", "busybox"}


def latest_amd64(name: str) -> tuple[bool, str]:
    url = f"https://hub.docker.com/v2/repositories/library/{name}/tags/latest"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                d = json.loads(r.read())
            archs = {(i.get("os"), i.get("architecture")) for i in d.get("images", [])}
            return ("linux", "amd64") in archs, ",".join(sorted(f"{o}/{a}" for o, a in archs))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False, "no latest tag"
            time.sleep(5 * (attempt + 1))
        except Exception:   # noqa: BLE001 - retried
            time.sleep(5 * (attempt + 1))
    return False, "tags API unreachable"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--frame", default=None)
    a = ap.parse_args()
    frame_file = Path(a.frame) if a.frame else sorted(OUT.glob("official_images_*.json"))[-1]
    frame = json.loads(frame_file.read_text(encoding="utf-8"))
    snap = datetime.fromisoformat(frame["retrieved_utc"])
    cutoff = (snap - timedelta(days=365)).isoformat()

    table = []
    for img in frame["images"]:
        reason = None
        if img["name"] == "scratch":
            reason = "empty base image"
        elif img["name"] in EXCLUDE_IN_CORPUS:
            reason = "already in corpus"
        elif (img["last_updated"] or "") < cutoff:
            reason = "not updated in the last 12 months"
        archs = ""
        if reason is None:
            ok, archs = latest_amd64(img["name"])
            if not ok:
                reason = f"no linux/amd64 latest ({archs})"
        table.append({**img, "stratum": img["categories"][0] if img["categories"] else "uncategorized",
                      "eligible": reason is None, "reason": reason or "", "latest_platforms": archs})

    elig = [r for r in table if r["eligible"]]
    strata = {}
    for r in elig:
        strata.setdefault(r["stratum"], []).append(r)
    # proportional allocation, at least 1 per stratum, largest remainder
    alloc = {s: 1 for s in strata}
    rest = a.n - len(alloc)
    if rest < 0:
        raise SystemExit(f"{len(strata)} strata need at least {len(strata)} images; n={a.n}")
    quota = {s: rest * len(v) / len(elig) for s, v in strata.items()}
    for s in strata:
        alloc[s] += min(int(math.floor(quota[s])), len(strata[s]) - 1)
    left = a.n - sum(alloc.values())
    for s in sorted(strata, key=lambda s: -(quota[s] - math.floor(quota[s]))):
        if left <= 0:
            break
        if alloc[s] < len(strata[s]):
            alloc[s] += 1
            left -= 1
    sample = []
    for s, v in sorted(strata.items()):
        v.sort(key=lambda r: -(r["pull_count"] or 0))
        for r in v[:alloc[s]]:
            r["selected"] = True
            sample.append({"name": r["name"], "stratum": s, "pull_count": r["pull_count"],
                           "pull_rank_in_frame": next(i for i, x in enumerate(frame["images"], 1) if x["name"] == r["name"])})
    out = {"frame": frame_file.relative_to(ROOT).as_posix(), "frame_retrieved_utc": frame["retrieved_utc"],
           "n": len(sample), "frame_size": len(table), "eligible": len(elig),
           "allocation": {s: alloc[s] for s in sorted(alloc)}, "stratum_sizes": {s: len(v) for s, v in sorted(strata.items())},
           "excluded_by_reason": {}, "sample": sample, "table": table}
    for r in table:
        if not r["eligible"]:
            key = r["reason"].split(" (")[0]
            out["excluded_by_reason"][key] = out["excluded_by_reason"].get(key, 0) + 1
    f = OUT / f"sample_{snap:%Y%m%d}.json"
    f.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"frame {len(table)}, eligible {len(elig)}, sample {len(sample)} -> {f.relative_to(ROOT).as_posix()}")
    print("excluded:", out["excluded_by_reason"])
    print("allocation:", out["allocation"])
    for r in sample:
        print(f"  {r['stratum']:32} {r['name']:22} pulls={r['pull_count']:>14,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
