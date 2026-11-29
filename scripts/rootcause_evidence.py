"""Recompute, from the study's data, every number the paper quotes as evidence for a root cause or a corpus fact
that is not already a column of another results table.

Two outputs (both long tables: id, value, description, source):
  results/tables/rootcause_evidence.csv          from GT, SBOMs, misses, logs and S2 artifacts (data archive):
                                                 regenerated at the analysis level of run_all
  results/tables/rootcause_evidence_images.csv   (--images) needs the image tars and Docker: pnpm hard links in the
                                                 Ghost layers and the controlled hard-link probe (full level only)

Usage: python scripts/rootcause_evidence.py [--images]
"""
from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import tarfile
import zipfile
from collections import Counter

import pandas as pd

from common import ARTIFACTS_DIR, IMAGES_DIR, LOGS_DIR, RESULTS_DIR, ROOT, load_catalog, log, plain, rel
from normalize import load_sbom
from snapshot_netblocked import hash_lookups

T = RESULTS_DIR / "tables"
TOOLS = ["syft", "trivy", "cdxgen"]


def main_runs() -> dict:
    runs = json.loads((RESULTS_DIR / "tool_runs.json").read_text(encoding="utf-8"))["runs"]
    return {(r["tool"], r["target"]): r for r in runs if r["config"] == "default" and r["rep"] == 1
            and r["status"] == "ok" and (r.get("outputs") or {}).get("cyclonedx")}


def sbom_ids(run: dict) -> set:
    return {(c["key"], c["version"]) for c in load_sbom(ROOT / run["outputs"]["cyclonedx"]["path"])["components"]}


def gt(tid: str) -> list:
    return json.loads((ROOT / "ground_truth" / f"{tid}.json").read_text(encoding="utf-8"))["components"]


class Rows:
    def __init__(self):
        self.rows = []

    def add(self, rid: str, value, desc: str, source: str):
        self.rows.append({"id": rid, "value": value, "description": desc, "source": source})


def ghost_pnpm(r: Rows, runs: dict, misses: pd.DataFrame):
    """Ghost: npm recall per install location (pnpm stores vs global node_modules)."""
    def where(p: str) -> str:
        if p.startswith("var/lib/ghost/") and "/.pnpm/" in p:
            return "ghost_app"
        if p.startswith("usr/local/lib/ghost-cli/") and "/.pnpm/" in p:
            return "ghost_cli"
        if p.startswith("usr/local/lib/node_modules/"):
            return "global"
        return "other"
    npm = [c for c in gt("X-ghost") if c["eco"] == "npm" and c["tier"] == "primary"]
    total = Counter(where(c["paths"][0]) for c in npm)
    for loc in ("ghost_app", "ghost_cli", "global"):
        r.add(f"ghost_npm_{loc}_gt", total[loc], f"X-ghost primary npm components installed in {loc}", "ground_truth/X-ghost.json")
    for tool in TOOLS:
        m = misses[(misses.tool == tool) & (misses.target == "X-ghost")]
        missed = set(zip(m.key, m.version.astype(str)))
        found = Counter(where(c["paths"][0]) for c in npm if (c["key"], str(c["version"])) not in missed)
        for loc in ("ghost_app", "ghost_cli", "global"):
            r.add(f"ghost_npm_{loc}_found_{tool}", found[loc], f"{tool}: strictly found in {loc}",
                  "results/misses.csv + ground_truth/X-ghost.json")
    # cdxgen: identities that exist ONLY inside a pnpm store
    def nm(c):
        return f"{c['namespace']}/{c['name']}" if c["namespace"] else c["name"]
    only_pnpm = {(nm(c), c["version"]) for c in gt("X-ghost") if c["eco"] == "npm" and all("/.pnpm/" in p for p in c["paths"])}
    raw = json.loads((ROOT / runs[("cdxgen", "X-ghost")]["outputs"]["cyclonedx"]["path"]).read_text(encoding="utf-8"))
    cdx = {((c.get("group") + "/" if c.get("group") else "") + c["name"], c.get("version"))
           for c in raw.get("components", []) if (c.get("purl") or "").startswith("pkg:npm")}
    r.add("ghost_cdxgen_npm_ids", len(cdx), "cdxgen: npm identities in its X-ghost SBOM", "cdxgen SBOM")
    r.add("ghost_cdxgen_pnpm_only_found", len(cdx & only_pnpm), "cdxgen: identities found that exist only in a pnpm store",
          "cdxgen SBOM + GT")


