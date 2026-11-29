"""Check the paper's numbers two ways before anyone reads them.

  --numbers  Recompute the headline numbers along an INDEPENDENT path and compare them with the generated ledger
             (paper/generated/numbers.csv, written by paper_numbers.py):
               corpus counts       raw targets.yaml (not the catalog loader)
               GT counts           ground_truth/*.json
               recall (strict)     results/misses.csv + GT (not metrics.csv)
               precision (strict)  per-component match records, results/matches/ (not metrics.csv)
               Cochran's Q         re-implemented here from misses + GT;  Friedman from per-image recall
               RQ5 CVE recall      per-target rows re-summed (aborted scans count as zero)
               licenses            per-component comparisons re-counted
               determinism, runs   sbom_inventory.json, tool_runs.json
  --prose    Every number in the text must come from a macro: report digits typed into paper/sections/*.tex,
             except years, versions, identifiers (CVE-..., ECMA-424, ISO/IEC 5962), stage and RQ labels.

Exit 1 on any mismatch or typed number. Usage: python scripts/check_paper.py [--numbers] [--prose]
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict

import pandas as pd
import yaml
from scipy.stats import chi2, friedmanchisquare

from common import RESULTS_DIR, ROOT, log

GEN = ROOT / "paper" / "generated"
TOOLS = ["syft", "trivy", "cdxgen"]
TN = {"syft": "Syft", "trivy": "Trivy", "cdxgen": "Cdxgen"}
IMG = {"S3", "P"}


def ledger() -> dict:
    d = pd.read_csv(GEN / "numbers.csv")
    return {r.macro.lstrip("\\"): r.value for r in d.itertuples()}


def check_numbers() -> list[str]:
    L = ledger()
    bad, n = [], 0

    def same(name, value, tol=1e-9):
        nonlocal n
        n += 1
        got = L.get(name)
        try:
            ok = got is not None and abs(float(got) - float(value)) <= tol
        except (TypeError, ValueError):
            ok = str(got) == str(value)
        if not ok:
            bad.append(f"{name}: generated {got} vs independent {value}")

    # corpus, straight from targets.yaml
    raw = yaml.safe_load((ROOT / "targets.yaml").read_text(encoding="utf-8"))["targets"]
    ts = [t for t in raw if not t.get("cut")]
    stage = {t["id"]: t["stage"] for t in ts}
    same("NTargets", len(ts))
    same("NImages", sum(s in IMG for s in stage.values()))
    same("NSrcArt", sum(s not in IMG for s in stage.values()))
    for s, name in (("S1", "NSourceTrees"), ("S2", "NArtifacts"), ("S3", "NImagesSThree"), ("P", "NPlantedImages")):
        same(name, sum(v == s for v in stage.values()))
    pref = {"Own": lambda t: t.split("-")[0] not in ("O", "G", "X"), "Gradle": lambda t: t.startswith("G-"),
            "OS": lambda t: t.startswith("O-"), "Public": lambda t: t.startswith("X-")}
    for w, f in pref.items():
        same(f"NTargets{w}", sum(f(t) for t in stage))
        same(f"NImages{w}", sum(f(t) and stage[t] in IMG for t in stage))

    # ground truth
    gt = {t: json.loads((ROOT / "ground_truth" / f"{t}.json").read_text(encoding="utf-8"))["components"] for t in stage}
    prim = {t: sum(c["tier"] == "primary" for c in comps) for t, comps in gt.items()}
    same("NGtPrimaryAll", sum(prim.values()))
    same("NGtPrimaryImages", sum(v for t, v in prim.items() if stage[t] in IMG))
    same("NGtSecondaryAll", sum(sum(c["tier"] == "secondary" for c in comps) for comps in gt.values()))

    # recall from the misses list
    ms = pd.read_csv(RESULTS_DIR / "misses.csv")
    ms = ms[(ms.config == "default") & (ms.rep == 1) & (ms.format == "cyclonedx")]
    miss = ms.groupby(["tool", "target"]).size().to_dict()
    scored = {t for t in stage if prim[t] > 0}
    for tool in TOOLS:
        img = [t for t in scored if stage[t] in IMG]
        found = sum(prim[t] - miss.get((tool, t), 0) for t in img)
        same(f"RecImg{TN[tool]}", found / sum(prim[t] for t in img))
        same(f"RecMacroImg{TN[tool]}", sum((prim[t] - miss.get((tool, t), 0)) / prim[t] for t in img) / len(img))
        sa = [t for t in scored if stage[t] not in IMG]
        same(f"RecSrc{TN[tool]}", sum(prim[t] - miss.get((tool, t), 0) for t in sa) / sum(prim[t] for t in sa))
        for w, f in pref.items():
            ci = [t for t in img if f(t)]
            same(f"RecImg{w}{TN[tool]}", sum(prim[t] - miss.get((tool, t), 0) for t in ci) / sum(prim[t] for t in ci))

    # RQ2: per-target recall (overall, and on the application's own ecosystem) from misses + GT
    def word(tid):   # J-S1 -> JSOne (same naming rule as the ledger, re-implemented)
        nums = "Zero One Two Three Four Five Six Seven Eight Nine".split()
        return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z]+", re.sub(r"\d", lambda d: "_" + nums[int(d.group())] + "_", tid)) if w)
    eco_layer = {"maven": "java", "npm": "npm", "pypi": "python"}
    app = {"J": "java", "G": "java", "N": "npm", "P": "python"}
    for t in sorted(scored):
        for tool in TOOLS:
            same(f"RecTgt{word(t)}{TN[tool]}", (prim[t] - miss.get((tool, t), 0)) / prim[t])
        lay = app.get(t.split("-")[0])
        n_app = sum(c["tier"] == "primary" and eco_layer.get(c["eco"]) == lay for c in gt[t]) if lay else 0
        if n_app:
            same(f"NAppGt{word(t)}", n_app)
            for tool in TOOLS:
                missed = ((ms.tool == tool) & (ms.target == t) & (ms.eco.map(eco_layer) == lay)).sum()
                same(f"RecApp{word(t)}{TN[tool]}", (n_app - missed) / n_app)

    # source/artifact recall when only runtime dependencies are required (dev/test/optional scopes not counted)
    run_ids = {(t, c["key"], "" if c["version"] is None else str(c["version"]))
               for t in scored if stage[t] not in IMG for c in gt[t]
               if c["tier"] == "primary" and c.get("scope") not in ("dev", "test", "optional")}
    for tool in TOOLS:
        mt = set(zip(ms[ms.tool == tool].target, ms[ms.tool == tool].key, ms[ms.tool == tool].version.fillna("").astype(str)))
        same(f"SensSrcRuntimeScope{TN[tool]}", 1 - len(run_ids & mt) / len(run_ids))

    # merged SBOMs: recall of tool combinations, from misses + GT
    from itertools import combinations
    missed_by = {tool: set(zip(g.target, g.key, g.version.fillna("").astype(str))) for tool, g in ms.groupby("tool")}
    for grp, in_grp in (("Img", lambda s: s in IMG), ("Src", lambda s: s not in IMG)):
        ids = [(t, c["key"], "" if c["version"] is None else str(c["version"]))
               for t in stage if in_grp(stage[t]) for c in gt[t] if c["tier"] == "primary"]
        for k in (2, 3):
            for combo in combinations(TOOLS, k):
                n_all = sum(all(i in missed_by[tool] for tool in combo) for i in ids)   # not `n`: that is the check counter
                same(f"RecUnion{'All' if k == 3 else ''.join(TN[x] for x in combo)}{grp}", 1 - n_all / len(ids))
                if k == 3:
                    same(f"NMissAll{grp}", n_all)

    # precision from the per-component match records
    for tool in TOOLS:
        strict = total = unmatched = jmiss = jns = 0
        for t in stage:
            f = RESULTS_DIR / "matches" / f"default-{tool}-rep1-cyclonedx-{t}.json"
            if stage[t] in IMG and f.exists():
                d = json.loads(f.read_text(encoding="utf-8"))
                comps = d["tool_components"]
                total += len(comps)
                strict += sum(c["class"] in ("exact", "alias") for c in comps)
                unmatched += sum(c["class"] == "unmatched" for c in comps)
                for g in d["gt"]:     # primary Maven components not strictly found, and how they were found leniently
                    if g["tier"] == "primary" and g["key"].startswith("maven:") and not {"exact", "alias"} & set(g["matched_by"]):
                        jmiss += 1
                        jns += "namespace-diff" in g["matched_by"]
        same(f"PrecImg{TN[tool]}", strict / total)
        same(f"NToolIdsImg{TN[tool]}", total)
        same(f"NFpImg{TN[tool]}", unmatched)
        same(f"NJavaMissImg{TN[tool]}", jmiss)
        same(f"NJavaMissNsImg{TN[tool]}", jns)

    # Cochran's Q and Friedman, re-implemented
    rows = []
    for t in sorted(scored):
        if stage[t] not in IMG:
            continue
        missed = {tool: set(zip(ms[(ms.tool == tool) & (ms.target == t)].key,
                                ms[(ms.tool == tool) & (ms.target == t)].version.fillna("").astype(str))) for tool in TOOLS}
        for c in gt[t]:
            if c["tier"] == "primary":
                k = (c["key"], "" if c["version"] is None else str(c["version"]))
                rows.append([0 if k in missed[tool] else 1 for tool in TOOLS])
    x = pd.DataFrame(rows, columns=TOOLS)
    k, col, rs = 3, x.sum(), x.sum(axis=1)
    q = (k - 1) * (k * (col ** 2).sum() - col.sum() ** 2) / (k * col.sum() - (rs ** 2).sum())
    same("CochranQ", q, tol=1e-6)
    same("NCochranComponents", len(x))
    same("CochranP", chi2.sf(q, 2), tol=1e-100)
    per = {tool: [(prim[t] - miss.get((tool, t), 0)) / prim[t] for t in sorted(scored) if stage[t] in IMG] for tool in TOOLS}
    stat, p = friedmanchisquare(*per.values())
    same("FriedmanChi", stat, tol=1e-9)
    same("FriedmanP", p, tol=1e-9)

    # RQ5: CVE recall re-summed from the per-target rows (aborted scans contribute zero found)
    pt = pd.read_csv(RESULTS_DIR / "tables" / "rq5_per_target.csv")
    for sc, scw in (("grype", "Grype"), ("trivy", "Trivy")):
        for sb in TOOLS:
            g = pt[(pt.scanner == sc) & (pt.sbom == sb)]
            same(f"CveRec{scw}{TN[sb]}", g.cves_found.fillna(0).sum() / g.ref_cves.sum())

    # licenses re-counted from the component comparisons
    lc = pd.read_csv(RESULTS_DIR / "tables" / "rq4_license_comparisons.csv")
    for tool in TOOLS:
        for eco in ("maven", "npm", "pypi"):
            g = lc[(lc.tool == tool) & (lc.eco == eco)]
            if len(g):
                same(f"LicCorrect{TN[tool]}{eco.capitalize() if eco != 'pypi' else 'Pypi'}", (g.license_class == "equal").mean())

    # determinism and runs
    inv = json.loads((RESULTS_DIR / "sbom_inventory.json").read_text(encoding="utf-8"))["determinism"]
    d = [x for x in inv if x["config"] == "default"]
    same("NDeterminismTotal", len(d))
    same("NDeterminismIdentical", sum(x["identical"] for x in d))
    runs = json.loads((RESULTS_DIR / "tool_runs.json").read_text(encoding="utf-8"))["runs"]
    same("NToolRuns", len(runs))
    same("NToolRunsFailed", sum(r["status"] != "ok" for r in runs))
    log(f"numbers: {n - len(bad)}/{n} independent recomputations agree with the generated ledger")
    return bad


ALLOWED = [                                   # order matters: identifiers before bare years
    r"\bCVE-\d{4}-\d+\b", r"\bGHSA(-\w{4}){3}\b",
    r"\b(19|20)\d\d\b",                      # years
    r"\b\d+\.\d+\.\d+(\.\d+)?\b",            # versions with two or more dots (1.57.2, 0.76.2, 3.0.1)
    # one-dot versions only after the name they belong to (a bare 0.882 is a result and must be a macro)
    r"\b(SPDX|CycloneDX|Python|Java|Gradle|Spring Boot|Node\.js|Go|Debian|Ubuntu|Alpine|UBI|Keycloak|PostgreSQL|MySQL|"
    r"Airflow|Jenkins|TeX Live|version|Version|v)\s?\d+(\.\d+)?\b",
    r"\bCVE-\d{4}-\d+\b", r"\bECMA-\d+\b", r"\bISO/IEC \d+(:\d{4})?\b", r"\b\d{4}/\d{4}\b",
    r"\bRQ\d\b", r"\bS[123]\b", r"\bv\d+\b", r"\bLog4Shell\b", r"\bSHA-\d+\b", r"\bPEP[ ~]\d+\b", r"\bJava \d+\b",
    r"\bPython 3(\.\d+)?\b", r"\b(log4j|slf4j)(-[a-z]+)?\b", r"\^\{?2\}?", r"\blibc6\b", r"\bx86-64\b", r"\bEO \d+\b", r"\b14028\b", r"\bpg?\d+\b",
]


def check_prose() -> list[str]:
    bad = []
    files = sorted((ROOT / "paper" / "sections").glob("*.tex")) + [ROOT / "paper" / "main.tex"]
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = re.sub(r"(?<!\\)%.*$", "", line)                                    # comments
            s = re.sub(r"\\(cite[tp]?|ref|label|url|input|includegraphics|eqref|autoref|href|documentclass|graphicspath)"
                       r"\*?(\[[^\]]*\])?\{[^}]*\}", " ", s)
            s = re.sub(r"\\(author|affil)\*?\[[^\]]*\]", " ", s)                      # affiliation markers [1,2]
            s = re.sub(r"\\prior\{[^}]*\}", " ", s)          # numbers reported by cited works (checked against them)
            s = re.sub(r"\bMT\d{7}\b", " ", s)               # student roll numbers in the author note
            s = re.sub(r"\\(re)?newcommand\{[^}]*\}\[\d\]", " ", s)       # macro argument counts
            s = re.sub(r"#\d", " ", s)                                     # macro parameters
            s = re.sub(r"\\(begin|end)\{[^}]*\}(\{[^}]*\})?", " ", s)     # environments (tabular column specs etc.)
            s = re.sub(r"\[(t|b|h|p|tb|htbp|!t|!htbp)\]", " ", s)          # float placement
            s = re.sub(r"\d*\.?\d+\s*(pt|em|ex|mm|cm|\\linewidth|\\columnwidth|\\textwidth)\b", " ", s)  # layout lengths
            s = re.sub(r"\\[A-Za-z]+", " ", s)                                       # macros (incl. number macros)
            for rx in ALLOWED:
                s = re.sub(rx, " ", s)
            for m in re.finditer(r"\d+", s):
                bad.append(f"{f.relative_to(ROOT).as_posix()}:{i}: typed number '{m.group()}' in: {line.strip()[:90]}")
    log(f"prose: {len(bad)} typed numbers in {len(files)} files")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--numbers", action="store_true")
    ap.add_argument("--prose", action="store_true")
    a = ap.parse_args()
    if not (a.numbers or a.prose):
        a.numbers = a.prose = True
    bad = (check_numbers() if a.numbers else []) + (check_prose() if a.prose else [])
    for b in bad:
        log(f"  {b}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
