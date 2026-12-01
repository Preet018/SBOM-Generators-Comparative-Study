"""Sampling frame for the in-the-wild image sample: every Docker Hub *official image* (library/*), with pull count,
categories and last update, snapshot to results/sampling/official_images_<date>.json.

The sample itself is drawn by scripts/sample_images.py from this snapshot, so it can be re-drawn exactly.
Usage: python scripts/sample_frame.py
"""
from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "sampling"
API = "https://hub.docker.com/v2/repositories/library/?page_size=100&ordering=<order>"
UA = {"User-Agent": "sbom-study-sampling-frame"}


def get(url: str) -> dict:
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.loads(r.read())
        except Exception:   # noqa: BLE001 - retried
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(url)


def main() -> int:
    # Anonymous paging stops after the first 100 results (later pages return 403), so the frame is fetched twice,
    # sorted by pull count in each direction, and merged; the merge must contain every repository the API counts.
    by_name, total = {}, None
    for order in ("pull_count", "-pull_count"):
        d = get(f"https://hub.docker.com/v2/repositories/library/?page_size=100&ordering={order}")
        total = d["count"]
        for r in d["results"]:
            by_name[r["name"]] = r
    if len(by_name) != total:
        raise SystemExit(f"frame incomplete: {len(by_name)} of {total} official images retrieved")
    repos = list(by_name.values())
    rows = [{"name": r["name"], "pull_count": r.get("pull_count"), "star_count": r.get("star_count"),
             "categories": [c["slug"] for c in r.get("categories") or []], "last_updated": r.get("last_updated"),
             "status": r.get("status_description"), "description": (r.get("description") or "")[:160]}
            for r in repos]
    rows.sort(key=lambda x: -(x["pull_count"] or 0))
    stamp = datetime.now(timezone.utc)
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"official_images_{stamp:%Y%m%d}.json"
    f.write_text(json.dumps({"retrieved_utc": stamp.isoformat(timespec="seconds"), "source": API,
                             "count": len(rows), "images": rows}, indent=1), encoding="utf-8")
    print(f"{len(rows)} official images -> {f.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
