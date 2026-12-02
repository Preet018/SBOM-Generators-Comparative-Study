"""Re-check the cdxgen root causes on a newer release: does each behaviour still occur?

Every check is measured the same way on the version used in the study (its SBOMs and run records from the default
configuration, rep 1) and on the newer release (fresh runs on the same inputs, written to work/sboms/recheck/).
Syft, Trivy and Grype were already at their latest releases when this was run, so only cdxgen is re-checked.

  probe        controlled image with one regular and one hard-linked package.json (variants/probes/npm-hardlink)
  X-ghost      pnpm-installed Ghost: application packages found; identities that exist only in a pnpm store
  J-P          libraries shaded into a JAR (only the first pom.properties read?)
  P-S3-distroless  Python packages installed outside site-packages
  P-S3-pred    Rust crates from SBOMs embedded in wheels (a strength); SPDX packages with a primary purpose
  G-S1         Gradle source tree whose build fails: exit code and Maven components reported
  C-S1         empty project: does the SPDX export abort the run?
  source code  the code lines named as root causes, searched in the tool's own image

Output: results/tables/rootcause_recheck.csv (check, description, old value, new value).
Usage:  python scripts/recheck_versions.py
"""
from __future__ import annotations

import json
import shutil
import subprocess

import pandas as pd

from common import IMAGES_DIR, RESULTS_DIR, ROOT, WORK, load_catalog, log, plain, scan_path
from normalize import load_sbom
from score import STRICT, GTIndex

LOCK = {k: v.split()[0] for k, v in (l.split("=", 1) for l in (ROOT / "tools" / "versions.lock").read_text(
    encoding="utf-8").splitlines() if "=" in l and not l.startswith("#"))}
OLD_IMAGE, NEW_IMAGE = LOCK["CDXGEN_IMAGE"], LOCK["CDXGEN_RECHECK_IMAGE"]
OLD, NEW = "13.2.0", "13.9.0"
OUT = WORK / "sboms" / "recheck" / f"cdxgen-{NEW}"
TMP = WORK / "tmp" / "recheck"
TABLE = RESULTS_DIR / "tables" / "rootcause_recheck.csv"


def gt(tid: str) -> dict:
    return json.loads((ROOT / "ground_truth" / f"{tid}.json").read_text(encoding="utf-8"))


def strict_hits(sbom_path, tid: str) -> tuple[list, set]:
    """Indexes of the target's GT components that the SBOM matches strictly (same rule as score.py)."""
    idx = GTIndex(gt(tid))
    hits = set()
    for c in load_sbom(sbom_path)["components"]:
        cls, gi = idx.match(c)
        if gi is not None and cls in STRICT:
            hits.add(gi)
    return idx.comps, hits


def run_cdxgen(image: str, tid: str, args: list[str], mounts: list[str], stem: str) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    cmd = ["docker", "run", "--rm", "-e", "CDXGEN_NO_PROGRESS=1", "-v", f"{plain(OUT)}:/out", *mounts, image,
           "-o", f"/out/{stem}.json", "--no-progress", *args]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (OUT / f"{stem}.log").write_text(f"$ {' '.join(cmd[cmd.index(image):])}\n# exit={p.returncode}\n{p.stdout}\n{p.stderr}",
                                     encoding="utf-8")
    log(f"cdxgen {NEW} on {tid}: exit {p.returncode}")
    return p.returncode


def run_image(tid: str) -> int:
    return run_cdxgen(NEW_IMAGE, tid, ["-t", "docker", f"/img/{tid}.tar"], ["-v", f"{plain(IMAGES_DIR)}:/img:ro"], tid)


def run_dir(tid: str, formats: str | None = None) -> int:
    target = next(t for t in load_catalog()["targets"] if t["id"] == tid)
    copy = TMP / tid
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(scan_path(target), copy, symlinks=True)
    extra = ["--format", formats] if formats else []
    return run_cdxgen(NEW_IMAGE, tid, [*extra, "/t"], ["-v", f"{plain(copy)}:/t"], tid)


def old_sbom(tid: str, spdx: bool = False):
    return ROOT / "work" / "sboms" / "default" / "cdxgen" / "rep1" / f"{tid}{'.spdx' if spdx else ''}.json"


