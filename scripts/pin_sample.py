"""Pull every sampled image (linux/amd64, tag `latest`), record the digest it resolved to, and print the targets.yaml
entries for the sample cohort (stage W, id W-<name>). Pinning by digest makes the sample reproducible.

Usage: python scripts/pin_sample.py [--sample results/sampling/sample_YYYYMMDD.json]
Writes results/sampling/sample_pins.json.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "sampling"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", default=None)
    a = ap.parse_args()
    sf = Path(a.sample) if a.sample else sorted(OUT.glob("sample_2*.json"))[-1]
    sample = json.loads(sf.read_text(encoding="utf-8"))["sample"]
    pins = []
    for s in sample:
        ref = f"{s['name']}:latest"
        p = subprocess.run(["docker", "pull", "--platform", "linux/amd64", ref], capture_output=True, text=True)
        if p.returncode != 0:
            pins.append({**s, "error": (p.stderr or p.stdout)[-300:]})
            print(f"FAILED {ref}: {(p.stderr or p.stdout)[-200:]}")
            continue
        digests = json.loads(subprocess.run(["docker", "inspect", "--format", "{{json .RepoDigests}}", ref],
                                            capture_output=True, text=True).stdout or "[]")
        digest = next((d.split("@", 1)[1] for d in digests if d.split("@", 1)[0] in (s["name"], f"docker.io/library/{s['name']}")), None)
        size = subprocess.run(["docker", "image", "inspect", "--format", "{{.Size}}", ref], capture_output=True, text=True).stdout.strip()
        pins.append({**s, "image": f"{ref}@{digest}", "size_bytes": int(size or 0)})
        print(f"{ref}@{digest}  {int(size or 0) / 1e6:.0f} MB")
    (OUT / "sample_pins.json").write_text(json.dumps({"sample_file": sf.relative_to(ROOT).as_posix(), "pins": pins}, indent=1),
                                          encoding="utf-8")
    lines = ["# In-the-wild image sample (P16_STUDY=sample). Drawn by scripts/sample_images.py from the snapshot of all",
             "# Docker Hub official images, pinned by scripts/pin_sample.py. Results go to results/sample/, never mixed",
             "# with the 45-target corpus in targets.yaml. Stage S3: these are ordinary container images.",
             f"# Sample file: {sf.relative_to(ROOT).as_posix()}", "", "targets:"]
    for p in pins:
        if "image" in p:
            lines.append(f'  - {{id: W-{p["name"]}, subject: sample-{p["name"]}, ecosystem: mixed, stage: S3, kind: image, '
                         f'how: pull, image: "{p["image"]}", sample_stratum: {p["stratum"]}}}')
    (ROOT / "targets_sample.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"targets_sample.yaml: {sum('image' in p for p in pins)} targets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
