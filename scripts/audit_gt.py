"""Independent audit of a random sample of the ground truth (GT) and of the tool-to-GT matches.

Part A, GT components: a stratified random sample of PRIMARY GT records is re-checked against the raw evidence in the
artifact, with parsers written for this audit (nothing is imported from extract_gt.py or score.py):
  deb / apk           the package database text in the exported file system (dpkg status, status.d, apk installed)
  rpm                 `rpm -qa` run on the image's own rpm database (official tool, helper container)
  maven               the JAR itself: META-INF/maven/**/pom.properties (nested JARs opened in place), else the file
                      name plus the SHA-1 confirmed against Maven Central (results/public_java_ids.json) or the
                      build's own dependency list
  npm                 the installed package.json (name, version)
  pypi                the dist-info METADATA (Name, Version)
  golang              `go version -m` on the binary (official tool, helper container)
  embedded SBOMs      the SBOM file inside the wheel
  other               file present + version string in the file or a release file, or the build record
  source trees (S1)   the build tool's own resolution output (mvn dependency:list, npm ls, pip report, gradle)
Part B, matches: a stratified random sample of tool components (default config, rep 1, CycloneDX, image targets) with
the class the scorer gave them. Each is re-judged from the tool's own record (purl, name, version, file path) and the
GT record it was matched to.

Every row gets an automatic verdict (correct / wrong / review) and its evidence. Rows marked `review` are judged by hand;
the hand verdicts are stored in results/tables/gt_audit_review.csv (one row per audited item: id, verdict, note).

Outputs: results/tables/gt_audit_components.csv, gt_audit_matches.csv, gt_audit_summary.json
Usage:   python scripts/audit_gt.py [--data-root DIR]   (DIR holds work/ and results/matches/; default: this checkout)
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import re
import subprocess
import tarfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "results" / "tables"
SEED = 16
N_IMG, N_SRC, N_MATCH = 125, 25, 150
IMAGE_STAGES = {"S3", "P"}
GOLANG_IMAGE = "golang:1.25"
RPM_IMAGE = "registry.access.redhat.com/ubi9/ubi-minimal:latest"


# ----------------------------------------------------------------------------- helpers
def pep503(n: str) -> str:
    return re.sub(r"[-_.]+", "-", n).lower()


def strip_epoch(v: str | None) -> str | None:
    return re.sub(r"^\d+:", "", v) if v else v


class Rootfs:
    """Read files from an exported image file system (tar), following hard links, without extracting it."""
    _cache: dict[str, "Rootfs"] = {}

    def __init__(self, tar: Path):
        self.tf = tarfile.open(tar)
        self.members = {}
        for m in self.tf.getmembers():
            self.members[m.name.lstrip("./")] = m

    @classmethod
    def of(cls, data: Path, tid: str) -> "Rootfs":
        if tid not in cls._cache:
            cls._cache[tid] = cls(data / "work" / "rootfs" / f"{tid}.tar")
        return cls._cache[tid]

    def read(self, path: str) -> bytes | None:
        m = self.members.get(path.lstrip("/"))
        if m is None:
            return None
        while m.issym():
            target = (Path(m.name).parent / m.linkname).as_posix() if not m.linkname.startswith("/") else m.linkname
            m = self.members.get(target.lstrip("./").lstrip("/"))
            if m is None:
                return None
        f = self.tf.extractfile(m)
        return f.read() if f else None

    def glob(self, rx: str) -> list[str]:
        r = re.compile(rx)
        return [n for n in self.members if r.search(n)]


def open_nested(outer: bytes, inner_path: str) -> bytes | None:
    """`a.jar!/BOOT-INF/lib/b.jar!/x` -> bytes of the innermost entry."""
    data = outer
    for part in inner_path.split("!/"):
        if not part:
            continue
        try:
            data = zipfile.ZipFile(io.BytesIO(data)).read(part)
        except (KeyError, zipfile.BadZipFile):
            return None
    return data


def read_artifact(data_root: Path, tid: str, stage: str, path: str) -> bytes | None:
    first, _, rest = path.partition("!/")
    if stage in IMAGE_STAGES:
        outer = Rootfs.of(data_root, tid).read(first)
    else:
        p = data_root / "work" / "artifacts" / tid / first
        outer = p.read_bytes() if p.is_file() else None
    if outer is None or not rest:
        return outer
    return open_nested(outer, rest)


def pom_props(jar: bytes) -> list[dict]:
    out = []
    try:
        z = zipfile.ZipFile(io.BytesIO(jar))
    except zipfile.BadZipFile:
        return out
    for n in z.namelist():
        if n.startswith("META-INF/maven/") and n.endswith("/pom.properties"):
            kv = dict(re.findall(r"^\s*([A-Za-z]+)\s*=\s*(.*?)\s*$", z.read(n).decode("utf-8", "replace"), re.M))
            out.append(kv)
    return out


def deb_stanzas(text: str) -> list[dict]:
    out = []
    for block in re.split(r"\n\s*\n", text):
        d, key = {}, None
        for line in block.splitlines():
            if line[:1] in (" ", "\t") and key:
                d[key] += "\n" + line.strip()
            elif ":" in line:
                key, _, val = line.partition(":")
                d[key.strip()] = val.strip()
        if d.get("Package"):
            out.append(d)
    return out


# ----------------------------------------------------------------------------- official-tool oracles (cached)
_go_cache: dict[tuple, str] = {}
_rpm_cache: dict[str, dict] = {}


def go_version_m(data_root: Path, tid: str, path: str, scratch: Path) -> str:
    key = (tid, path)
    if key not in _go_cache:
        b = Rootfs.of(data_root, tid).read(path)
        if b is None:
            _go_cache[key] = ""
        else:
            d = scratch / "go"
            d.mkdir(parents=True, exist_ok=True)
            f = d / hashlib.sha1(f"{tid}/{path}".encode()).hexdigest()
            f.write_bytes(b)
            p = subprocess.run(["docker", "run", "--rm", "-v", f"{d.resolve()}:/b:ro", GOLANG_IMAGE,
                                "go", "version", "-m", f"/b/{f.name}"], capture_output=True, text=True)
            _go_cache[key] = p.stdout
    return _go_cache[key]


def rpm_qa(data_root: Path, tid: str, dbpath: str, scratch: Path) -> dict:
    if tid not in _rpm_cache:
        fs = Rootfs.of(data_root, tid)
        d = scratch / "rpm" / tid
        d.mkdir(parents=True, exist_ok=True)
        for n in fs.glob("^" + re.escape(dbpath.rsplit("/", 1)[0]) + "/[^/]+$"):
            b = fs.read(n)
            if b is not None:
                (d / n.rsplit("/", 1)[1]).write_bytes(b)
        p = subprocess.run(["docker", "run", "--rm", "-v", f"{d.resolve()}:/db", RPM_IMAGE, "rpm", "--dbpath", "/db",
                            "-qa", "--qf", "%{NAME}\t%{VERSION}-%{RELEASE}\n"], capture_output=True, text=True)
        rows = defaultdict(set)
        for line in p.stdout.splitlines():
            if "\t" in line:
                n, v = line.split("\t")
                rows[n].add(v)
        _rpm_cache[tid] = rows
    return _rpm_cache[tid]


# ----------------------------------------------------------------------------- Part A: one GT record
def check_component(c: dict, tid: str, stage: str, data_root: Path, scratch: Path, ctx: dict) -> tuple[str, str]:
    eco, name, ver, mech = c["eco"], c["name"], c["version"], c["mechanism"]
    paths = c.get("paths") or []

    # ---- source trees: the build tool's own resolution output
    if stage == "S1":
        bi = data_root / "work" / "buildinfo"
        if eco == "maven" and tid.startswith("J-"):
            txt = (bi / "bakery-backend" / "maven-all.txt").read_text(encoding="utf-8", errors="replace")
            hit = re.search(rf"{re.escape(c['namespace'])}:{re.escape(name)}:jar:(?:[^:\s]+:)?{re.escape(ver)}:(\w+)", txt)
            return ("correct" if hit else "wrong",
                    f"mvn dependency:list: {hit.group(0) if hit else 'not listed'}")
        if eco == "maven" and tid.startswith("G-"):
            for f in sorted((bi / "petclinic-gradle").glob("gradle-*Classpath.txt")):
                if f"{c['namespace']}:{name}:{ver}" in f.read_text(encoding="utf-8", errors="replace"):
                    return "correct", f"gradle resolution ({f.name}) lists {c['namespace']}:{name}:{ver}"
            return "wrong", "not in any gradle classpath report"
        if eco == "npm":
            lock = json.loads((ROOT / "corpus" / "bakery-inventory-management" / "bakery-inventory-frontend" /
                               "package-lock.json").read_text(encoding="utf-8"))
            full = f"{c['namespace']}/{name}" if c.get("namespace") else name      # scoped packages: @scope/name
            ent = lock.get("packages", {}).get(f"node_modules/{full}")
            if ent is None:
                return "wrong", "not in package-lock.json"
            dev = bool(ent.get("dev"))
            ok = ent.get("version") == ver and ((c.get("scope") == "dev") == dev)
            return ("correct" if ok else "wrong"), f"package-lock.json: {name}@{ent.get('version')} dev={dev}; GT scope={c.get('scope')}"
        if eco == "pypi":
            seen = []
            for f in sorted((bi / "log-anomaly").glob("pip-report-*.json")):
                for it in json.loads(f.read_text(encoding="utf-8")).get("install", []):
                    md = it.get("metadata", {})
                    if pep503(md.get("name", "")) == pep503(name):
                        seen.append((f.name, md.get("version")))
            ok = any(v == ver for _, v in seen)
            return ("correct" if ok else ("review" if seen else "wrong")), f"pip install --report: {seen[:3] or 'not listed'}"
        return "review", "no rule for this source record"

    # ---- OS packages
    if eco == "deb":
        fs = Rootfs.of(data_root, tid)
        texts = []
        for p in fs.glob(r"^var/lib/dpkg/(status|status\.d/[^/]+)$"):
            b = fs.read(p)
            if b:
                texts.append(b.decode("utf-8", "replace"))
        for st in deb_stanzas("\n\n".join(texts)):
            if st["Package"] == name and strip_epoch(st.get("Version")) == strip_epoch(ver):
                status = st.get("Status", "install ok installed (status.d)")
                ok = "installed" in status
                return ("correct" if ok else "wrong"), f"dpkg: {name} {st.get('Version')} [{status}]"
        return "wrong", f"dpkg database has no {name} {ver}"
    if eco == "apk":
        b = Rootfs.of(data_root, tid).read("lib/apk/db/installed") or b""
        for block in b.decode("utf-8", "replace").split("\n\n"):
            kv = dict(l.split(":", 1) for l in block.splitlines() if len(l) > 2 and l[1] == ":")
            if kv.get("P") == name:
                return ("correct" if kv.get("V") == ver else "wrong"), f"apk installed: P:{name} V:{kv.get('V')}"
        return "wrong", f"apk database has no {name}"
    if eco == "rpm":
        db = paths[0] if paths else "var/lib/rpm/rpmdb.sqlite"
        qa = rpm_qa(data_root, tid, db, scratch)
        vs = qa.get(name, set())
        ok = strip_epoch(ver) in vs
        return ("correct" if ok else ("review" if vs else "wrong")), f"rpm -qa: {name} {sorted(vs) or 'absent'}"

    # ---- Java
    if eco == "maven":
        if mech in ("shaded", "shaded-relocated"):
            jar = read_artifact(data_root, tid, stage, paths[0])
            props = pom_props(jar) if jar else []
            hit = [p for p in props if p.get("artifactId") == name]
            if hit:
                ok = hit[0].get("version") == ver and hit[0].get("groupId") == c["namespace"]
                return ("correct" if ok else "wrong"), f"embedded pom.properties in uber-JAR: {hit[0]}"
            return "review", f"uber-JAR has no pom.properties for {name} ({len(props)} pom.properties)"
        jar = read_artifact(data_root, tid, stage, paths[0]) if paths else None
        if jar is None:
            return "wrong", f"JAR not found at {paths[:1]}"
        sha1 = hashlib.sha1(jar).hexdigest()
        if c.get("hashes", {}).get("sha1") and c["hashes"]["sha1"] != sha1:
            return "wrong", f"SHA-1 of the file ({sha1}) differs from the GT record"
        props = [p for p in pom_props(jar) if p.get("artifactId") == name]
        if props:
            p = props[0]
            ok = p.get("groupId") == c["namespace"] and p.get("version") == ver
            return ("correct" if ok else "wrong"), f"pom.properties {p.get('groupId')}:{p.get('artifactId')}:{p.get('version')}"
        pub = ctx["public_ids"].get(sha1)
        if pub:
            ok = pub.get("g") == c["namespace"] and pub.get("a") == name and pub.get("v", ver) == ver
            return ("correct" if ok else "wrong"), f"no pom.properties; Maven Central SHA-1 match {pub.get('g')}:{pub.get('a')}:{pub.get('v')} ({pub.get('confirmed_by')})"
        fname = paths[0].rsplit("/", 1)[-1]
        in_name = ver in fname and name in fname
        build = ctx["build_gavs"]
        gav_ok = f"{c['namespace']}:{name}:{ver}" in build
        if in_name and gav_ok:
            return "correct", f"no pom.properties; file name {fname}, build dependency list has {c['namespace']}:{name}:{ver}"
        return "review", f"no pom.properties; file {fname}; in build list: {gav_ok}; sha1 {sha1}"

    # ---- npm
    if eco == "npm":
        if mech == "bundled-js":
            maps = list((data_root / "work" / "buildinfo" / "bakery-frontend" / "dist-with-maps").rglob("*.map"))
            src = " ".join(m.read_text(encoding="utf-8", errors="replace") for m in maps)
            used = f"node_modules/{name}/" in src
            lock = json.loads((ROOT / "corpus" / "bakery-inventory-management" / "bakery-inventory-frontend" /
                               "package-lock.json").read_text(encoding="utf-8"))
            lv = lock.get("packages", {}).get(f"node_modules/{name}", {}).get("version")
            ok = used and lv == ver
            return ("correct" if ok else "wrong"), f"source maps reference node_modules/{name}/: {used}; lockfile version {lv}"
        for p in paths:
            b = read_artifact(data_root, tid, stage, p if p.endswith("package.json") else p.rstrip("/") + "/package.json")
            if b:
                try:
                    pj = json.loads(b.decode("utf-8", "replace"))
                except json.JSONDecodeError:
                    continue
                ok = pj.get("name") == name or pj.get("name", "").endswith("/" + name)
                ok = ok and pj.get("version") == ver
                return ("correct" if ok else "wrong"), f"{p}: name={pj.get('name')} version={pj.get('version')}"
        return "review", f"package.json not readable at {paths[:1]}"

    # ---- Python
    if eco == "pypi":
        if mech == "vendored-source":
            b = read_artifact(data_root, tid, stage, paths[0])
            vm = re.search(rb"__version__\s*=\s*['\"]([^'\"]+)", b or b"")
            got = vm.group(1).decode() if vm else None
            return ("correct" if b and got == ver else "review"), f"{paths[0]} present={b is not None}, __version__={got}"
        for p in paths:
            b = read_artifact(data_root, tid, stage, p)
            if b:
                txt = b.decode("utf-8", "replace")
                n = re.search(r"^Name:\s*(.+)$", txt, re.M)
                v = re.search(r"^Version:\s*(.+)$", txt, re.M)
                ok = n and v and pep503(n.group(1).strip()) == pep503(name) and v.group(1).strip() == ver
                return ("correct" if ok else "wrong"), f"{p.rsplit('/', 2)[-2]}: Name={n and n.group(1).strip()} Version={v and v.group(1).strip()}"
        return "review", f"METADATA not readable at {paths[:1]}"

    # ---- Go modules in binaries
    if eco == "golang":
        out = go_version_m(data_root, tid, paths[0], scratch)
        if not out:
            return "review", "go version -m produced no output"
        if name == "stdlib":
            m = re.search(r":\s+(go[\d.]+)", out)
            got = m.group(1) if m else None
            ok = got and got.lstrip("go") == (ver or "").lstrip("gov")
            return ("correct" if ok else "wrong"), f"go version -m: toolchain {got}"
        for line in out.splitlines():
            f = line.split("\t")
            if len(f) >= 4 and f[1] in ("mod", "dep") and f[2] == name:
                got = f[3]
                ok = (ver is None and got == "(devel)") or got == ver or (got == "(devel)" and mech == "manual-download")
                return ("correct" if ok else "wrong"), f"go version -m: {f[1]} {name} {got}"
            if len(f) >= 4 and f[1] == "=>" and f[2] == name:
                return ("correct" if f[3] == ver else "review"), f"go version -m: replace => {name} {f[3]}"
        return "wrong", f"go version -m does not list {name}"

    # ---- SBOMs embedded in wheels
    if mech == "wheel-embedded-sbom":
        b = read_artifact(data_root, tid, stage, paths[0])
        if not b:
            return "wrong", "embedded SBOM missing"
        sb = json.loads(b.decode("utf-8", "replace"))
        comps = sb.get("components", []) or sb.get("packages", [])
        hit = [x for x in comps if (x.get("name") == name) and str(x.get("version") or x.get("versionInfo")) == str(ver)]
        return ("correct" if hit else "wrong"), f"{paths[0].rsplit('/', 1)[-1]}: {len(hit)} component(s) {name}@{ver}"

    # ---- everything else: file present + version evidence
    fs_file = read_artifact(data_root, tid, stage, paths[0]) if paths else None
    if mech == "runtime-outside-pm" and paths:
        rel = read_artifact(data_root, tid, stage, paths[0].rstrip("/") + "/release")
        if rel:
            m = re.search(rb'JAVA_RUNTIME_VERSION="([^"]+)"|JAVA_VERSION="([^"]+)"', rel)
            got = (m.group(1) or m.group(2)).decode() if m else None
            ok = got is not None and (ver.startswith(got.split("+")[0]) or got.replace("+", ".").startswith(ver))
            return ("correct" if ok else "review"), f"{paths[0]}/release: {got}"
    if mech == "wheel-vendored-so":
        return ("correct" if fs_file else "wrong"), f"{paths[0].rsplit('/', 1)[-1]} present={fs_file is not None} (GT version {ver})"
    if fs_file is not None and ver:
        found = ver.encode() in fs_file
        return ("correct" if found else "review"), f"{paths[0]} present; version string {ver} in file: {found}"
    if mech in ("static-link", "vendored-source") or c["evidence"] == "planted.json":
        return "review", f"planted; file present={fs_file is not None}"
    return "review", f"no automatic rule (evidence: {c['evidence']})"


# ----------------------------------------------------------------------------- Part B: one match
def check_match(row: dict, gtc: dict | None) -> tuple[str, str]:
    cls = row["class"]
    tool_id = f"{row['key']}@{row['version']}"
    if cls == "unmatched":
        return "review", f"tool reports {row['purl'] or row['name']} at {row['paths'][:1]}; no GT record"
    g = f"{gtc['key']}@{gtc['version']}" if gtc else "?"
    if cls == "exact":
        same = (row["key"] == gtc["key"] and strip_epoch(str(row["version"] or "")).lstrip("vgo")
                == strip_epoch(str(gtc["version"] or "")).lstrip("vgo"))
        return ("correct" if same else "review"), f"tool {tool_id} == GT {g}"
    if cls == "alias":
        alts = {a.lower() for a in gtc.get("alt_names", [])} | {gtc["name"].lower()}
        ok = (row["name"] or "").lower().rsplit("/", 1)[-1] in alts or (row["name"] or "").lower() in alts
        return ("correct" if ok else "review"), f"tool name {row['name']} in GT names {sorted(alts)}; GT {g}"
    if cls == "namespace-diff":
        same_file = bool(set(row["paths"]) & set(gtc.get("paths", []))) if gtc else False
        return ("correct" if same_file else "review"), f"tool {tool_id} vs GT {g}; same file: {same_file}"
    return "review", f"{cls}: tool {tool_id} vs GT {g}"


# ----------------------------------------------------------------------------- sampling
def allocate(groups: dict, total: int, rng: random.Random, minimum: int = 3) -> list:
    """Stratified sample: at least `minimum` per stratum (or all, if fewer), the rest proportional to size."""
    keys = sorted(groups)
    take = {k: min(minimum, len(groups[k])) for k in keys}
    left = total - sum(take.values())
    sizes = {k: len(groups[k]) - take[k] for k in keys}
    tot = sum(sizes.values())
    for k in keys:
        take[k] += min(sizes[k], round(left * sizes[k] / tot)) if tot else 0
    out = []
    for k in keys:
        out += rng.sample(groups[k], min(take[k], len(groups[k])))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", default=str(ROOT))
    a = ap.parse_args()
    data_root = Path(a.data_root).resolve()
    scratch = ROOT / "work" / "tmp" / "gt_audit"          # binaries and rpm databases copied out for the oracles
    targets = {t["id"]: t for t in __import__("yaml").safe_load((ROOT / "targets.yaml").read_text(encoding="utf-8"))["targets"]
               if not t.get("cut")}
    gts = {tid: json.loads((ROOT / "ground_truth" / f"{tid}.json").read_text(encoding="utf-8"))["components"] for tid in targets}
    pub = json.loads((ROOT / "results" / "public_java_ids.json").read_text(encoding="utf-8"))["by_sha1"]
    bi = data_root / "work" / "buildinfo"
    build = set()
    for f in [bi / "bakery-backend" / "maven-all.txt"] + sorted((bi / "petclinic-gradle").glob("gradle-*Classpath.txt")):
        for g, art, v in re.findall(r"([\w.\-]+):([\w.\-]+):(?:jar:)?(?:[\w.\-]+:)?([\w.\-+]+)", f.read_text(encoding="utf-8", errors="replace")):
            build.add(f"{g}:{art}:{v}")
    ctx = {"public_ids": pub, "build_gavs": build}

    # Part A
    rng = random.Random(SEED)
    img, src = defaultdict(list), defaultdict(list)
    for tid, comps in gts.items():
        stage = targets[tid]["stage"]
        for i, c in enumerate(comps):
            if c["tier"] != "primary":
                continue
            if stage in IMAGE_STAGES:
                img[c["mechanism"]].append((tid, i))
            else:
                src[f"{stage}/{c['eco']}"].append((tid, i))
    sample = [("image", x) for x in allocate(img, N_IMG, rng)] + [("source/artifact", x) for x in allocate(src, N_SRC, rng, 2)]
    rows = []
    for n, (grp, (tid, i)) in enumerate(sample, 1):
        c = gts[tid][i]
        try:
            verdict, ev = check_component(c, tid, targets[tid]["stage"], data_root, scratch, ctx)
        except Exception as e:   # noqa: BLE001 - recorded and judged by hand
            verdict, ev = "review", f"check failed: {type(e).__name__}: {e}"
        rows.append({"id": f"A{n:03d}", "group": grp, "target": tid, "stage": targets[tid]["stage"], "eco": c["eco"],
                     "mechanism": c["mechanism"], "name": c["name"], "version": c["version"], "purl": c["purl"],
                     "gt_evidence": c["evidence"], "path": (c.get("paths") or [""])[0], "auto_verdict": verdict,
                     "audit_evidence": ev})
    # Part B
    rng = random.Random(SEED + 1)
    strata = defaultdict(list)
    mdir = data_root / "results" / "matches"
    for tid, t in targets.items():
        if t["stage"] not in IMAGE_STAGES:
            continue
        for tool in ("syft", "trivy", "cdxgen"):
            f = mdir / f"default-{tool}-rep1-cyclonedx-{tid}.json"
            if not f.exists():
                continue
            for r in json.loads(f.read_text(encoding="utf-8"))["tool_components"]:
                cls = r["class"]
                group = "strict" if cls in ("exact", "alias") else ("unmatched" if cls == "unmatched" else "lenient")
                strata[f"{group}"].append((tool, tid, r))
    quota = {"strict": 60, "lenient": 45, "unmatched": 45}
    mrows = []
    for grp in ("strict", "lenient", "unmatched"):
        # within a group, spread over tools and classes before sampling
        by = defaultdict(list)
        for x in strata[grp]:
            by[(x[0], x[2]["class"])].append(x)
        for n_, (tool, tid, r) in enumerate(allocate(by, quota[grp], rng, 2)):
            gtc = gts[tid][r["gt_index"]] if r.get("gt_index") is not None else None
            verdict, ev = check_match(r, gtc)
            mrows.append({"id": f"B{len(mrows) + 1:03d}", "group": grp, "tool": tool, "target": tid, "class": r["class"],
                          "tool_purl": r["purl"], "tool_name": r["name"], "tool_version": r["version"],
                          "tool_path": (r["paths"] or [""])[0], "gt_purl": gtc["purl"] if gtc else "",
                          "gt_tier": r.get("gt_tier") or "", "auto_verdict": verdict, "audit_evidence": ev})

    import csv
    TABLES.mkdir(parents=True, exist_ok=True)
    for name, data in (("gt_audit_components.csv", rows), ("gt_audit_matches.csv", mrows)):
        with open(TABLES / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)

    # merge hand verdicts
    review = {}
    rf = TABLES / "gt_audit_review.csv"
    if rf.exists():
        for r in csv.DictReader(open(rf, encoding="utf-8")):
            review[r["id"]] = r
    summary = {}
    for part, data in (("components", rows), ("matches", mrows)):
        final = []
        for r in data:
            v = review.get(r["id"], {}).get("verdict") or r["auto_verdict"]
            final.append(v)
        summary[part] = {"sampled": len(data), "auto": dict(Counter(r["auto_verdict"] for r in data)),
                         "final": dict(Counter(final)),
                         "unresolved": sum(v == "review" for v in final)}
    summary["seed"] = SEED
    (TABLES / "gt_audit_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
