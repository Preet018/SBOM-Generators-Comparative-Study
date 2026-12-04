"""Blind rating sheet for the second, independent rater of the ground-truth audit.

  python scripts/make_rating_sheet.py [outdir]     -> <outdir>/rating_sheet_second_rater.csv (default work/rater2)

The sheet lists the audit items whose verdict required a judgment (results/tables/gt_audit_review.csv): the
ground-truth records (A...) and the matcher classifications (B...). For each item it shows only evidence: the tool's
component and where the tool's own SBOM says it found it (work/sboms/default), the ground-truth record it was paired
with (ground_truth/), for unpaired items the ground-truth records at the same file and a search of the image's file
system (work/rootfs, not archived: rebuilt from targets.yaml), and for the two records the facts from the build
record. It never shows the first rater's verdict or note, the matcher's class or group, or the automatic check output.
The second rater filled in LABEL, REASON and CONFIDENCE following docs/audit_second_rater/RATING_GUIDE.md; the completed sheet is
results/tables/gt_audit_second_rater.csv, and scripts/audit_agreement.py computes the agreement (Cohen's kappa).
"""
import csv, io, json, re, sys, tarfile
from collections import defaultdict
from pathlib import Path

import pandas as pd

from common import ROOT, WORK

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else WORK / "rater2"
OUT.mkdir(parents=True, exist_ok=True)
T = ROOT / "results" / "tables"
review = pd.read_csv(T / "gt_audit_review.csv")
ids = set(review.id)
comps = pd.read_csv(T / "gt_audit_components.csv")
matches = pd.read_csv(T / "gt_audit_matches.csv")
assert set(comps.id[comps.auto_verdict == "review"]) | set(matches.id[matches.auto_verdict == "review"]) == ids


def named(x):
    return isinstance(x, str) and x != ""


def walk(cs):
    for c in cs or []:
        yield c
        yield from walk(c.get("components"))


_sbom = {}
def sbom_components(tool, target):
    k = (tool, target)
    if k not in _sbom:
        f = ROOT / "work" / "sboms" / "default" / tool / "rep1" / f"{target}.json"
        _sbom[k] = list(walk(json.loads(f.read_text(encoding="utf-8")).get("components"))) if f.exists() else []
    return _sbom[k]


_gt = {}
def gt_components(target):
    if target not in _gt:
        _gt[target] = json.loads((ROOT / "ground_truth" / f"{target}.json").read_text(encoding="utf-8"))["components"]
    return _gt[target]


KEEP = re.compile(r"path|srcfile|filepath|foundby|pkgtype|package:type|SrcName|PkgID", re.I)
def tool_facts(tool, target, purl, name, version):
    comps_ = sbom_components(tool, target)
    hits = [c for c in comps_ if named(purl) and c.get("purl") == purl]
    if not hits and named(name):
        hits = [c for c in comps_ if c.get("name") == name and str(c.get("version") or "") == str(version or "")]
    facts = []
    for c in hits[:2]:
        for p in c.get("properties", []) or []:
            if KEEP.search(p.get("name", "")) and "layerID" not in p.get("name", ""):
                facts.append(f"{p['name'].replace('internal:', '')}={p['value']}")
        ev = c.get("evidence") or {}
        for o in ev.get("occurrences", []) or []:
            facts.append(f"occurrence={o.get('location')}")
        idn = ev.get("identity")
        for i in (idn if isinstance(idn, list) else [idn] if idn else []):
            for m in i.get("methods", []) or []:
                facts.append(f"identified by {m.get('technique')}: {m.get('value', '')}")
    facts = list(dict.fromkeys(facts))
    return "; ".join(facts)[:700] if facts else "(the tool's SBOM gives no file location for this component)"


def gt_facts(target, purl):
    for c in gt_components(target):
        if c.get("purl") == purl:
            paths = c.get("paths") or []
            more = f" (+{len(paths) - 3} more)" if len(paths) > 3 else ""
            return c.get("name"), c.get("version"), c.get("evidence"), "; ".join(paths[:3]) + more
    return "", "", "", ""


def gt_at_same_file(target, files):
    """Ground-truth records whose own file is exactly one of these files (full path; file name only for temp copies)."""
    full = {f.lstrip("/") for f in files if f and not f.startswith(("jar-deps", "/tmp/"))}
    base = {f.rsplit("/", 1)[-1] for f in files if f}
    out = []
    for c in gt_components(target):
        for q in (c.get("paths") or []):
            q = q.lstrip("/")
            if "!" in q:
                continue
            if q in full or (not full and q.rsplit("/", 1)[-1] in base):
                out.append(c["purl"])
                break
    return "; ".join(out[:5]) or "none"


