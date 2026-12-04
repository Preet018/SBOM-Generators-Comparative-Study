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
from collections import Counter, defaultdict

import pandas as pd
import yaml
from scipy.stats import chi2, friedmanchisquare

from common import PAPER_DIR, PAPER_NAME, RESULTS_DIR, ROOT, WORK, log

GEN = PAPER_DIR / "generated"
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
    if PAPER_NAME == "jss":
        check_jss(L, same)
    log(f"numbers: {n - len(bad)}/{n} independent recomputations agree with the generated ledger")
    return bad


def check_jss(L: dict, same) -> None:
    """Independent recomputation of the numbers only the JSS version uses (P16_PAPER=jss)."""
    import numpy as np
    from scipy.stats import rankdata

    S = ROOT / "results" / "sample"

    def gt_of(tids):
        return {t: json.loads((ROOT / "ground_truth" / f"{t}.json").read_text(encoding="utf-8"))["components"] for t in tids}

    # --- Rust crates in images: what remains of the 'all' row once the six named layers are taken out (metrics.csv)
    m = pd.read_csv(RESULTS_DIR / "metrics.csv")
    m = m[(m.config == "default") & (m.rep == 1) & (m.format == "cyclonedx") & m.stage.isin(IMG)]
    named = ["os", "java", "npm", "python", "go", "native"]
    for tool in TOOLS:
        g = m[m.tool == tool]
        a, part = g[g.layer == "all"], g[g.layer.isin(named)]
        gt_rest = a.gt_primary.sum() - part.gt_primary.sum()
        same("NGtLayerCargo", gt_rest)
        same(f"RecLayerCargo{TN[tool]}", (a.tp_gt_strict.sum() - part.tp_gt_strict.sum()) / gt_rest)

    # --- effect sizes: per-image counts from misses + GT (+ match records for precision), bootstrap re-implemented
    raw_main = yaml.safe_load((ROOT / "targets.yaml").read_text(encoding="utf-8"))["targets"]
    raw_smp = yaml.safe_load((ROOT / "targets_sample.yaml").read_text(encoding="utf-8"))["targets"]
    B, SEED = 10_000, 16                                     # as stated in the paper
    same("NBootstrap", B)
    same("BootstrapSeed", SEED)
    for S_, rdir, raw in (("Main", RESULTS_DIR, raw_main), ("Sample", S, raw_smp)):
        tids = [t["id"] for t in raw if not t.get("cut") and t["stage"] in IMG]
        gt = gt_of(tids)
        prim = {t: [(c["key"], "" if c["version"] is None else str(c["version"])) for c in gt[t] if c["tier"] == "primary"] for t in tids}
        imgs = sorted(t for t in tids if prim[t])
        ms = pd.read_csv(rdir / "misses.csv")
        ms = ms[(ms.config == "default") & (ms.rep == 1) & (ms.format == "cyclonedx")]
        n = len(imgs)
        same(f"Eff{S_}Images", n)
        gtn = np.array([len(prim[t]) for t in imgs], float)
        hit, ids, ok = {}, {}, {}
        for tool in TOOLS:
            h, i_, o = [], [], []
            for t in imgs:
                f = rdir / "matches" / f"default-{tool}-rep1-cyclonedx-{t}.json"
                if not f.exists():                           # no SBOM (failed run): nothing found, nothing reported
                    h.append(0); i_.append(0); o.append(0)
                    continue
                missed = set(zip(ms[(ms.tool == tool) & (ms.target == t)].key, ms[(ms.tool == tool) & (ms.target == t)].version.fillna("").astype(str)))
                h.append(sum(k not in missed for k in prim[t]))
                comps = [c for c in json.loads(f.read_text(encoding="utf-8"))["tool_components"] if c["class"] != "not-evaluated"]
                i_.append(len(comps)); o.append(sum(c["class"] in ("exact", "alias") for c in comps))
            hit[tool], ids[tool], ok[tool] = np.array(h, float), np.array(i_, float), np.array(o, float)
        rec = {t: hit[t] / gtn for t in TOOLS}
        draws = np.random.default_rng(SEED).integers(0, n, size=(B, n))

        def pct(x):
            return np.percentile(x, 2.5), np.percentile(x, 97.5)

        def rb(d):
            d = d[d != 0]
            if not d.size:
                return 0.0
            r = rankdata(np.abs(d))
            return (r[d > 0].sum() - r[d < 0].sum()) / r.sum()

        for t in TOOLS:
            w = TN[t]
            for k, est, bs in (("Rec", hit[t].sum() / gtn.sum(), np.array([hit[t][ix].sum() / gtn[ix].sum() for ix in draws])),
                               ("RecMean", rec[t].mean(), np.array([rec[t][ix].mean() for ix in draws])),
                               ("Prec", ok[t].sum() / ids[t].sum(), np.array([ok[t][ix].sum() / max(ids[t][ix].sum(), 1) for ix in draws]))):
                lo, hi = pct(bs)
                same(f"Eff{S_}{k}{w}", est)
                same(f"Eff{S_}{k}{w}Lo", lo, tol=1e-9)
                same(f"Eff{S_}{k}{w}Hi", hi, tol=1e-9)
        for a, b in (("syft", "trivy"), ("syft", "cdxgen"), ("trivy", "cdxgen")):
            p = TN[a] + TN[b]
            d = rec[a] - rec[b]
            for k, est, bs in (("RecDiff", (hit[a].sum() - hit[b].sum()) / gtn.sum(),
                                np.array([(hit[a][ix].sum() - hit[b][ix].sum()) / gtn[ix].sum() for ix in draws])),
                               ("RecMeanDiff", d.mean(), np.array([d[ix].mean() for ix in draws])),
                               ("Rb", rb(d), np.array([rb(d[ix]) for ix in draws]))):
                lo, hi = pct(bs)
                same(f"Eff{S_}{k}{p}", est)
                same(f"Eff{S_}{k}{p}Lo", lo, tol=1e-9)
                same(f"Eff{S_}{k}{p}Hi", hi, tol=1e-9)
            same(f"Eff{S_}Better{p}A", int((d > 0).sum()))
            same(f"Eff{S_}Better{p}B", int((d < 0).sum()))
            same(f"Eff{S_}Equal{p}", int((d == 0).sum()))
        if S_ == "Sample":
            sgt = gt_of([t["id"] for t in raw_smp if not t.get("cut")])
            same("NSampleGt", sum(c["tier"] == "primary" for comps in sgt.values() for c in comps))
            same("NSampleScoreable", n)
            same("NSampleEmpty", sum(1 for comps in sgt.values() if not any(c["tier"] == "primary" for c in comps)))
            for t in TOOLS:
                same(f"NSampleToolIds{TN[t]}", ids[t].sum())
                ne = sum(sum(c["class"] == "not-evaluated" for c in json.loads(f.read_text(encoding="utf-8"))["tool_components"])
                         for f in (S / "matches").glob(f"default-{t}-rep1-cyclonedx-*.json"))
                same(f"NSampleNotEval{TN[t]}", ne)
            done = [i for i, tg in enumerate(imgs) if (S / "matches" / f"default-trivy-rep1-cyclonedx-{tg}.json").exists()]
            same("SampleRecTrivyCompleted", hit["trivy"][done].sum() / gtn[done].sum())
            for L_, eco in (("Os", ("deb", "apk", "rpm")), ("Go", ("golang",)), ("Java", ("maven",))):
                same(f"NSampleGtLayer{L_}", sum(c["tier"] == "primary" and c["eco"] in eco for comps in sgt.values() for c in comps))

    # --- the sampling frame, re-counted from the per-image table of the frame (not the summary fields)
    smp = json.loads((ROOT / "results" / "sampling" / "sample_20261201.json").read_text(encoding="utf-8"))
    frame = smp["table"]
    same("NSampleFrame", len(frame))
    same("NSampleEligible", sum(bool(x["eligible"]) for x in frame))
    reasons = Counter(x["reason"] for x in frame if not x["eligible"])
    for reason, w in (("already in corpus", "Corpus"), ("no linux/amd64 latest", "Platform"),
                      ("not updated in the last 12 months", "Stale"), ("empty base image", "Empty")):
        same(f"NSampleExcl{w}", sum(v for k, v in reasons.items() if k.split(" (")[0] == reason))   # rows may add a detail in brackets
    same("NSampleStrata", len({x["stratum"] for x in frame if x["eligible"]}))
    sampled = {x["name"] for x in smp["sample"]}
    same("NSampleImages", len(sampled))
    cat = {t["image"].split(":")[0] for t in raw_smp if not t.get("cut")}
    same("NSampleImages", len(cat & sampled))              # the catalog holds exactly the sampled images
    same("NSampleImages", len(cat | sampled))
    vg = json.loads((S / "verify_gt.json").read_text(encoding="utf-8"))
    same("NSampleGtChecks", vg["total"])
    same("NSampleGtChecksFailed", vg["failed"])
    runs = json.loads((S / "tool_runs.json").read_text(encoding="utf-8"))["runs"]
    same("NSampleToolRuns", len(runs))
    same("NSampleToolRunsFailed", sum(r["exit_code"] != 0 for r in runs))

    # --- ground-truth audit: final verdicts re-derived from the per-row files and the hand-review file
    rv = pd.read_csv(RESULTS_DIR / "tables" / "gt_audit_review.csv").set_index("id").verdict.to_dict()
    for part, w in (("components", "Records"), ("matches", "Matches")):
        a = pd.read_csv(RESULTS_DIR / "tables" / f"gt_audit_{part}.csv")
        final = [rv.get(i, v) if v == "review" else v for i, v in zip(a.id, a.auto_verdict)]
        same(f"NAudit{w}", len(a))
        same(f"NAudit{w}Correct", sum(v == "correct" for v in final))
        same(f"NAudit{w}Auto", int((a.auto_verdict == "correct").sum()))
        same(f"NAudit{w}Review", int((a.auto_verdict == "review").sum()))

    # --- second rater: agreement and Cohen's kappa, re-derived from the two raters' files
    sec = pd.read_csv(RESULTS_DIR / "tables" / "gt_audit_second_rater.csv", dtype=str).set_index("id").label.to_dict()
    recs = set(pd.read_csv(RESULTS_DIR / "tables" / "gt_audit_components.csv").id)
    mcls = pd.read_csv(RESULTS_DIR / "tables" / "gt_audit_matches.csv").set_index("id")["class"].to_dict()
    as_label = {"exact": "E", "alias": "N", "alias-noversion": "N", "namespace-diff": "N", "eco-diff": "N",
                "version-mismatch": "V", "unmatched": "F"}
    pairs = [("C" if i in recs else as_label[mcls[i]], sec[i]) for i in sorted(rv)]
    agree = sum(x == y for x, y in pairs)
    po = agree / len(pairs)
    pe = sum(sum(x == k for x, _ in pairs) * sum(y == k for _, y in pairs) for k in {p for q in pairs for p in q}) / len(pairs) ** 2
    same("NAuditRated", len(pairs))
    same("NAuditRatersAgree", agree)
    same("NAuditRatersDisagree", len(pairs) - agree)
    same("AuditKappa", (po - pe) / (1 - pe), tol=1e-12)

    # --- re-check on the newer cdxgen: every behaviour row gives the same outcome
    rc = pd.read_csv(RESULTS_DIR / "tables" / "rootcause_recheck.csv")
    beh = rc[~rc.check.str.startswith("code_")]
    same("NRecheckBehaviours", len(beh))
    same("NRecheckUnchanged", sum(str(x).split("/")[0] == str(y).split("/")[0] for x, y in zip(beh.iloc[:, 2], beh.iloc[:, 3])))
    rt = pd.read_csv(RESULTS_DIR / "tables" / "rootcause_recheck_trivy.csv")
    same("NRecheckTrivyChecks", len(rt))
    same("NRecheckTrivyUnchanged", int((rt.iloc[:, 2] == rt.iloc[:, 3]).sum()))
    trivy_new = dict(zip(rt.check, rt.iloc[:, 3]))
    same("RecheckTrivyDebianSyft", trivy_new["debian_cves_from_syft_sbom"])
    same("RecheckTrivyDebianOwn", trivy_new["debian_cves_from_own_sbom"])
    same("EvGhostNpmGhostAppFoundTrivy", trivy_new["ghost_app_npm_found"])   # the newest Trivy finds as many as the study's

    # --- direct image scans: CVE sets read from the raw scanner outputs (work/rq5/validate/), failed scan = 0
    def cves(scanner, path):
        d = json.loads(path.read_text(encoding="utf-8"))
        out = set()
        if scanner == "grype":
            for x in d.get("matches", []):
                ids_ = [x["vulnerability"]["id"]] + [r.get("id", "") for r in x.get("relatedVulnerabilities", [])]
                out.add(next((i for i in ids_ if i.startswith("CVE-")), ids_[0]))
        else:
            for res in d.get("Results", []) or []:
                for v in res.get("Vulnerabilities", []) or []:
                    ids_ = [v["VulnerabilityID"]] + list(v.get("VendorIDs") or [])
                    out.add(next((i for i in ids_ if i.startswith("CVE-")), ids_[0]))
        return out
    vdir = WORK / "rq5" / "validate"
    if vdir.exists():
        for S_, raw in (("", raw_main), ("Sample", raw_smp)):
            tids = [t["id"] for t in raw if not t.get("cut") and t["stage"] in IMG]
            for sc in ("grype", "trivy"):
                common = ref_n = failed = 0
                for t in tids:
                    r = cves(sc, vdir / sc / f"{t}.ref.json")
                    dpath = vdir / sc / f"{t}.direct.json"
                    ref_n += len(r)
                    try:
                        common += len(r & cves(sc, dpath))
                    except (FileNotFoundError, json.JSONDecodeError):
                        failed += 1
                same(f"{S_}DirectCveRec{sc.capitalize()}", common / ref_n)
                same(f"{S_}NDirectFailed{sc.capitalize()}", failed)
    else:
        log("  (work/rq5/validate/ not present: direct-scan values not re-derived from raw scanner output)")

    # --- RQ5 on the sample: per-image rows re-summed; an image without an SBOM finds nothing
    pt = pd.read_csv(S / "tables" / "rq5_per_target.csv")
    smp_ids = [t["id"] for t in raw_smp if not t.get("cut")]
    for sc, scw in (("grype", "Grype"), ("trivy", "Trivy")):
        g = pt[pt.scanner == sc]
        ref_c = g.drop_duplicates("target").set_index("target").ref_cves
        ref_f = g.drop_duplicates("target").set_index("target").ref_findings
        assert set(ref_c.index) == set(smp_ids)
        same(f"NSampleRefCves{scw}", ref_c.sum())
        for sb in TOOLS:
            x = g[g.sbom == sb]
            same(f"SampleCveRec{scw}{TN[sb]}", x.cves_found.fillna(0).sum() / ref_c.sum())
            same(f"SampleFindRec{scw}{TN[sb]}", x.found.fillna(0).sum() / ref_f.sum())
            same(f"SampleNoSbom{scw}{TN[sb]}", len(smp_ids) - x.target.nunique())


