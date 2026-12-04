"""Generate every number and table the paper uses, from the study's result files. Nothing in the paper is typed by hand.

Outputs (paper/generated/):
  numbers.tex     one LaTeX macro per number, e.g. \\RecImgSyft -> 0.882 (with its source as a comment)
  numbers.csv     the ledger: macro, raw value, printed form, source file, what it is
  tab_*.tex       booktabs tables, built from the same registry values

Conventions: rates are printed with 3 decimals (0.882); counts with thousands separators (8{,}029);
p-values in scientific notation. Macro names use letters only (LaTeX); tools are Syft, Trivy, Cdxgen.
"Images" = stages S3 and P; "source/artifact" = S1 and S2. Main condition: default config, repetition 1, CycloneDX.

Usage: python scripts/paper_numbers.py        (P16_PAPER=jss: paper-jss/generated/, with the JSS additions of build_jss)
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

import pandas as pd

from common import PAPER_DIR, PAPER_NAME, RESULTS_DIR, ROOT, load_catalog, log

OUT = PAPER_DIR / "generated"
T = RESULTS_DIR / "tables"
TOOLS = ["syft", "trivy", "cdxgen"]
TOOLNAME = {"syft": "Syft", "trivy": "Trivy", "cdxgen": "Cdxgen"}
TOOLTEX = {"syft": "Syft", "trivy": "Trivy", "cdxgen": "cdxgen"}
IMAGE_STAGES = {"S3", "P"}
DIGITS = "Zero One Two Three Four Five Six Seven Eight Nine".split()


# ----------------------------------------------------------------------------- formatting
def f3(x) -> str:
    return "--" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.3f}"


def fint(x) -> str:
    return f"{int(x):,}".replace(",", "{,}")


def fpct(x, nd=1) -> str:
    return f"{100 * x:.{nd}f}\\,\\%"


def fp(p: float) -> str:
    if p == 0:
        return "$p < 10^{-300}$"
    e = math.floor(math.log10(p))
    m = p / 10 ** e
    return f"$p = {m:.1f} \\times 10^{{{e}}}$" if e < -3 else f"$p = {p:.3f}$"


class Registry:
    def __init__(self):
        self.items: dict[str, dict] = {}

    def add(self, name: str, value, fmt, source: str, what: str):
        if not re.fullmatch(r"[A-Za-z]+", name):
            raise ValueError(f"bad macro name {name!r}")
        if name in self.items:
            raise ValueError(f"duplicate macro {name}")
        text = fmt(value) if callable(fmt) else str(fmt)
        self.items[name] = {"macro": "\\" + name, "value": value, "text": text, "source": source, "what": what}
        return text

    def get(self, name):
        return self.items[name]["text"]

    def value(self, name):
        return self.items[name]["value"]


def mname(s: str) -> str:
    """'g_s2_nested_jars' -> 'GSTwoNestedJars' (LaTeX macro names cannot contain digits or underscores)."""
    s = re.sub(r"\d", lambda m: "_" + DIGITS[int(m.group())] + "_", s)
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z]+", s) if w)


# ----------------------------------------------------------------------------- data
def main_slice(df):
    return df[(df.config == "default") & (df.rep == 1) & (df.format == "cyclonedx")]


def micro(g):
    return (g.tp_gt_strict.sum() / g.gt_primary.sum(), g.tp_gt_lenient.sum() / g.gt_primary.sum(),
            g.tp_tool_strict.sum() / g.tool_identities.sum(), g.tp_tool_lenient.sum() / g.tool_identities.sum())


def cohort(tid: str) -> str:
    return {"O": "os", "G": "gradle", "X": "public"}.get(tid.split("-")[0], "own")


def build(R: Registry):
    targets = {t["id"]: t for t in load_catalog()["targets"]}
    gts = {tid: json.loads((ROOT / "ground_truth" / f"{tid}.json").read_text(encoding="utf-8"))["components"] for tid in targets}
    m_all = pd.read_csv(RESULTS_DIR / "metrics.csv")
    m = main_slice(m_all)
    ma = m[m.layer == "all"].copy()
    ma["img"] = ma.stage.isin(IMAGE_STAGES)
    ma["cohort"] = ma.target.map(cohort)
    tables = {}

    # ---------------- corpus
    src = "targets.yaml"
    img_t = [t for t in targets.values() if t["stage"] in IMAGE_STAGES]
    R.add("NTargets", len(targets), fint, src, "scan targets")
    R.add("NImages", len(img_t), fint, src, "container-image targets (S3+P)")
    R.add("NSrcArt", len(targets) - len(img_t), fint, src, "source-tree and artifact targets (S1+S2)")
    st = Counter(t["stage"] for t in targets.values())
    R.add("NSourceTrees", st["S1"], fint, src, "S1 source trees")
    R.add("NArtifacts", st["S2"], fint, src, "S2 built artifacts")
    R.add("NImagesSThree", st["S3"], fint, src, "S3 images")
    R.add("NPlantedImages", st["P"], fint, src, "P images with planted components")
    coh = Counter(cohort(t) for t in targets)
    coh_img = Counter(cohort(t["id"]) for t in img_t)
    for c, w in (("own", "Own"), ("gradle", "Gradle"), ("os", "OS"), ("public", "Public")):
        R.add(f"NTargets{w}", coh[c], fint, src, f"targets in cohort {c}")
        R.add(f"NImages{w}", coh_img[c], fint, src, f"images in cohort {c}")
    scoreable = sorted(ma.target.unique())
    R.add("NScoreable", len(scoreable), fint, "results/metrics.csv", "targets with at least one primary GT component or tool output")
    R.add("NScoreableSrcArt", sum(1 for t in scoreable if targets[t]["stage"] not in IMAGE_STAGES), fint,
          "results/metrics.csv", "scoreable source/artifact targets")
    prim = {tid: sum(c["tier"] == "primary" for c in comps) for tid, comps in gts.items()}
    sec = {tid: sum(c["tier"] == "secondary" for c in comps) for tid, comps in gts.items()}
    R.add("NGtPrimaryAll", sum(prim.values()), fint, "ground_truth/*.json", "primary GT components, all targets")
    R.add("NGtPrimaryImages", sum(prim[t["id"]] for t in img_t), fint, "ground_truth/*.json", "primary GT components in images")
    R.add("NGtSecondaryAll", sum(sec.values()), fint, "ground_truth/*.json", "secondary GT records, all targets")
    R.add("NGtEmptyTargets", sum(1 for t in targets if prim[t] == 0), fint, "ground_truth/*.json",
          "targets without any primary GT component")
    vg = json.loads((RESULTS_DIR / "verify_gt.json").read_text(encoding="utf-8"))
    vb = json.loads((RESULTS_DIR / "verify_build.json").read_text(encoding="utf-8"))
    R.add("NVerifyGtChecks", vg["total"], fint, "results/verify_gt.json", "GT oracle/structural checks")
    R.add("NVerifyGtFailed", vg["failed"], fint, "results/verify_gt.json", "GT checks failed")
    R.add("NVerifyBuildChecks", vb["total"], fint, "results/verify_build.json", "build checks")
    R.add("NVerifyBuildFailed", vb["failed"], fint, "results/verify_build.json", "build checks failed")

    # corpus table
    rows = []
    for c, label in (("own", "Own projects"), ("gradle", "PetClinic (Gradle)"),
                     ("public", "Public images"), ("os", "OS base images")):
        ts = [t for t in targets.values() if cohort(t["id"]) == c]
        cnt = Counter(t["stage"] for t in ts)
        rows.append([label] + [fint(cnt[s]) for s in ("S1", "S2", "S3", "P")] + [fint(len(ts)), fint(sum(prim[t["id"]] for t in ts))])
    rows.append(["Total"] + [fint(st[s]) for s in ("S1", "S2", "S3", "P")] + [fint(len(targets)), R.get("NGtPrimaryAll")])
    tables["corpus"] = table(["Cohort", "S1", "S2", "S3", "P", "Targets", "Primary GT"], rows, "lrrrrrr", total_last=True)

    # ---------------- runs, determinism
    runs = json.loads((RESULTS_DIR / "tool_runs.json").read_text(encoding="utf-8"))["runs"]
    R.add("NToolRuns", len(runs), fint, "results/tool_runs.json", "tool runs recorded (all configs)")
    R.add("NToolRunsFailed", sum(r["status"] != "ok" for r in runs), fint, "results/tool_runs.json", "tool runs that failed")
    R.add("NSbomsScoredMain", len(ma), fint, "results/metrics.csv", "SBOMs scored in the main condition")
    det = pd.read_csv(T / "determinism.csv")
    dd = det[det.config == "default"]
    R.add("NDeterminismPairs", int(dd.pairs.iloc[0]), fint, "results/tables/determinism.csv", "rep1/rep2 pairs per tool")
    assert dd.pairs.nunique() == 1
    R.add("NDeterminismIdentical", int(dd.identical.sum()), fint, "results/tables/determinism.csv", "identical pairs, all tools")
    R.add("NDeterminismTotal", int(dd.pairs.sum()), fint, "results/tables/determinism.csv", "pairs, all tools")

    # ---------------- RQ1 images
    img = ma[ma.img]
    for tool in TOOLS:
        rs, rl, ps, pl = micro(img[img.tool == tool])
        w = TOOLNAME[tool]
        R.add(f"RecImg{w}", rs, f3, "results/metrics.csv", f"{tool}: micro strict recall, images")
        R.add(f"RecLenImg{w}", rl, f3, "results/metrics.csv", f"{tool}: micro lenient recall, images")
        R.add(f"PrecImg{w}", ps, f3, "results/metrics.csv", f"{tool}: micro strict precision, images")
        R.add(f"PrecLenImg{w}", pl, f3, "results/metrics.csv", f"{tool}: micro lenient precision, images")
        g = img[(img.tool == tool) & (img.gt_primary > 0)]
        R.add(f"RecMacroImg{w}", (g.tp_gt_strict / g.gt_primary).mean(), f3, "results/metrics.csv",
              f"{tool}: mean per-image strict recall")
        R.add(f"NToolIdsImg{w}", img[img.tool == tool].tool_identities.sum(), fint, "results/metrics.csv",
              f"{tool}: unique component identities reported on images")
        sa = ma[(~ma.img) & (ma.tool == tool)]
        rs2, _, ps2, _ = micro(sa)
        R.add(f"RecSrc{w}", rs2, f3, "results/metrics.csv", f"{tool}: micro strict recall, source/artifact")
        R.add(f"PrecSrc{w}", ps2, f3, "results/metrics.csv", f"{tool}: micro strict precision, source/artifact")
        for c, cw in (("own", "Own"), ("gradle", "Gradle"), ("os", "OS"), ("public", "Public")):
            gc = img[(img.tool == tool) & (img.cohort == c)]
            R.add(f"RecImg{cw}{w}", micro(gc)[0], f3, "results/metrics.csv", f"{tool}: micro strict recall, images, cohort {c}")
    tables["rq1_overall"] = table(
        ["Tool", "strict", "lenient", "per image", "strict", "lenient", "reported"],
        [[TOOLTEX[t], R.get(f"RecImg{TOOLNAME[t]}"), R.get(f"RecLenImg{TOOLNAME[t]}"), R.get(f"RecMacroImg{TOOLNAME[t]}"),
          R.get(f"PrecImg{TOOLNAME[t]}"), R.get(f"PrecLenImg{TOOLNAME[t]}"), R.get(f"NToolIdsImg{TOOLNAME[t]}")] for t in TOOLS],
        "lrrrrrr", groups=[("", 1), ("Recall", 3), ("Precision", 2), ("Components", 1)])
    tables["rq1_cohort"] = table(
        ["Cohort", "Images", "GT"] + [TOOLTEX[t] for t in TOOLS],
        [[label, R.get(f"NImages{cw}"), fint(img[(img.tool == 'syft') & (img.cohort == c)].gt_primary.sum())]
         + [R.get(f"RecImg{cw}{TOOLNAME[t]}") for t in TOOLS]
         for c, cw, label in (("own", "Own", "Own projects"), ("gradle", "Gradle", "Spring PetClinic"),
                              ("public", "Public", "Public images"), ("os", "OS", "OS base images"))]
        + [["All images", R.get("NImages"), R.get("NGtPrimaryImages")] + [R.get(f"RecImg{TOOLNAME[t]}") for t in TOOLS]],
        "lrrrrr", total_last=True)

    # by layer (ecosystem)
    lay = pd.read_csv(T / "rq1_by_layer_images.csv")
    names = {"os": "OS packages", "java": "Java (Maven)", "npm": "npm", "python": "Python (PyPI)", "go": "Go modules", "native": "Native / vendored"}
    rows = []
    for L in ("os", "java", "npm", "python", "go", "native"):
        x = lay[lay.layer == L].set_index("tool")
        n = int(x.gt_components.iloc[0])
        assert x.gt_components.nunique() == 1
        R.add(f"NGtLayer{mname(L)}", n, fint, "results/tables/rq1_by_layer_images.csv", f"GT components in images, layer {L}")
        row = [names[L], fint(n)]
        for t in TOOLS:
            R.add(f"RecLayer{mname(L)}{TOOLNAME[t]}", x.loc[t, "recall_strict"], f3, "results/tables/rq1_by_layer_images.csv", f"{t}: recall, layer {L}")
            R.add(f"PrecLayer{mname(L)}{TOOLNAME[t]}", x.loc[t, "precision_strict"], f3, "results/tables/rq1_by_layer_images.csv", f"{t}: precision, layer {L}")
        row += [R.get(f"RecLayer{mname(L)}{TOOLNAME[t]}") for t in TOOLS] + [R.get(f"PrecLayer{mname(L)}{TOOLNAME[t]}") for t in TOOLS]
        rows.append(row)
    tables["rq1_layer"] = table(["Layer", "GT"] + [TOOLTEX[t] for t in TOOLS] * 2, rows, "lrrrrrrr",
                                groups=[("", 2), ("Recall", 3), ("Precision", 3)])

    # statistics
    ct = pd.read_csv(T / "rq1_component_tests.csv")
    q = ct[ct.test.str.startswith("Cochran")].iloc[0]
    R.add("CochranQ", q.statistic, lambda v: f"{v:.1f}", "results/tables/rq1_component_tests.csv", "Cochran's Q")
    R.add("CochranP", q.p, fp, "results/tables/rq1_component_tests.csv", "Cochran's Q p-value")
    R.add("NCochranComponents", q.n_components, fint, "results/tables/rq1_component_tests.csv", "components in the paired test")
    for a, b in (("syft", "trivy"), ("syft", "cdxgen"), ("trivy", "cdxgen")):
        r = ct[ct.test == f"McNemar exact {a} vs {b}"].iloc[0]
        only = dict(re.findall(r"only (\w+)=(\d+)", r.detail))
        tag = TOOLNAME[a] + TOOLNAME[b]
        R.add(f"McNemarP{tag}", r.p_holm, fp, "results/tables/rq1_component_tests.csv", f"McNemar {a} vs {b}, Holm-adjusted")
        R.add(f"OnlyA{tag}", int(only[a]), fint, "results/tables/rq1_component_tests.csv", f"components found by {a} but not {b}")
        R.add(f"OnlyB{tag}", int(only[b]), fint, "results/tables/rq1_component_tests.csv", f"components found by {b} but not {a}")
    fr = pd.read_csv(T / "rq1_friedman.csv").iloc[0]
    R.add("FriedmanChi", fr.chi2, lambda v: f"{v:.2f}", "results/tables/rq1_friedman.csv", "Friedman chi-square, per-image recall")
    R.add("FriedmanP", fr.p, fp, "results/tables/rq1_friedman.csv", "Friedman p-value")
    R.add("NFriedmanImages", fr.n_targets, fint, "results/tables/rq1_friedman.csv", "images in the Friedman test")

    # ---------------- sensitivity
    sens = pd.read_csv(T / "sensitivity.csv")
    s_img = sens[sens.group == "images"]
    variants = [("baseline", "Baseline (pooled)"), ("macro", "Per-image mean"), ("lenient", "Lenient matching"),
                ("crates-secondary", "Embedded crates not required"), ("no-tarball-runtimes", "Without tarball runtimes"),
                ("no-wheel-so", "Without wheel-vendored .so"), ("no-go-stdlib", "Without Go stdlib"),
                ("combined", "All GT variants combined"), ("without-ghost", "Without the Ghost image")]
    rows = []
    for v, label in variants:
        x = s_img[s_img.variant == v].set_index("tool")
        order = " $>$ ".join(TOOLTEX[t] for t in x.recall.sort_values(ascending=False).index)   # ">" is not in the OT1 text font
        for t in TOOLS:
            R.add(f"Sens{mname(v)}{TOOLNAME[t]}", x.loc[t, "recall"], f3, "results/tables/sensitivity.csv", f"{t}: image recall, variant {v}")
        rows.append([label] + [R.get(f"Sens{mname(v)}{TOOLNAME[t]}") for t in TOOLS] + [order])
    tables["sensitivity"] = table(["Variant"] + [TOOLTEX[t] for t in TOOLS] + ["Order"], rows, "lrrrl")
    s_src = sens[sens.group == "source+artifact"]
    for v in ("runtime-scope", "macro"):
        x = s_src[s_src.variant == v].set_index("tool")
        for t in TOOLS:
            R.add(f"SensSrc{mname(v)}{TOOLNAME[t]}", x.loc[t, "recall"], f3, "results/tables/sensitivity.csv",
                  f"{t}: source/artifact recall, variant {v}")
    loo = pd.read_csv(T / "sensitivity_loo.csv")
    top = loo.ranking.value_counts()
    R.add("NLooImages", len(loo), fint, "results/tables/sensitivity_loo.csv", "leave-one-image-out runs")
    R.add("NLooSameOrder", int(top.iloc[0]), fint, "results/tables/sensitivity_loo.csv", "omissions that keep the pooled order")

    # ---------------- network
    j = m_all[(m_all.tool == "cdxgen") & (m_all.format == "cyclonedx") & (m_all.layer == "java")]
    nb = j[j.config == "netblocked"]
    on = j[j.config == "default"].merge(nb[["target", "rep"]], on=["target", "rep"])
    assert len(on) == len(nb)
    R.add("NNetblockedRuns", len(nb), fint, "results/metrics.csv", "cdxgen runs made while Maven Central throttled us")
    for g, w in ((on, "Online"), (nb, "Blocked")):
        R.add(f"RecCdxJava{w}", g.tp_gt_strict.sum() / g.gt_primary.sum(), f3, "results/metrics.csv", f"cdxgen Java recall, paired runs, {w}")
        R.add(f"PrecCdxJava{w}", g.tp_tool_strict.sum() / g.tool_identities.sum(), f3, "results/metrics.csv", f"cdxgen Java precision, paired runs, {w}")

    # ---------------- best-effort vs default
    bvd = pd.read_csv(T / "best_vs_default.csv")
    rows = []
    for grp, gw in (("images", "Img"), ("source+artifact", "Src")):
        for t in TOOLS:
            x = bvd[(bvd.group == grp) & (bvd.tool == t)].set_index("config")
            for cfg, cw in (("default", "Default"), ("best", "Best")):
                R.add(f"Bvd{gw}{cw}Rec{TOOLNAME[t]}", x.loc[cfg, "recall_strict"], f3, "results/tables/best_vs_default.csv", f"{t} {grp} {cfg} recall")
                R.add(f"Bvd{gw}{cw}Prec{TOOLNAME[t]}", x.loc[cfg, "precision_strict"], f3, "results/tables/best_vs_default.csv", f"{t} {grp} {cfg} precision")
            rows.append(["Images" if grp == "images" else "Source + artifacts", TOOLTEX[t]]
                        + [R.get(f"Bvd{gw}{c}{k}{TOOLNAME[t]}") for k in ("Rec", "Prec") for c in ("Default", "Best")])
    tables["best_vs_default"] = table(["Targets", "Tool", "default", "best", "default", "best"], rows, "llrrrr",
                                      groups=[("", 2), ("Recall", 2), ("Precision", 2)])

    # ---------------- RQ4 fields, formats, licenses
    fc = pd.read_csv(T / "rq4_field_correctness.csv").set_index("tool")
    fa = pd.read_csv(T / "rq4_format_agreement_summary.csv").set_index("tool")
    rows = []
    for t in TOOLS:
        w = TOOLNAME[t]
        R.add(f"PurlPresent{w}", fc.loc[t, "purl_present"], fpct, "results/tables/rq4_field_correctness.csv", f"{t}: matched components with a purl")
        R.add(f"CpePresent{w}", fc.loc[t, "cpe_present"], fpct, "results/tables/rq4_field_correctness.csv", f"{t}: with a CPE")
        R.add(f"HashPresent{w}", fc.loc[t, "hash_present"], fpct, "results/tables/rq4_field_correctness.csv", f"{t}: with a hash")
        hc = fc.loc[t, "hash_correct_when_comparable"]
        R.add(f"HashCorrect{w}", None if pd.isna(hc) else hc, lambda v: "--" if v is None else fpct(v), "results/tables/rq4_field_correctness.csv", f"{t}: hash correct when comparable")
        R.add(f"NHashComparisons{w}", fc.loc[t, "hash_comparisons"], fint, "results/tables/rq4_field_correctness.csv", f"{t}: hash comparisons")
        R.add(f"LicensePresent{w}", fc.loc[t, "license_present"], fpct, "results/tables/rq4_field_correctness.csv", f"{t}: with a license")
        R.add(f"LicenseCorrect{w}", fc.loc[t, "license_correct_when_both_known"], f3, "results/tables/rq4_field_correctness.csv", f"{t}: license correct (SPDX) when both known")
        R.add(f"NLicenseComparisons{w}", fc.loc[t, "license_comparisons"], fint, "results/tables/rq4_field_correctness.csv", f"{t}: license comparisons")
        R.add(f"SupplierPresent{w}", fc.loc[t, "supplier_present"], fpct, "results/tables/rq4_field_correctness.csv", f"{t}: with a supplier")
        R.add(f"SpdxIdentical{w}", fa.loc[t, "identical_ids"], fpct, "results/tables/rq4_format_agreement_summary.csv", f"{t}: SPDX output identical to CycloneDX")
        R.add(f"NSpdxPairs{w}", fa.loc[t, "pairs"], fint, "results/tables/rq4_format_agreement_summary.csv", f"{t}: CycloneDX/SPDX pairs compared")
        rows.append([TOOLTEX[t], R.get(f"PurlPresent{w}"), R.get(f"CpePresent{w}"), R.get(f"HashPresent{w}"), R.get(f"HashCorrect{w}"),
                     R.get(f"LicensePresent{w}"), R.get(f"LicenseCorrect{w}"), R.get(f"SpdxIdentical{w}")])
    tables["rq4_fields"] = table(["Tool", "purl", "CPE", "present", "correct", "present", "correct", "identical"], rows, "lrrrrrrr",
                                 groups=[("", 3), ("Hash", 2), ("License", 2), ("SPDX", 1)])
    lic = pd.read_csv(T / "rq4_licenses.csv").set_index(["tool", "eco"])
    rows = []
    for eco, ename in (("maven", "Maven"), ("npm", "npm"), ("pypi", "PyPI")):
        row = [ename]
        for t in TOOLS:
            x = lic.loc[(t, eco)]
            tag = f"{TOOLNAME[t]}{mname(eco)}"
            R.add(f"LicCompared{tag}", x.compared, fint, "results/tables/rq4_licenses.csv", f"{t} {eco}: comparable license pairs")
            R.add(f"LicCorrect{tag}", None if pd.isna(x.correct) else x.correct, lambda v: "--" if v is None else f3(v), "results/tables/rq4_licenses.csv", f"{t} {eco}: license correct")
            R.add(f"LicNone{tag}", x["tool-none"], fint, "results/tables/rq4_licenses.csv", f"{t} {eco}: GT knows a license, tool reports none")
            row.append(f"{R.get(f'LicCorrect{tag}')} ({R.get(f'LicCompared{tag}')})")
        rows.append(row)
    tables["licenses"] = table(["Ecosystem"] + [TOOLTEX[t] for t in TOOLS], rows, "lrrr")
    spot = pd.read_csv(T / "rq4_license_spotcheck.csv")
    R.add("NLicSpot", len(spot), fint, "results/tables/rq4_license_spotcheck.csv", "license spot-check items")
    R.add("NLicSpotGtCorrect", int((spot.gt_verdict == "correct").sum()), fint, "results/tables/rq4_license_spotcheck.csv", "GT correct in spot-check")
    R.add("NLicSpotToolWrong", int(spot.tool_verdict.str.startswith("wrong").sum()), fint, "results/tables/rq4_license_spotcheck.csv", "tool wrong in spot-check")

    # ---------------- RQ5
    s5 = pd.read_csv(T / "rq5_summary.csv").set_index(["scanner", "sbom"])
    by = pd.read_csv(T / "rq5_by_layer.csv").set_index(["layer", "scanner", "sbom"])
    rows = []
    for sc, scw in (("grype", "Grype"), ("trivy", "Trivy")):
        for sb in TOOLS:
            x = s5.loc[(sc, sb)]
            tag = f"{scw}{TOOLNAME[sb]}"
            R.add(f"CveRec{tag}", x.cve_recall, f3, "results/tables/rq5_summary.csv", f"{sc} on {sb} SBOMs: CVE-level recall")
            R.add(f"FindRec{tag}", x.finding_recall, f3, "results/tables/rq5_summary.csv", f"{sc} on {sb} SBOMs: finding-level recall")
            R.add(f"ScansFailed{tag}", x.scans_failed, fint, "results/tables/rq5_summary.csv", f"{sc} on {sb}: aborted scans")
            for L, lw in (("os", "OS"), ("application", "App")):
                R.add(f"FindRec{lw}{tag}", by.loc[(L, sc, sb), "finding_recall"], f3, "results/tables/rq5_by_layer.csv", f"{sc} on {sb}: finding recall, {L} layer")
            rows.append([scw, TOOLTEX[sb], R.get(f"CveRec{tag}"), R.get(f"FindRec{tag}"), R.get(f"FindRecOS{tag}"),
                         R.get(f"FindRecApp{tag}"), R.get(f"ScansFailed{tag}")])
    tables["rq5"] = table(["Scanner", "SBOM", "CVEs", "Findings", "OS", "App", "Aborted"], rows, "llrrrrr",
                          groups=[("", 2), ("Recall", 4), ("", 1)])
    R.add("NRefCvesGrype", s5.loc[("grype", "syft"), "ref_cves"], fint, "results/tables/rq5_summary.csv", "distinct CVEs in Grype's reference scans")
    R.add("NRefCvesTrivy", s5.loc[("trivy", "syft"), "ref_cves"], fint, "results/tables/rq5_summary.csv", "distinct CVEs in Trivy's reference scans")
    scans = json.loads((RESULTS_DIR / "rq5_scans.json").read_text(encoding="utf-8"))["scans"]
    R.add("NRqFiveScans", len(scans), fint, "results/rq5_scans.json", "RQ5 scans")
    R.add("NRqFiveScansOk", sum(s["status"] == "ok" for s in scans), fint, "results/rq5_scans.json", "RQ5 scans completed")
    val = pd.read_csv(T / "rq5_reference_validation.csv")
    R.add("NValPairs", len(val), fint, "results/tables/rq5_reference_validation.csv", "image x scanner validation pairs")
    R.add("NValExact", int((val.jaccard == 1).sum()), fint, "results/tables/rq5_reference_validation.csv", "pairs with identical CVE sets")
    R.add("NValPrimaryGaps", int(val.direct_only_findings_on_primary.sum()), fint, "results/tables/rq5_reference_validation.csv", "direct-only findings on primary GT packages")
    R.add("NValSecondary", int(val.direct_only_findings_on_secondary.sum()), fint, "results/tables/rq5_reference_validation.csv", "direct-only findings on secondary GT packages")
    R.add("NValNotInGt", int(val.direct_only_findings_not_in_gt.sum()), fint, "results/tables/rq5_reference_validation.csv", "direct-only findings on packages not in GT")
    R.add("NValRefOnly", int(val.reference_only_findings.sum()), fint, "results/tables/rq5_reference_validation.csv", "reference-only findings")
    l4 = pd.read_csv(T / "rq5_log4shell.csv")
    R.add("NLogShellPairs", len(l4), fint, "results/tables/rq5_log4shell.csv", "scanner x SBOM pairs checked for Log4Shell")
    R.add("NLogShellFound", int(l4.log4shell_found.sum()), fint, "results/tables/rq5_log4shell.csv", "pairs that report Log4Shell")

    # ---------------- RQ3 mechanisms (images)
    mech = pd.read_csv(T / "rq3_recall_by_mechanism_images.csv").set_index("mechanism")
    for mk in mech.index:
        R.add(f"NMech{mname(mk)}", mech.loc[mk, "gt_components"], fint, "results/tables/rq3_recall_by_mechanism_images.csv", f"GT components, mechanism {mk}")
        for t in TOOLS:
            R.add(f"RecMech{mname(mk)}{TOOLNAME[t]}", mech.loc[mk, t], f3, "results/tables/rq3_recall_by_mechanism_images.csv", f"{t}: recall, mechanism {mk}")

    # ---------------- RQ2: every target's recall, overall and on its application's own layer
    app_layer = {"J": "java", "G": "java", "N": "npm", "P": "python"}      # J-/G- Maven, N- npm, P- Python projects
    for r in ma.itertuples():
        R.add(f"RecTgt{mname(r.target)}{TOOLNAME[r.tool]}", r.recall_strict, f3, "results/metrics.csv",
              f"{r.tool}: recall, target {r.target} (all layers)")
    for tid in sorted({t for t in ma.target if t.split("-")[0] in app_layer}):
        L = app_layer[tid.split("-")[0]]
        x = m[(m.target == tid) & (m.layer == L)].set_index("tool")
        if x.empty:
            continue
        assert x.gt_primary.nunique() == 1
        R.add(f"NAppGt{mname(tid)}", int(x.gt_primary.iloc[0]), fint, "results/metrics.csv",
              f"primary GT components in the {L} layer of {tid}")
        for t in TOOLS:
            R.add(f"RecApp{mname(tid)}{TOOLNAME[t]}", x.loc[t, "recall_strict"], f3, "results/metrics.csv",
                  f"{t}: recall, {L} layer of {tid}")

    # ---------------- what the strict errors on images are made of
    fps = main_slice(pd.read_csv(RESULTS_DIR / "false_positives.csv"))
    fps = fps[fps.stage.isin(IMAGE_STAGES)]
    mis = main_slice(pd.read_csv(RESULTS_DIR / "misses.csv"))
    mis = mis[mis.stage.isin(IMAGE_STAGES) & (mis.eco == "maven")]
    for t in TOOLS:
        R.add(f"NFpImg{TOOLNAME[t]}", int((fps.tool == t).sum()), fint, "results/false_positives.csv",
              f"{t}: image components matching no GT record (genuine false positives)")
        mt = mis[mis.tool == t]
        R.add(f"NJavaMissImg{TOOLNAME[t]}", len(mt), fint, "results/misses.csv", f"{t}: strict misses of Maven components in images")
        R.add(f"NJavaMissNsImg{TOOLNAME[t]}", int(mt.lenient_match.str.contains("namespace-diff").sum()), fint,
              "results/misses.csv", f"{t}: ... of which reported with a different Maven groupId")

    # ---------------- merged SBOMs: a component counts as found if any tool of the combination finds it (strict)
    from itertools import combinations
    from score import vnorm
    mall = main_slice(pd.read_csv(RESULTS_DIR / "misses.csv"))
    missed = {t: set(zip(g.target, g.key, g.version.fillna("").astype(str))) for t, g in mall.groupby("tool")}
    prim_ids = {grp: [(tid, c["key"], "" if c["version"] is None else str(c["version"]))
                      for tid, t in targets.items() if (t["stage"] in IMAGE_STAGES) == (grp == "Img")
                      for c in gts[tid] if c["tier"] == "primary"] for grp in ("Img", "Src")}
    for k in (1, 2, 3):
        for combo in combinations(TOOLS, k):
            tag = "All" if k == 3 else "".join(TOOLNAME[t] for t in combo)
            for grp in ("Img", "Src"):
                ids = prim_ids[grp]
                n_missed = sum(all(c in missed[t] for t in combo) for c in ids)
                if k > 1:
                    R.add(f"RecUnion{tag}{grp}", 1 - n_missed / len(ids), f3, "results/misses.csv",
                          f"merged SBOM {'+'.join(combo)}: recall, {'images' if grp == 'Img' else 'source/artifact'}")
                    if k == 3:
                        R.add(f"NMissAll{grp}", n_missed, fint, "results/misses.csv",
                              f"primary components missed by all three tools, {'images' if grp == 'Img' else 'source/artifact'}")
            # precision of the merged image SBOM: distinct identities over the combination's SBOMs
            tot = strict = 0
            for tid, t in targets.items():
                if t["stage"] not in IMAGE_STAGES:
                    continue
                cls = {}
                for tool in combo:
                    f = RESULTS_DIR / "matches" / f"default-{tool}-rep1-cyclonedx-{tid}.json"
                    for c in (json.loads(f.read_text(encoding="utf-8"))["tool_components"] if f.exists() else []):
                        ident = (c["key"], vnorm(c["eco"], c["version"]))
                        if cls.get(ident) not in ("exact", "alias"):
                            cls[ident] = c["class"]
                tot += len(cls)
                strict += sum(v in ("exact", "alias") for v in cls.values())
            if k == 1:   # sanity: the merge rule applied to one SBOM must give that tool's own precision
                assert abs(strict / tot - R.value(f"PrecImg{TOOLNAME[combo[0]]}")) < 1e-12, combo
            else:
                R.add(f"PrecUnion{tag}Img", strict / tot, f3, "results/matches/",
                      f"merged SBOM {'+'.join(combo)}: strict precision, images")

    # ---------------- root-cause evidence (every row, as Ev... macros)
    for f in ("rootcause_evidence.csv", "rootcause_evidence_images.csv"):
        ev = pd.read_csv(T / f)
        for r in ev.itertuples():
            R.add("Ev" + mname(r.id), r.value, fint, f"results/tables/{f}", r.description)
    return tables


# ----------------------------------------------------------------------------- JSS version only (P16_PAPER=jss)
SAMPLE_DIR = ROOT / "results" / "sample"
SAMPLING = ROOT / "results" / "sampling" / "sample_20261201.json"


def fdiff(x) -> str:
    """A signed difference or correlation in math mode, so that a negative value gets a real minus sign."""
    return "$0.000$" if round(x, 3) == 0 else f"${x:.3f}$"


def fci(lo: str, hi: str) -> str:
    return f"[{lo}, {hi}]"


def cargo_layer() -> pd.DataFrame:
    """Rust crates in images (ecosystem cargo), the layer that rq1_by_layer_images.csv does not list.

    Ground truth: primary cargo records of the image targets (they come only from SBOMs embedded in Python wheels).
    Recall: those records minus the tool's strict misses (misses.csv). Precision: the tool's cargo components that
    match strictly, from the per-component match records. Same columns as rq1_by_layer_images.csv."""
    targets = {t["id"]: t for t in load_catalog()["targets"]}
    img = [tid for tid, t in targets.items() if t["stage"] in IMAGE_STAGES]
    gt = {tid: [c for c in json.loads((ROOT / "ground_truth" / f"{tid}.json").read_text(encoding="utf-8"))["components"]
                if c["tier"] == "primary" and c["eco"] == "cargo"] for tid in img}
    n = sum(len(v) for v in gt.values())
    ms = main_slice(pd.read_csv(RESULTS_DIR / "misses.csv"))
    ms = ms[ms.stage.isin(IMAGE_STAGES) & (ms.eco == "cargo")]
    rows = []
    for tool in TOOLS:
        comps = []
        for tid in img:
            f = RESULTS_DIR / "matches" / f"default-{tool}-rep1-cyclonedx-{tid}.json"
            if f.exists():
                comps += [c for c in json.loads(f.read_text(encoding="utf-8"))["tool_components"] if c["eco"] == "cargo"]
        strict = sum(c["class"] in ("exact", "alias") for c in comps)
        rows.append({"layer": "cargo", "tool": tool, "targets": sum(1 for v in gt.values() if v), "gt_components": n,
                     "tool_components": len(comps), "recall_strict": 1 - (ms.tool == tool).sum() / n,
                     "precision_strict": strict / len(comps) if comps else float("nan")})
    return pd.DataFrame(rows)


def build_jss(R: Registry, tables: dict):
    """Numbers and tables that only the JSS version uses: effect sizes with bootstrap CIs, the in-the-wild sample,
    the direct-scan baseline, the ground-truth audit, the re-check on newer tool versions and the Rust-crate layer.
    Tables of the IEEE version that the JSS version changes are replaced here (cohort, fields, RQ5)."""
    ST = SAMPLE_DIR / "tables"

    # ---------------- Rust crates in images: the seventh layer of Fig. 2
    cg = cargo_layer().set_index("tool")
    R.add("NGtLayerCargo", int(cg.gt_components.iloc[0]), fint, "ground_truth/*.json", "GT components in images, Rust crates (cargo)")
    for t in TOOLS:
        R.add(f"RecLayerCargo{TOOLNAME[t]}", cg.loc[t, "recall_strict"], f3, "results/misses.csv", f"{t}: recall, Rust crates in images")
        R.add(f"PrecLayerCargo{TOOLNAME[t]}", cg.loc[t, "precision_strict"], f3, "results/matches/", f"{t}: precision, Rust crates in images")
    layers = ("Os", "Java", "Npm", "Python", "Go", "Native", "Cargo")
    assert sum(R.value(f"NGtLayer{L}") for L in layers) == R.value("NGtPrimaryImages"), "layers must sum to all image components"

    # ---------------- effect sizes with bootstrap CIs (scripts/effects.py), corpus and sample
    from effects import B as NBOOT, SEED
    R.add("NBootstrap", NBOOT, fint, "scripts/effects.py", "bootstrap resamples")
    R.add("BootstrapSeed", SEED, fint, "scripts/effects.py", "bootstrap seed")
    met = {"pooled_recall": "Rec", "mean_image_recall": "RecMean", "pooled_precision": "Prec",
           "pooled_recall_diff": "RecDiff", "mean_image_recall_diff": "RecMeanDiff", "rank_biserial": "Rb"}
    for study, S, path in (("main", "Main", T / "rq1_effects.csv"), ("sample", "Sample", ST / "rq1_effects.csv")):
        ef = pd.read_csv(path)
        assert set(ef.study) == {study}
        R.add(f"Eff{S}Images", int(ef.n_images.iloc[0]), fint, path.relative_to(ROOT).as_posix(), f"{study}: images in the bootstrap")
        src = path.relative_to(ROOT).as_posix()
        for r in ef.itertuples():
            if r.kind == "tool":
                tag, fmt = f"Eff{S}{met[r.metric]}{TOOLNAME[r.a]}", f3
            else:
                tag, fmt = f"Eff{S}{met[r.metric]}{TOOLNAME[r.a]}{TOOLNAME[r.b]}", fdiff
            what = f"{study}: {r.metric} {r.a}{'' if r.kind == 'tool' else ' - ' + r.b}"
            R.add(tag, r.estimate, fmt, src, what)
            R.add(tag + "Lo", r.ci_low, fmt, src, what + ", 95% CI lower bound")
            R.add(tag + "Hi", r.ci_high, fmt, src, what + ", 95% CI upper bound")
            if r.metric == "rank_biserial":
                pair = f"{TOOLNAME[r.a]}{TOOLNAME[r.b]}"
                R.add(f"Eff{S}Better{pair}A", int(r.a_better), fint, src, f"{study}: images where {r.a} has higher recall than {r.b}")
                R.add(f"Eff{S}Better{pair}B", int(r.b_better), fint, src, f"{study}: images where {r.b} has higher recall than {r.a}")
                R.add(f"Eff{S}Equal{pair}", int(r.equal), fint, src, f"{study}: images where {r.a} and {r.b} have equal recall")
    for t in TOOLS:   # the bootstrap's point estimates are the paper's RQ1 values (all corpus runs succeeded)
        w = TOOLNAME[t]
        assert abs(R.value(f"EffMainRec{w}") - R.value(f"RecImg{w}")) < 1e-12, t
        assert abs(R.value(f"EffMainPrec{w}") - R.value(f"PrecImg{w}")) < 1e-12, t
        assert abs(R.value(f"EffMainRecMean{w}") - R.value(f"RecMacroImg{w}")) < 1e-12, t
    rows = [[TOOLTEX[t]] + [f"{R.get(f'EffMain{k}{TOOLNAME[t]}')} {fci(R.get(f'EffMain{k}{TOOLNAME[t]}Lo'), R.get(f'EffMain{k}{TOOLNAME[t]}Hi'))}"
                            for k in ("Rec", "RecMean", "Prec")] for t in TOOLS]
    tables["rq1_effects_tools"] = table(["Tool", "Pooled recall", "Mean per-image recall", "Pooled precision"], rows, "lccc")
    rows = []
    for a, b in (("syft", "trivy"), ("syft", "cdxgen"), ("trivy", "cdxgen")):
        p = f"{TOOLNAME[a]}{TOOLNAME[b]}"
        rows.append([f"{TOOLTEX[a]} -- {TOOLTEX[b]}"]
                    + [f"{R.get(f'EffMain{k}{p}')} {fci(R.get(f'EffMain{k}{p}Lo'), R.get(f'EffMain{k}{p}Hi'))}" for k in ("RecDiff", "RecMeanDiff", "Rb")]
                    + [f"{R.get(f'EffMainBetter{p}A')}/{R.get(f'EffMainBetter{p}B')}/{R.get(f'EffMainEqual{p}')}"])
    tables["rq1_effects_pairs"] = table(["Pair", "Pooled recall diff.", "Mean recall diff.", "Rank-biserial $r$", "A/B/="], rows, "lcccc")

    # ---------------- in-the-wild sample: frame, selection, ground truth, runs
    smp = json.loads(SAMPLING.read_text(encoding="utf-8"))
    src = "results/sampling/sample_20261201.json"
    R.add("NSampleFrame", smp["frame_size"], fint, src, "Docker Hub official images in the sampling frame")
    R.add("NSampleEligible", smp["eligible"], fint, src, "eligible images")
    R.add("NSampleStrata", len(smp["allocation"]), fint, src, "strata (Docker Hub categories) with eligible images")
    R.add("NSampleImages", smp["n"], fint, src, "images sampled")
    excl = smp["excluded_by_reason"]
    assert smp["frame_size"] - smp["eligible"] == sum(excl.values())
    for reason, w in (("already in corpus", "Corpus"), ("no linux/amd64 latest", "Platform"),
                      ("not updated in the last 12 months", "Stale"), ("empty base image", "Empty")):
        R.add(f"NSampleExcl{w}", excl[reason], fint, src, f"images excluded: {reason}")
    assert set(excl) == {"already in corpus", "no linux/amd64 latest", "not updated in the last 12 months", "empty base image"}
    import yaml
    cat = [t for t in yaml.safe_load((ROOT / "targets_sample.yaml").read_text(encoding="utf-8"))["targets"] if not t.get("cut")]
    assert len(cat) == smp["n"] and all("@sha256:" in t["image"] for t in cat), "sample catalog: one digest-pinned image per sampled image"
    sgt = {t["id"]: json.loads((ROOT / "ground_truth" / f"{t['id']}.json").read_text(encoding="utf-8"))["components"] for t in cat}
    sprim = {tid: sum(c["tier"] == "primary" for c in comps) for tid, comps in sgt.items()}
    R.add("NSampleGt", sum(sprim.values()), fint, "ground_truth/W-*.json", "primary GT components in the sample")
    R.add("NSampleScoreable", sum(v > 0 for v in sprim.values()), fint, "ground_truth/W-*.json", "sample images with at least one primary GT component")
    R.add("NSampleEmpty", sum(v == 0 for v in sprim.values()), fint, "ground_truth/W-*.json", "sample images without any component")
    assert R.value("NSampleScoreable") == R.value("EffSampleImages")
    svg = json.loads((SAMPLE_DIR / "verify_gt.json").read_text(encoding="utf-8"))
    R.add("NSampleGtChecks", svg["total"], fint, "results/sample/verify_gt.json", "GT checks, sample")
    R.add("NSampleGtChecksFailed", svg["failed"], fint, "results/sample/verify_gt.json", "GT checks failed, sample")
    sm = main_slice(pd.read_csv(SAMPLE_DIR / "metrics.csv"))
    sa = sm[sm.layer == "all"]
    assert int(sa[sa.tool == "syft"].gt_primary.sum()) == R.value("NSampleGt")
    for t in TOOLS:
        R.add(f"NSampleNotEval{TOOLNAME[t]}", int(sa[sa.tool == t].not_evaluated.sum()), fint, "results/sample/metrics.csv",
              f"{t}: sample components from ecosystems the GT does not read (not evaluated)")
        R.add(f"NSampleToolIds{TOOLNAME[t]}", int(sa[sa.tool == t].tool_identities.sum()), fint, "results/sample/metrics.csv",
              f"{t}: evaluated component identities reported on the sample")
    ov = pd.read_csv(ST / "rq1_overall_images.csv").set_index("tool")
    R.add("SampleRecTrivyCompleted", ov.loc["trivy", "recall_strict"], f3, "results/sample/tables/rq1_overall_images.csv",
          "trivy: pooled recall on the sample images where its run completed")
    sruns = json.loads((SAMPLE_DIR / "tool_runs.json").read_text(encoding="utf-8"))["runs"]
    failed = [r for r in sruns if r["status"] != "ok"]
    R.add("NSampleToolRuns", len(sruns), fint, "results/sample/tool_runs.json", "tool runs on the sample")
    R.add("NSampleToolRunsFailed", len(failed), fint, "results/sample/tool_runs.json", "failed tool runs on the sample")
    assert {(r["tool"], r["target"]) for r in failed} == {("trivy", "W-sonarqube")}, "the only failure is Trivy on SonarQube"
    lay = pd.read_csv(ST / "rq1_by_layer_images.csv")
    for L in ("os", "go", "java"):
        R.add(f"NSampleGtLayer{mname(L)}", int(lay[(lay.layer == L) & (lay.tool == "syft")].gt_components.iloc[0]), fint,
              "results/sample/tables/rq1_by_layer_images.csv", f"sample GT components, layer {L}")

    # cohort table of the corpus plus the sample as its own row
    mi = main_slice(pd.read_csv(RESULTS_DIR / "metrics.csv"))
    mi = mi[(mi.layer == "all") & mi.stage.isin(IMAGE_STAGES) & (mi.tool == "syft")]
    coh_gt = mi.groupby(mi.target.map(cohort)).gt_primary.sum()
    rows = [[label, R.get(f"NImages{cw}"), fint(coh_gt[cw.lower()])] + [R.get(f"RecImg{cw}{TOOLNAME[t]}") for t in TOOLS]
            for cw, label in (("Own", "Own projects"), ("Gradle", "Spring PetClinic"), ("Public", "Public images"), ("OS", "OS base images"))]
    rows.append(["All corpus images", R.get("NImages"), R.get("NGtPrimaryImages")] + [R.get(f"RecImg{TOOLNAME[t]}") for t in TOOLS])
    rows.append(["Docker Hub sample", R.get("NSampleScoreable"), R.get("NSampleGt")] + [R.get(f"EffSampleRec{TOOLNAME[t]}") for t in TOOLS])
    tables["rq1_cohort"] = table(["Cohort", "Images", "GT"] + [TOOLTEX[t] for t in TOOLS], rows, "lrrrrr", total_last=False)
    rows = [[TOOLTEX[t]] + [f"{R.get(f'EffSample{k}{TOOLNAME[t]}')} {fci(R.get(f'EffSample{k}{TOOLNAME[t]}Lo'), R.get(f'EffSample{k}{TOOLNAME[t]}Hi'))}"
                            for k in ("Rec", "Prec")] + [R.get(f"NSampleNotEval{TOOLNAME[t]}")] for t in TOOLS]
    tables["sample"] = table(["Tool", "Pooled recall", "Pooled precision", "Not evaluated"], rows, "lccr")

    # ---------------- ground-truth audit (scripts/audit_gt.py)
    au = json.loads((T / "gt_audit_summary.json").read_text(encoding="utf-8"))
    src = "results/tables/gt_audit_summary.json"
    for part, w in (("components", "Records"), ("matches", "Matches")):
        a = au[part]
        assert a["unresolved"] == 0 and set(a["final"]) == {"correct"} and sum(a["auto"].values()) == a["sampled"]
        R.add(f"NAudit{w}", a["sampled"], fint, src, f"audit: {part} sampled")
        R.add(f"NAudit{w}Correct", a["final"]["correct"], fint, src, f"audit: {part} confirmed correct")
        R.add(f"NAudit{w}Auto", a["auto"].get("correct", 0), fint, src, f"audit: {part} confirmed by the automatic rules")
        R.add(f"NAudit{w}Review", a["auto"].get("review", 0), fint, src, f"audit: {part} decided one by one against the evidence")
    R.add("AuditSeed", au["seed"], fint, src, "audit sampling seed")
    # second, independent rater of the judgment items (scripts/audit_agreement.py)
    ag = json.loads((T / "gt_audit_agreement.json").read_text(encoding="utf-8"))
    src = "results/tables/gt_audit_agreement.json"
    assert ag["items"] == au["components"]["auto"].get("review", 0) + au["matches"]["auto"].get("review", 0)
    assert not ag["verdicts_changed"]
    R.add("NAuditRated", ag["items"], fint, src, "audit: judgment items rated by both raters")
    R.add("NAuditRatersAgree", ag["agree"], fint, src, "audit: judgment items on which the two raters agree")
    R.add("NAuditRatersDisagree", ag["disagree"], fint, src, "audit: judgment items on which the two raters disagree")
    R.add("AuditKappa", ag["kappa"], f3, src, "audit: Cohen's kappa between the two raters")

    # ---------------- re-check of the root causes on the newest cdxgen (scripts/recheck_versions.py)
    rc = pd.read_csv(T / "rootcause_recheck.csv")
    beh = rc[~rc.check.str.startswith("code_")]
    old, new = [c for c in rc.columns if c.startswith("cdxgen_")]
    def numerator(v):
        return str(v).split("/")[0]
    same = [numerator(r[old]) == numerator(r[new]) for _, r in beh.iterrows()]
    R.add("NRecheckBehaviours", len(beh), fint, "results/tables/rootcause_recheck.csv", "behaviour checks re-run on the newer cdxgen")
    R.add("NRecheckUnchanged", sum(same), fint, "results/tables/rootcause_recheck.csv", "behaviour checks with the same outcome")
    assert all(same), "a root-cause behaviour changed in the newer cdxgen: revise the text"
    rt = pd.read_csv(T / "rootcause_recheck_trivy.csv").set_index("check")
    o, nw = "trivy_0.76.2", "trivy_0.77.0"
    src = "results/tables/rootcause_recheck_trivy.csv"
    R.add("NRecheckTrivyChecks", len(rt), fint, src, "Trivy checks re-run on 0.77.0")
    R.add("NRecheckTrivyUnchanged", int((rt[o] == rt[nw]).sum()), fint, src, "Trivy checks with the same outcome on 0.77.0")
    assert (rt[o] == rt[nw]).all(), "a Trivy behaviour changed in 0.77.0: revise the text"
    assert rt.loc["ghost_app_npm_found", o] == R.value("EvGhostNpmGhostAppFoundTrivy"), "re-check reproduces the study value"
    R.add("RecheckTrivyDebianSyft", int(rt.loc["debian_cves_from_syft_sbom", nw]), fint, src,
          "trivy sbom 0.77.0 on Syft's SBOM of debian:bookworm-slim: distinct CVEs")
    R.add("RecheckTrivyDebianOwn", int(rt.loc["debian_cves_from_own_sbom", nw]), fint, src,
          "trivy sbom 0.77.0 on Trivy's own SBOM of debian:bookworm-slim: distinct CVEs")

    # ---------------- RQ5: direct image scans (the scanner's own result on the image) and the sample
    def rq5_recall(tables_dir, scanner, sbom, level):
        """CVE- or finding-level recall over ALL images: an image without an SBOM or with an aborted scan finds nothing."""
        pt = pd.read_csv(tables_dir / "rq5_per_target.csv")
        g = pt[pt.scanner == scanner]
        ref_col, found_col = ("ref_cves", "cves_found") if level == "cve" else ("ref_findings", "found")
        ref = g.groupby("target")[ref_col].agg(["min", "max"])
        assert (ref["min"] == ref["max"]).all(), "the reference is the same for every SBOM of an image"
        return g[g.sbom == sbom][found_col].fillna(0).sum() / ref["max"].sum()
    for sc in ("grype", "trivy"):
        for sb in TOOLS:   # the rule reproduces the corpus values, where every SBOM exists
            assert abs(rq5_recall(T, sc, sb, "cve") - R.value(f"CveRec{sc.capitalize()}{TOOLNAME[sb]}")) < 1e-12
            assert abs(rq5_recall(T, sc, sb, "finding") - R.value(f"FindRec{sc.capitalize()}{TOOLNAME[sb]}")) < 1e-12
    for study, S, d in (("main", "", T), ("sample", "Sample", ST)):
        v = pd.read_csv(d / "rq5_reference_validation.csv")
        pt = pd.read_csv(d / "rq5_per_target.csv")
        for sc in ("grype", "trivy"):
            g = v[v.scanner == sc]
            ref = pt[pt.scanner == sc].groupby("target").ref_cves.max()
            assert set(g.target) == set(ref.index)
            R.add(f"{S}DirectCveRec{sc.capitalize()}", g.common.fillna(0).sum() / ref.sum(), f3, f"{d.relative_to(ROOT).as_posix()}/rq5_reference_validation.csv",
                  f"{study}: {sc} scanning each image directly, CVE recall against the reference SBOM (failed scan = 0)")
            R.add(f"{S}NDirectFailed{sc.capitalize()}", int((g.status != "ok").sum()), fint, f"{d.relative_to(ROOT).as_posix()}/rq5_reference_validation.csv",
                  f"{study}: direct scans by {sc} that failed")
    by = pd.read_csv(ST / "rq5_by_layer.csv").set_index(["layer", "scanner", "sbom"])
    s5 = pd.read_csv(ST / "rq5_summary.csv").set_index(["scanner", "sbom"])
    R.add("NSampleRefCvesGrype", int(pd.read_csv(ST / "rq5_per_target.csv").query("scanner == 'grype'").groupby("target").ref_cves.max().sum()), fint,
          "results/sample/tables/rq5_per_target.csv", "sample: CVEs per image in Grype's reference scans, summed")
    R.add("NSampleRefCvesTrivy", int(pd.read_csv(ST / "rq5_per_target.csv").query("scanner == 'trivy'").groupby("target").ref_cves.max().sum()), fint,
          "results/sample/tables/rq5_per_target.csv", "sample: CVEs per image in Trivy's reference scans, summed")
    for sc, scw in (("grype", "Grype"), ("trivy", "Trivy")):
        for sb in TOOLS:
            tag = f"{scw}{TOOLNAME[sb]}"
            R.add(f"SampleCveRec{tag}", rq5_recall(ST, sc, sb, "cve"), f3, "results/sample/tables/rq5_per_target.csv", f"sample: {sc} on {sb} SBOMs, CVE recall")
            R.add(f"SampleFindRec{tag}", rq5_recall(ST, sc, sb, "finding"), f3, "results/sample/tables/rq5_per_target.csv", f"sample: {sc} on {sb} SBOMs, finding recall")
            for L, lw in (("os", "OS"), ("application", "App")):
                ref = by.loc[(L, sc, "syft"), "ref_findings"]
                assert ref == by.loc[(L, sc, "cdxgen"), "ref_findings"], "Syft and cdxgen SBOMs exist for every sample image"
                R.add(f"SampleFindRec{lw}{tag}", by.loc[(L, sc, sb), "found"] / ref, f3, "results/sample/tables/rq5_by_layer.csv",
                      f"sample: {sc} on {sb}: finding recall, {L} layer (missing SBOM = 0)")
            R.add(f"SampleScansFailed{tag}", int(s5.loc[(sc, sb), "scans_failed"]), fint, "results/sample/tables/rq5_summary.csv", f"sample: {sc} on {sb}: aborted scans")
            R.add(f"SampleNoSbom{tag}", R.value("NSampleImages") - int(s5.loc[(sc, sb), "targets"]), fint, "results/sample/tables/rq5_summary.csv",
                  f"sample: images without a {sb} SBOM to scan")

    def rq5_rows(S):
        rows = []
        for sc, scw in (("grype", "Grype"), ("trivy", "Trivy")):
            for sb in TOOLS:
                tag = f"{scw}{TOOLNAME[sb]}"
                aborted = R.value(f"{S}ScansFailed{tag}") + (R.value(f"SampleNoSbom{tag}") if S else 0)
                rows.append([scw, TOOLTEX[sb], R.get(f"{S}CveRec{tag}"), R.get(f"{S}FindRec{tag}"), R.get(f"{S}FindRecOS{tag}"),
                             R.get(f"{S}FindRecApp{tag}"), fint(aborted)])
            rows.append([scw, "direct scan", R.get(f"{S}DirectCveRec{scw}"), "--", "--", "--", R.get(f"{S}NDirectFailed{scw}")])
        return rows
    head = ["Scanner", "SBOM", "CVEs", "Findings", "OS", "App", "Failed"]
    out = [f"\\begin{{tabular}}{{@{{}}llrrrrr@{{}}}}", "\\toprule",
           " & & \\multicolumn{4}{c}{Recall} & \\\\", "\\cmidrule(lr){3-6}", " & ".join(head) + " \\\\", "\\midrule",
           f"\\multicolumn{{7}}{{@{{}}l}}{{\\emph{{Corpus ({R.get('NImages')} images)}}}} \\\\"]
    out += [" & ".join(r) + " \\\\" for r in rq5_rows("")]
    out += ["\\midrule", f"\\multicolumn{{7}}{{@{{}}l}}{{\\emph{{Docker Hub sample ({R.get('NSampleImages')} images)}}}} \\\\"]
    out += [" & ".join(r) + " \\\\" for r in rq5_rows("Sample")]
    out += ["\\bottomrule", "\\end{tabular}"]
    tables["rq5"] = "\n".join(out) + "\n"

    # ---------------- RQ4 fields in one unit (per cent), replacing the table that mixed shares and percentages
    fc = pd.read_csv(T / "rq4_field_correctness.csv").set_index("tool")
    rows = []
    for t in TOOLS:
        w = TOOLNAME[t]
        R.add(f"LicenseCorrectPct{w}", fc.loc[t, "license_correct_when_both_known"], fpct, "results/tables/rq4_field_correctness.csv",
              f"{t}: license correct (SPDX) when both known, per cent")
        rows.append([TOOLTEX[t], R.get(f"PurlPresent{w}"), R.get(f"CpePresent{w}"), R.get(f"HashPresent{w}"), R.get(f"HashCorrect{w}"),
                     R.get(f"LicensePresent{w}"), R.get(f"LicenseCorrectPct{w}"), R.get(f"SpdxIdentical{w}")])
    tables["rq4_fields"] = table(["Tool", "purl", "CPE", "present", "correct", "present", "correct", "identical"], rows, "lrrrrrrr",
                                 groups=[("", 3), ("Hash", 2), ("License", 2), ("SPDX", 1)])
    return tables


# ----------------------------------------------------------------------------- LaTeX tables
def table(header: list[str], rows: list[list[str]], spec: str, total_last: bool = False,
          groups: list[tuple[str, int]] | None = None) -> str:
    """booktabs table; `groups` adds a spanning header row, e.g. [("", 1), ("Recall", 3), ("Precision", 2)]."""
    out = [f"\\begin{{tabular}}{{@{{}}{spec}@{{}}}}", "\\toprule"]
    if groups:
        cells, rules, col = [], [], 1
        for label, span in groups:
            if not label:
                cells += [""] * span                 # one empty cell per spanned column, so later groups line up
            else:
                cells.append(f"\\multicolumn{{{span}}}{{c}}{{{label}}}" if span > 1 else label)
            if label:
                rules.append(f"\\cmidrule(lr){{{col}-{col + span - 1}}}")
            col += span
        out += [" & ".join(cells) + " \\\\", "".join(rules)]
    out += [" & ".join(header) + " \\\\", "\\midrule"]
    for i, r in enumerate(rows):
        if total_last and i == len(rows) - 1:
            out.append("\\midrule")
        out.append(" & ".join(r) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}"]
    return "\n".join(out) + "\n"


GROUPS = [  # (title, macro-name prefixes) for the human review list; first match wins
    ("JSS: effect sizes with bootstrap CIs", ("Eff", "NBootstrap", "BootstrapSeed")),
    ("JSS: in-the-wild sample", ("NSample", "Sample")),
    ("JSS: ground-truth audit and re-check on newer versions", ("NAudit", "AuditSeed", "AuditKappa", "NRecheck", "RecheckTrivy")),
    ("JSS: direct image scans (RQ5 baseline)", ("DirectCveRec", "NDirectFailed")),
    ("RQ2: recall per target (lifecycle and base images)", ("RecTgt", "RecApp", "NAppGt")),
    ("Composition of strict errors on images", ("NFpImg", "NJavaMiss")),
    ("Merged SBOMs (tool combinations)", ("RecUnion", "PrecUnion", "NMissAll")),
    ("RQ3: recall by inclusion mechanism (images)", ("NMech", "RecMech")),
    ("Root-cause evidence", ("Ev",)),
    ("Corpus and ground truth", ("NTargets", "NImages", "NSrcArt", "NSourceTrees", "NArtifacts", "NPlanted", "NScoreable",
                                 "NGt", "NVerify")),
    ("Tool runs and determinism", ("NToolRuns", "NSboms", "NDeterminism")),
    ("Sensitivity analysis", ("Sens", "NLoo")),
    ("Network dependence (cdxgen, Maven Central)", ("RecCdxJava", "PrecCdxJava", "NNetblocked")),
    ("Best-effort vs default configuration", ("Bvd",)),
    ("RQ4: fields, formats, licenses", ("Purl", "Cpe", "Hash", "NHash", "License", "NLicense", "Supplier", "Spdx", "NSpdx", "Lic", "NLic")),
    ("RQ5: vulnerability findings", ("CveRec", "FindRec", "ScansFailed", "NRef", "NRqFive", "NVal", "NLogShell")),
    ("RQ1: coverage and accuracy (images unless stated)", ("Rec", "Prec", "NToolIds", "Cochran", "NCochran", "McNemar", "Only",
                                                         "Friedman", "NFriedman")),
]


def write_review(R: Registry):
    """paper/generated/numbers_review.md: every number, grouped, with what it is and where it comes from."""
    grouped: dict[str, list] = {g: [] for g, _ in GROUPS}
    for name, it in R.items.items():
        g = next((g for g, pre in GROUPS if name.startswith(pre)), None)
        if g is None:
            raise ValueError(f"no review group for {name}")
        grouped[g].append(it)
    order = ["Corpus and ground truth", "Tool runs and determinism", "RQ1: coverage and accuracy (images unless stated)",
             "Sensitivity analysis", "RQ3: recall by inclusion mechanism (images)", "Root-cause evidence",
             "RQ4: fields, formats, licenses", "RQ5: vulnerability findings", "Network dependence (cdxgen, Maven Central)",
             "Best-effort vs default configuration"]
    if PAPER_NAME == "jss":
        order += [g for g, _ in GROUPS if g.startswith("JSS:")]
    out = ["# Every number the paper may use", "",
           f"Generated by `scripts/paper_numbers.py` ({len(R.items)} numbers). Each is cross-checked where an independent",
           "path exists (`scripts/check_paper.py --numbers`). Printed form = what appears in the paper.", ""]
    for g in order:
        out += [f"## {g} ({len(grouped[g])})", "", "| Macro | Printed | What | Source |", "|---|---|---|---|"]
        for it in grouped[g]:
            printed = re.sub(r"\{,\}", ",", it["text"]).replace("\\,\\%", " %").replace("$", "")
            out.append(f"| `{it['macro']}` | {printed} | {it['what']} | `{it['source']}` |")
        out.append("")
    (OUT / "numbers_review.md").write_text("\n".join(out), encoding="utf-8")


def main() -> int:
    R = Registry()
    tables = build(R)
    if PAPER_NAME == "jss":
        tables = build_jss(R, tables)
    OUT.mkdir(parents=True, exist_ok=True)
    lines = ["% Generated by scripts/paper_numbers.py from results/ and ground_truth/ -- do not edit by hand.", ""]
    for name, it in R.items.items():
        lines.append(f"\\newcommand{{{it['macro']}}}{{{it['text']}}}% {it['source']}: {it['what']}")
    (OUT / "numbers.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
    pd.DataFrame([{"macro": it["macro"], "value": it["value"], "printed": it["text"], "source": it["source"], "what": it["what"]}
                  for it in R.items.values()]).to_csv(OUT / "numbers.csv", index=False)
    for name, tex in tables.items():
        (OUT / f"tab_{name}.tex").write_text("% Generated by scripts/paper_numbers.py -- do not edit by hand.\n" + tex, encoding="utf-8")
    write_review(R)
    log(f"{len(R.items)} numbers -> {OUT.relative_to(ROOT).as_posix()}/numbers.tex; {len(tables)} tables -> tab_*.tex")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