def gradle(r: Rows, runs: dict, misses: pd.DataFrame):
    """PetClinic boot JAR: pom-less nested JARs, Syft namespace guesses, embedded SBOM."""
    jar = ARTIFACTS_DIR / "G-S2" / "app.jar"
    z = zipfile.ZipFile(jar)
    nested = [n for n in z.namelist() if n.startswith("BOOT-INF/lib/") and n.endswith(".jar")]
    nopom = 0
    for n in nested:
        inner = zipfile.ZipFile(io.BytesIO(z.read(n)))
        if not any(re.match(r"META-INF/maven/.+/pom\.properties$", x) for x in inner.namelist()):
            nopom += 1
    r.add("g_s2_nested_jars", len(nested), "PetClinic boot JAR: nested JARs", "work/artifacts/G-S2/app.jar")
    r.add("g_s2_nested_no_pom", nopom, "nested JARs without pom.properties", "work/artifacts/G-S2/app.jar")
    m = misses[(misses.tool == "syft") & (misses.target == "G-S2")]
    r.add("g_s2_syft_namespace_diff", int((m.lenient_match == "namespace-diff").sum()),
          "Syft strict misses on G-S2 that match only with a different groupId", "results/misses.csv")
    emb = json.loads(z.read("META-INF/sbom/application.cdx.json"))

    def walk(cs):
        for c in cs or []:
            yield c
            yield from walk(c.get("components"))
    e_ids = {(c.get("group"), c.get("name"), c.get("version")) for c in walk(emb.get("components"))}
    g_ids = {(c["namespace"], c["name"], c["version"]) for c in gt("G-S2") if c["eco"] == "maven"}
    emb_only = e_ids - g_ids
    r.add("g_s2_embedded_sbom_components", len(e_ids), "components in the JAR's embedded CycloneDX SBOM", "app.jar")
    r.add("g_s2_embedded_in_gt", len(e_ids & g_ids), "embedded-SBOM components that are bundled (in GT)", "app.jar + GT")
    r.add("g_s2_embedded_only", len(emb_only), "embedded-SBOM components not bundled in the JAR", "app.jar + GT")
    for tool in TOOLS:
        ids = {(c["namespace"], c["name"], c["version"]) for c in load_sbom(ROOT / runs[(tool, "G-S2")]["outputs"]["cyclonedx"]["path"])["components"]
               if c["eco"] == "maven"}
        r.add(f"g_s2_embedded_only_reported_{tool}", len(ids & emb_only), f"{tool}: embedded-only components it reports",
              f"{tool} SBOM of G-S2")
    # G-S1: cdxgen's silent empty SBOM
    logf = LOGS_DIR / "tools" / "default-cdxgen-rep1-G-S1-cyclonedx+spdx.log"
    text = logf.read_text(encoding="utf-8", errors="replace")
    run = runs[("cdxgen", "G-S1")]
    r.add("g_s1_cdxgen_exit", run["exit_code"], "cdxgen exit code on G-S1", rel(logf))
    r.add("g_s1_cdxgen_build_failed", int("Build failed" in text or "BUILD FAILED" in text),
          "Gradle build failure reported in the cdxgen log (1 = yes)", rel(logf))
    r.add("g_s1_cdxgen_maven_ids", sum(1 for k, _ in sbom_ids(run) if k.startswith("maven:")),
          "Maven components in cdxgen's G-S1 SBOM", "cdxgen SBOM of G-S1")


def network(r: Rows, runs_all: list):
    """Full number of Maven Central hash lookups per target (cdxgen), from the SBOMs themselves."""
    counts = {}
    for x in runs_all:
        if x["tool"] == "cdxgen" and x["config"] in ("default", "best") and x["status"] == "ok" \
                and x["target"] in ("J-S2", "G-S2", "X-jenkins", "X-keycloak"):
            counts.setdefault(x["target"], set()).add(hash_lookups(ROOT / x["outputs"]["cyclonedx"]["path"]))
    for t, s in sorted(counts.items()):
        r.add(f"cdxgen_hash_lookups_{t.replace('-', '_')}", max(s), f"cdxgen Maven Central SHA-1 lookups on {t} (every verified run)",
              "cdxgen SBOMs (evidence.identity hash-comparison)")


def public_java(r: Rows):
    d = json.loads((RESULTS_DIR / "public_java_ids.json").read_text(encoding="utf-8"))
    by = Counter(v["seen_in"] for v in d["by_sha1"].values())
    r.add("pomless_resolved_total", len(d["by_sha1"]), "pom-less JARs resolved and repository-confirmed", "results/public_java_ids.json")
    r.add("pomless_resolved_jenkins", by["X-jenkins"], "... in Jenkins", "results/public_java_ids.json")
    r.add("pomless_resolved_keycloak", by["X-keycloak"], "... in Keycloak", "results/public_java_ids.json")
    r.add("pomless_modified_copy", sum(1 for v in d["by_sha1"].values() if v.get("modified_copy")),
          "accepted as a modified copy (SHA-1 differs; MANIFEST version agrees)", "results/public_java_ids.json")
    r.add("pomless_unresolved", sum(len(v) for v in d["unresolved"].values()), "pom-less JARs left unresolved (secondary)",
          "results/public_java_ids.json")