BUILD_FILES = re.compile(r"(^|/)(meson\.build|CMakeLists\.txt|[^/]*\.cmake|Cargo\.toml)$")
def image_search(target, names):
    """Per name: image files whose base name contains it, and build files that mention it as a word."""
    tar = ROOT / "work" / "rootfs" / f"{target}.tar"
    res = {n: {"files": [], "build": []} for n in names}
    if not tar.exists():
        return res
    pats = {n: re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])") for n in names}
    with tarfile.open(tar) as tf:
        for m in tf:
            base = m.name.rsplit("/", 1)[-1].lower()
            for n in names:
                if n.lower() in base and len(res[n]["files"]) < 4:
                    res[n]["files"].append(m.name)
            if m.isfile() and m.size < 400_000 and BUILD_FILES.search(m.name):
                try:
                    txt = tf.extractfile(m).read().decode("utf-8", "replace")
                except Exception:  # noqa
                    continue
                for n in names:
                    if len(res[n]["build"]) < 3 and pats[n].search(txt):
                        res[n]["build"].append(m.name)
    return res


rows = []
# ground-truth records (A items): facts from the build record and the binary
A_FACTS = {
    "A102": "Build record work/buildinfo/tcp-server/musl-version.txt (written by 'apk info -v musl' in the build stage) reads musl-1.2.5-r13. "
            "The binary app/server has no ELF interpreter (it is statically linked). The version string does not occur in the binary.",
    "A105": "The build recipe variants/tcp-server/Dockerfile downloads cJSON tag v1.7.18 and compiles its source into the program. "
            "The binary app/server contains 162 symbols starting with cJSON_. The version string does not occur in the binary.",
}
for _, c in comps[comps.id.isin(ids)].iterrows():
    rows.append(dict(id=c.id, item_type="GT record", tool="", target=c.target, tool_name="", tool_version="", tool_purl="",
                     tool_location="", gt_name=c["name"], gt_version=c.version, gt_purl=c.purl,
                     gt_source=c.gt_evidence, gt_files=c.path, gt_records_at_same_file="", image_search="",
                     evidence=A_FACTS[c.id]))

mrev = matches[matches.id.isin(ids)].copy()
need = defaultdict(set)                     # image searches: unpaired items whose tool record gives no file
for _, m in mrev[mrev.gt_purl.isna()].iterrows():
    if not named(m.tool_path) and named(m.tool_name):
        need[m.target].add(m.tool_name)
searches = {t: image_search(t, sorted(n)) for t, n in need.items()}

FILE_RE = re.compile(r"(?:SrcFile|FilePath|path|occurrence)=([^;]+)")
for _, m in mrev.iterrows():
    paired = named(m.gt_purl)
    gname, gver, gsrc, gfiles = gt_facts(m.target, m.gt_purl) if paired else ("", "", "", "")
    loc = tool_facts(m.tool, m.target, m.tool_purl, m.tool_name, m.tool_version if named(m.tool_version) else "")
    if named(m.tool_path) and m.tool_path not in loc:
        loc = f"path={m.tool_path}" + ("" if loc.startswith("(") else "; " + loc)
    srch, same = "", ""
    if not paired:
        same = gt_at_same_file(m.target, [f.strip() for f in FILE_RE.findall(loc)])
        if m.tool_name in searches.get(m.target, {}):
            sr = searches[m.target][m.tool_name]
            srch = ("files whose name contains it: " + ("; ".join(sr["files"]) or "none")
                    + " | build files (meson.build, CMakeLists.txt, *.cmake, Cargo.toml) that mention it: "
                    + ("; ".join(sr["build"]) or "none"))
    rows.append(dict(id=m.id, item_type="tool component, paired with a GT record" if paired else "tool component, no GT partner",
                     tool=m.tool, target=m.target, tool_name=m.tool_name if named(m.tool_name) else "(no name)",
                     tool_version=m.tool_version if named(m.tool_version) else "",
                     tool_purl=m.tool_purl if named(m.tool_purl) else "(none)", tool_location=loc,
                     gt_name=gname, gt_version=gver, gt_purl=m.gt_purl if paired else "", gt_source=gsrc, gt_files=gfiles,
                     gt_records_at_same_file=same, image_search=srch, evidence=""))

rows.sort(key=lambda r: r["id"])
cols = ["id", "item_type", "tool", "target", "tool_name", "tool_version", "tool_purl", "tool_location",
        "gt_name", "gt_version", "gt_purl", "gt_source", "gt_files", "gt_records_at_same_file", "image_search", "evidence",
        "LABEL", "REASON", "CONFIDENCE"]
buf = io.StringIO()
w = csv.DictWriter(buf, cols, lineterminator="\r\n")
w.writeheader()
for r in rows:
    w.writerow({**r, "LABEL": "", "REASON": "", "CONFIDENCE": ""})
(OUT / "rating_sheet_second_rater.csv").write_bytes(("﻿" + buf.getvalue()).encode("utf-8"))   # BOM so Excel reads UTF-8
print(len(rows), "rows;", pd.Series([r["item_type"] for r in rows]).value_counts().to_dict())
