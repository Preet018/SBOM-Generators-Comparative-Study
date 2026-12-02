"""Re-check the Trivy findings on its newest release (0.77.0, published 2 Dec 2026): does each behaviour still occur?

  probe       controlled image with one regular and one hard-linked package.json (variants/probes/npm-hardlink):
              is each package reported?  0.76.2: rootcause_evidence_images.csv;  0.77.0: fresh run
  X-ghost     pnpm-installed Ghost: application npm packages found strictly
              0.76.2: the study's SBOM (default config, rep 1);  0.77.0: fresh run, same command
  upstream    `trivy sbom` on Syft's SBOM of debian:bookworm-slim (O-debian) against `trivy sbom` on Trivy's own SBOM
              of the same image: distinct CVEs found. Syft records the source package only in the purl qualifier
              `upstream`; if Trivy does not read it, most operating-system CVEs are lost. Both versions are run fresh
              with the same frozen vulnerability database (work/cache/trivy-vuln), offline.

Output: results/tables/rootcause_recheck_trivy.csv (check, description, trivy_0.76.2, trivy_0.77.0)
Usage:  python scripts/recheck_trivy.py
"""
from __future__ import annotations

import json
import subprocess

import pandas as pd

from common import IMAGES_DIR, RESULTS_DIR, ROOT, WORK, log, plain
from recheck_versions import LOCK, gt, strict_hits

OLD, NEW = "0.76.2", "0.77.0"
IMG = {OLD: LOCK["TRIVY_IMAGE"], NEW: LOCK["TRIVY_RECHECK_IMAGE"]}
OUT = WORK / "sboms" / "recheck" / f"trivy-{NEW}"
TABLE = RESULTS_DIR / "tables" / "rootcause_recheck_trivy.csv"
JAVA_DB, VULN_DB = WORK / "cache" / "trivy", WORK / "cache" / "trivy-vuln"


def docker(cmd: list[str], logname: str) -> int:
    p = subprocess.run(["docker", "run", "--rm", *cmd], capture_output=True, text=True, encoding="utf-8", errors="replace")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{logname}.log").write_text(f"$ docker run --rm {' '.join(cmd)}\n# exit={p.returncode}\n{p.stdout}\n{p.stderr}",
                                        encoding="utf-8")
    return p.returncode


def sbom_of_image(version: str, tar, stem: str) -> dict:
    """Same command as the study's default image run (scripts/run_tools.py)."""
    rc = docker(["-v", f"{plain(tar.parent)}:/img:ro", "-v", f"{plain(OUT)}:/out", "-v", f"{plain(JAVA_DB)}:/cache",
                 IMG[version], "image", "--cache-dir", "/cache", "--skip-java-db-update", "--skip-db-update",
                 "--format", "cyclonedx", "--output", f"/out/{stem}.json", "--input", f"/img/{tar.name}"], stem)
    log(f"trivy {version} image {tar.name}: exit {rc}")
    return json.loads((OUT / f"{stem}.json").read_text(encoding="utf-8"))


def cves_from_sbom(version: str, sbom, stem: str) -> set[str]:
    """Same command as the study's RQ5 scans (scripts/vuln_scan.py), frozen database, offline."""
    rc = docker(["-v", f"{plain(sbom.parent)}:/in:ro", "-v", f"{plain(OUT)}:/out", "-v", f"{plain(VULN_DB)}:/cache",
                 IMG[version], "sbom", "--cache-dir", "/cache", "--skip-db-update", "--skip-java-db-update", "--offline-scan",
                 "--format", "json", "--output", f"/out/{stem}.json", f"/in/{sbom.name}"], stem)
    log(f"trivy {version} sbom {sbom.name}: exit {rc}")
    d = json.loads((OUT / f"{stem}.json").read_text(encoding="utf-8"))
    return {v["VulnerabilityID"] for r in d.get("Results") or [] for v in r.get("Vulnerabilities") or []}


def main() -> int:
    rows = []

    def add(check, desc, old, new):
        rows.append({"check": check, "description": desc, f"trivy_{OLD}": old, f"trivy_{NEW}": new})
        log(f"  {check}: {OLD}={old}  {NEW}={new}")

    # 1. hard-link probe
    probe = WORK / "tmp" / "probe" / "probe.tar"
    if not probe.exists():
        raise SystemExit("missing work/tmp/probe/probe.tar: run scripts/rootcause_evidence.py --images first")
    ev = pd.read_csv(RESULTS_DIR / "tables" / "rootcause_evidence_images.csv").set_index("id").value
    new_probe = json.dumps(sbom_of_image(NEW, probe, "probe"))
    for pkg in ("regular-pkg", "linked-pkg"):
        key = pkg.replace("-", "_")
        add(f"probe_{key}", f"reports the {pkg.split('-')[0]} package of the hard-link probe (1 = yes)",
            int(ev[f"probe_trivy_{key}"]), int(f"pkg:npm/{pkg}@" in new_probe))

    # 2. Ghost: application packages installed by pnpm (hard links in the image layer)
    comps = gt("X-ghost")["components"]
    app = {i for i, c in enumerate(comps) if c["tier"] == "primary" and c["eco"] == "npm"
           and c["paths"][0].startswith("var/lib/ghost/") and "/.pnpm/" in c["paths"][0]}
    sbom_of_image(NEW, IMAGES_DIR / "X-ghost.tar", "X-ghost")
    old_sbom = ROOT / "work" / "sboms" / "default" / "trivy" / "rep1" / "X-ghost.json"
    add("ghost_app_npm_found", f"Ghost application npm packages found strictly (of {len(app)})",
        len(strict_hits(old_sbom, "X-ghost")[1] & app), len(strict_hits(OUT / "X-ghost.json", "X-ghost")[1] & app))

    # 3. source package from Syft's purl qualifier `upstream`: CVEs from Syft's SBOM vs from Trivy's own SBOM
    syft_sbom = ROOT / "work" / "sboms" / "default" / "syft" / "rep1" / "O-debian.json"
    own_sbom = ROOT / "work" / "sboms" / "default" / "trivy" / "rep1" / "O-debian.json"
    found = {v: (len(cves_from_sbom(v, syft_sbom, f"O-debian-syft-{v}")), len(cves_from_sbom(v, own_sbom, f"O-debian-own-{v}")))
             for v in (OLD, NEW)}
    add("debian_cves_from_syft_sbom", "distinct CVEs that trivy sbom finds in Syft's SBOM of debian:bookworm-slim",
        found[OLD][0], found[NEW][0])
    add("debian_cves_from_own_sbom", "distinct CVEs that trivy sbom finds in Trivy's own SBOM of the same image",
        found[OLD][1], found[NEW][1])

    TABLE.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(TABLE, index=False)
    log(f"-> {TABLE.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