def screening(r: Rows):
    d = json.loads((RESULTS_DIR / "screening.json").read_text(encoding="utf-8"))["candidates"]
    chosen = [t["id"] for t in load_catalog()["targets"] if t["id"].startswith("X-")]
    r.add("screen_candidates", len(d), "public images screened", "results/screening.json")
    r.add("screen_selected", len(chosen), "public images selected", "targets.yaml")
    r.add("screen_tool_runs", sum(len(v.get("tools", {})) for v in d.values()), "screening tool runs", "results/screening.json")


def images_part(r: Rows):
    """Needs work/images (full level): pnpm hard links in the Ghost layers, and the controlled probe."""
    img = tarfile.open(IMAGES_DIR / "X-ghost.tar")
    layers = json.loads(img.extractfile("manifest.json").read())[0]["Layers"]
    c = Counter()
    for L in layers:
        lt = tarfile.open(fileobj=io.BytesIO(img.extractfile(L).read()))
        for m in lt:
            if m.name.endswith("/package.json") and "/node_modules/.pnpm/" in m.name:
                tree = "ghost_app" if m.name.startswith("var/lib/ghost/versions") else "ghost_cli" if "ghost-cli" in m.name else "other"
                c[(tree, "hardlink" if m.islnk() else "regular")] += 1
    for (tree, kind), n in sorted(c.items()):
        r.add(f"pnpm_pkgjson_{tree}_{kind}", n, f"package.json files under .pnpm stored as {kind} entries ({tree})",
              "work/images/X-ghost.tar (layer tars)")
    # controlled probe: regular vs hard-linked package.json (variants/probes/npm-hardlink)
    tag = "p16/npm-hardlink-probe"
    subprocess.run(["docker", "build", "-q", "-t", tag, plain(ROOT / "variants" / "probes" / "npm-hardlink")],
                   check=True, capture_output=True)
    tmp = ROOT / "work" / "tmp" / "probe"
    tmp.mkdir(parents=True, exist_ok=True)
    subprocess.run(["docker", "save", "-o", plain(tmp / "probe.tar"), tag], check=True, capture_output=True)
    images = {k.removesuffix("_IMAGE").lower(): v.split()[0] for k, v in
              (l.split("=", 1) for l in (ROOT / "tools" / "versions.lock").read_text(encoding="utf-8").splitlines()
               if "=" in l and not l.startswith("#") and l.split("=", 1)[0].endswith("_IMAGE"))}
    cmds = {"syft": [images["syft"], "docker-archive:/i/probe.tar", "-o", "cyclonedx-json"],
            "trivy": [images["trivy"], "image", "--input", "/i/probe.tar", "--cache-dir", "/tmp/c", "--skip-db-update",
                      "--skip-java-db-update", "--offline-scan", "--format", "cyclonedx"]}
    for tool, args in cmds.items():
        out = subprocess.run(["docker", "run", "--rm", "-v", f"{plain(tmp)}:/i:ro", *args], capture_output=True, text=True).stdout
        for pkg in ("regular-pkg", "linked-pkg"):
            r.add(f"probe_{tool}_{pkg.replace('-', '_')}", int(f"pkg:npm/{pkg}@" in out), f"{tool} reports {pkg} (1 = yes)",
                  "variants/probes/npm-hardlink")
    out = subprocess.run(["docker", "run", "--rm", "-v", f"{plain(tmp)}:/i:ro", "--entrypoint", "sh", images["cdxgen"], "-c",
                          "cdxgen -t docker /i/probe.tar -o /tmp/o.json --no-progress >/dev/null 2>&1; cat /tmp/o.json"],
                         capture_output=True, text=True).stdout
    for pkg in ("regular-pkg", "linked-pkg"):
        r.add(f"probe_cdxgen_{pkg.replace('-', '_')}", int(f"pkg:npm/{pkg}@" in out), f"cdxgen reports {pkg} (1 = yes)",
              "variants/probes/npm-hardlink")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", action="store_true", help="also the image-layer evidence (needs work/images + Docker)")
    a = ap.parse_args()
    runs_all = json.loads((RESULTS_DIR / "tool_runs.json").read_text(encoding="utf-8"))["runs"]
    runs = main_runs()
    misses = pd.read_csv(RESULTS_DIR / "misses.csv")
    misses = misses[(misses.config == "default") & (misses.rep == 1) & (misses.format == "cyclonedx")]
    r = Rows()
    ghost_pnpm(r, runs, misses)
    gradle(r, runs, misses)
    network(r, runs_all)
    public_java(r)
    screening(r)
    pd.DataFrame(r.rows).to_csv(T / "rootcause_evidence.csv", index=False)
    log(f"rootcause_evidence.csv: {len(r.rows)} values")
    if a.images:
        ri = Rows()
        images_part(ri)
        pd.DataFrame(ri.rows).to_csv(T / "rootcause_evidence_images.csv", index=False)
        log(f"rootcause_evidence_images.csv: {len(ri.rows)} values")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