def old_run(tid: str, formats: list[str]) -> dict:
    runs = json.loads((RESULTS_DIR / "tool_runs.json").read_text(encoding="utf-8"))["runs"]
    return next(r for r in runs if r["tool"] == "cdxgen" and r["config"] == "default" and r["rep"] == 1
                and r["target"] == tid and r["formats"] == formats)


def grep_image(image: str, pattern: str) -> int:
    """Number of source lines in the tool's installed JavaScript that contain the pattern."""
    p = subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", image, "-c",
                        f"grep -rF --include=*.js -e '{pattern}' / 2>/dev/null | grep -v node_modules/.*/node_modules | wc -l"],
                       capture_output=True, text=True)
    return int((p.stdout.strip() or "0").splitlines()[-1])


def main() -> int:
    rows = []

    def add(check, desc, old, new):
        rows.append({"check": check, "description": desc, f"cdxgen_{OLD}": old, f"cdxgen_{NEW}": new})
        log(f"  {check}: {OLD}={old}  {NEW}={new}")

    # 1. controlled hard-link probe (image built by rootcause_evidence.py --images, saved in work/tmp/probe/)
    probe = WORK / "tmp" / "probe" / "probe.tar"
    if not probe.exists():
        raise SystemExit("missing work/tmp/probe/probe.tar: run scripts/rootcause_evidence.py --images first")
    run_cdxgen(NEW_IMAGE, "probe", ["-t", "docker", "/i/probe.tar"], ["-v", f"{plain(probe.parent)}:/i:ro"], "probe")
    new_probe = (OUT / "probe.json").read_text(encoding="utf-8")
    ev = pd.read_csv(RESULTS_DIR / "tables" / "rootcause_evidence_images.csv").set_index("id").value
    for pkg in ("regular-pkg", "linked-pkg"):
        key = pkg.replace("-", "_")
        add(f"probe_{key}", f"reports the {pkg.split('-')[0]} package of the hard-link probe (1 = yes)",
            int(ev[f"probe_cdxgen_{key}"]), int(f"pkg:npm/{pkg}@" in new_probe))

    # 2. Ghost (pnpm): application packages found, and identities that exist only in a pnpm store
    for tid in ("X-ghost", "J-P", "P-S3-distroless", "P-S3-pred"):
        if not (OUT / f"{tid}.json").exists():
            run_image(tid)
    comps = gt("X-ghost")["components"]
    app = {i for i, c in enumerate(comps) if c["tier"] == "primary" and c["eco"] == "npm"
           and c["paths"][0].startswith("var/lib/ghost/") and "/.pnpm/" in c["paths"][0]}
    only_pnpm = {i for i, c in enumerate(comps) if c["eco"] == "npm" and all("/.pnpm/" in p for p in c["paths"])}
    found = {v: strict_hits(p, "X-ghost")[1] for v, p in ((OLD, old_sbom("X-ghost")), (NEW, OUT / "X-ghost.json"))}
    add("ghost_app_npm_found", f"Ghost application npm packages found strictly (of {len(app)})",
        len(found[OLD] & app), len(found[NEW] & app))
    add("ghost_pnpm_only_found", f"identities that exist only in a pnpm store found (of {len(only_pnpm)})",
        len(found[OLD] & only_pnpm), len(found[NEW] & only_pnpm))

    # 3. shaded libraries in J-P
    comps = gt("J-P")["components"]
    shaded = {i for i, c in enumerate(comps) if c["tier"] == "primary" and c["mechanism"] in ("shaded", "shaded-relocated")}
    for v, p in ((OLD, old_sbom("J-P")), (NEW, OUT / "J-P.json")):
        found[v] = strict_hits(p, "J-P")[1]
    add("shaded_found", f"libraries shaded into a JAR found (of {len(shaded)})", len(found[OLD] & shaded), len(found[NEW] & shaded))

    # 4. Python packages outside site-packages (distroless image, pip install --target)
    comps = gt("P-S3-distroless")["components"]
    py = {i for i, c in enumerate(comps) if c["tier"] == "primary" and c["eco"] == "pypi"}
    for v, p in ((OLD, old_sbom("P-S3-distroless")), (NEW, OUT / "P-S3-distroless.json")):
        found[v] = strict_hits(p, "P-S3-distroless")[1]
    add("python_outside_site_packages_found", f"Python packages installed with pip --target found (of {len(py)})",
        len(found[OLD] & py), len(found[NEW] & py))

    # 5. Rust crates from SBOMs embedded in wheels (a strength of cdxgen)
    comps = gt("P-S3-pred")["components"]
    crates = {i for i, c in enumerate(comps) if c["tier"] == "primary" and c["mechanism"] == "wheel-embedded-sbom"}
    for v, p in ((OLD, old_sbom("P-S3-pred")), (NEW, OUT / "P-S3-pred.json")):
        found[v] = strict_hits(p, "P-S3-pred")[1]
    add("wheel_embedded_crates_found", f"Rust crates from SBOMs embedded in wheels found (of {len(crates)})",
        len(found[OLD] & crates), len(found[NEW] & crates))

    # 6. Gradle project whose build fails (missing Java 17 toolchain in the tool's image)
    rc = run_dir("G-S1")
    text = (OUT / "G-S1.log").read_text(encoding="utf-8", errors="replace")
    old = old_run("G-S1", ["cyclonedx", "spdx"])
    old_log = (ROOT / "work" / "logs" / "tools" / "default-cdxgen-rep1-G-S1-cyclonedx+spdx.log").read_text(encoding="utf-8", errors="replace")
    maven = lambda p: sum(1 for c in load_sbom(p)["components"] if c["eco"] == "maven") if p.exists() else 0
    add("gradle_build_failed", "Gradle build failure in the log (1 = yes)",
        int("Build failed" in old_log or "BUILD FAILED" in old_log), int("Build failed" in text or "BUILD FAILED" in text))
    add("gradle_exit_code", "exit code on the Gradle source tree", old["exit_code"], rc)
    add("gradle_maven_components", "Maven components reported for the Gradle source tree", maven(old_sbom("G-S1")), maven(OUT / "G-S1.json"))

    # 7. empty project: SPDX export
    rc = run_dir("C-S1", "cyclonedx,spdx")
    add("empty_project_spdx_exit", "exit code with CycloneDX + SPDX output on a project without components",
        old_run("C-S1", ["cyclonedx", "spdx"])["exit_code"], rc)

    # 8. SPDX 3 output: packages with a primary purpose (P-S3-pred, rerun with both formats)
    if not (OUT / "P-S3-pred-spdx.spdx.json").exists():
        run_cdxgen(NEW_IMAGE, "P-S3-pred", ["--format", "cyclonedx,spdx", "-t", "docker", "/img/P-S3-pred.tar"],
                   ["-v", f"{plain(IMAGES_DIR)}:/img:ro"], "P-S3-pred-spdx")

    def purpose(p):
        if not p.exists():
            return "no SPDX output"
        g = json.loads(p.read_text(encoding="utf-8")).get("@graph", [])
        pk = [e for e in g if str(e.get("type", "")).endswith("Package")]
        return f"{sum(1 for e in pk if e.get('software_primaryPurpose'))}/{len(pk)}"
    add("spdx_packages_with_purpose", "SPDX 3 packages that state a primary purpose (P-S3-pred)",
        purpose(old_sbom("P-S3-pred", spdx=True)), purpose(OUT / "P-S3-pred-spdx.spdx.json"))

    # 9. the code lines named as root causes, in each version's own image
    for check, pat, desc in (
            ("code_404_ignored", 'includes("404")', "Maven search errors containing 404 are not reported"),
            ("code_first_pom_properties", "pomPropertiesFiles[0]", "only the first pom.properties of a JAR is read"),
            ("code_eco_dir_names", "ecoDirNames", "image scanner looks only in fixed ecosystem directory names"),
            ("code_dot_dirs", "dot: includeDot", "file search skips dot-directories unless asked")):
        add(check, f"source lines matching `{pat}`: {desc}", grep_image(OLD_IMAGE, pat), grep_image(NEW_IMAGE, pat))

    pd.DataFrame(rows).to_csv(TABLE, index=False)
    log(f"{TABLE.relative_to(ROOT).as_posix()}: {len(rows)} checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