ALLOWED = [                                   # order matters: identifiers before bare years
    r"\b\d{1,2} (January|February|March|April|May|June|July|August|September|October|November|December) (19|20)\d\d\b",  # dates
    r"\bCVE-\d{4}-\d+\b", r"\bGHSA(-\w{4}){3}\b",
    r"\b(19|20)\d\d\b",                      # years
    r"\b\d+\.\d+\.\d+(\.\d+)?\b",            # versions with two or more dots (1.57.2, 0.76.2, 3.0.1)
    # one-dot versions only after the name they belong to (a bare 0.882 is a result and must be a macro)
    r"\b(SPDX|CycloneDX|Python|Java|Gradle|Spring Boot|Node\.js|Go|Debian|Ubuntu|Alpine|UBI|Keycloak|PostgreSQL|MySQL|"
    r"Airflow|Jenkins|TeX Live|version|Version|v)\s?\d+(\.\d+)?\b",
    r"\bCVE-\d{4}-\d+\b", r"\bECMA-\d+\b", r"\bISO/IEC \d+(:\d{4})?\b", r"\b\d{4}/\d{4}\b",
    r"\bRQ\d\b", r"\bS[123]\b", r"\bv\d+\b", r"\bLog4Shell\b", r"\bSHA-\d+\b", r"\bPEP[ ~]\d+\b", r"\bJava \d+\b",
    r"\bPython 3(\.\d+)?\b", r"\b(log4j|slf4j)(-[a-z]+)?\b", r"\^\{?2\}?", r"\blibc6\b", r"\bx86-64\b", r"\bEO \d+\b", r"\b14028\b", r"\bpg?\d+\b",
    r"\bHTTP[ ~]\d{3}\b",                               # HTTP status codes
    r"\\#\d+\b",                                        # issue and discussion numbers, e.g. cdxgen\#4934
    r"\b26/C\b", r"\bPhase 1\b", r"\b560100\b",          # the postal address on the JSS title page
    r"\bcor\d\b", r"\bamd64\b",                         # elsarticle footnote label; platform name linux/amd64
    r"\bCC BY \d\.\d\b",                                # the data licence
    r"\b95\\%",                                         # the chosen confidence level of all intervals
    r"\$-?1\$",                                         # the bounds of the rank-biserial correlation
]


def check_prose() -> list[str]:
    bad = []
    files = sorted((PAPER_DIR / "sections").glob("*.tex")) + [PAPER_DIR / "main.tex"]
    files += [f for f in (PAPER_DIR / "highlights.tex", PAPER_DIR / "cover_letter.tex") if f.exists()]   # JSS extras
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            s = re.sub(r"(?<!\\)%.*$", "", line)                                    # comments
            s = re.sub(r"\\(cite[tp]?|ref|label|url|input|includegraphics|eqref|autoref|href|documentclass|graphicspath|usepackage)"
                       r"\*?(\[[^\]]*\])?\{[^}]*\}", " ", s)
            s = re.sub(r"\\(author|affil)\*?\[[^\]]*\]", " ", s)                      # affiliation markers [1,2]
            s = re.sub(r"\\prior\{[^}]*\}", " ", s)          # numbers reported by cited works (checked against them)
            s = re.sub(r"\bMT\d{7}\b", " ", s)               # student roll numbers in the author note
            s = re.sub(r"\\(re)?newcommand\{[^}]*\}\[\d\]", " ", s)       # macro argument counts
            s = re.sub(r"(?<!\\)#\d", " ", s)                              # macro parameters (not \#4940)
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
