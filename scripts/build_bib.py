"""Build paper/references.bib from paper/bib/sources.yaml, verifying every entry against its authority.

  doi     Crossref record (https://api.crossref.org/works/<doi>): authors, title, venue, year, volume, pages
  arxiv   arXiv API record: authors, title, year; cited as an arXiv preprint with its DOI 10.48550/arXiv.<id>
  manual  fields from sources.yaml; the official page (url) is fetched and must be reachable, contain the
          title's significant words and every personal author's surname. Sites that refuse automated access
          (verified_by: search) are not fetched -- and no attempt is made to get around their block; the
          entry carries the evidence of a manual web check instead, and the report says so.

An entry whose fetched title does not match `title` (exact after normalisation, or prefix with title_match: prefix)
fails the build. Responses are cached in work/cache/bib/ so rebuilding needs no network.
Report: paper/generated/bib_check.csv.

Usage: python scripts/build_bib.py [--refresh]
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import html
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import yaml

from common import PAPER_DIR, PAPER_NAME, ROOT, WORK, log

SRC = PAPER_DIR / "bib" / "sources.yaml"
OUT = PAPER_DIR / "references.bib"
REPORT = PAPER_DIR / "generated" / "bib_check.csv"
CACHE = WORK / "cache" / "bib"
UA = {"User-Agent": "Mozilla/5.0 (bibliography check; p16 study)"}
IEEE_MONTHS = ["Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.", "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec."]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
STOP = {"a", "an", "the", "of", "for", "and", "in", "on", "to", "with", "by", "from", "at", "its", "is", "via"}


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", html.unescape(t)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def fetch(url: str, kind: str, refresh: bool) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / (re.sub(r"[^A-Za-z0-9]+", "_", url)[-150:] + f".{kind}")
    if f.exists() and not refresh:
        return follow_redirect(url, f.read_text(encoding="utf-8"), kind, refresh)
    text, err = None, None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                text = r.read().decode("utf-8", "replace")
            break
        except urllib.error.URLError as e:
            err = e
            if "CERTIFICATE_VERIFY_FAILED" in str(e):
                # Python's CA bundle lacks an intermediate the OS trusts (ntia.gov): same request through curl,
                # which uses the operating system's certificate store. Not used for HTTP refusals (403 etc.).
                p = subprocess.run(["curl", "-sSL", "--max-time", "60", url], capture_output=True)
                if p.returncode == 0:
                    text = p.stdout.decode("utf-8", "replace")
                    break
            time.sleep(3 * (attempt + 1))
    if text is None:
        raise RuntimeError(f"{url}: {err}")
    f.write_text(text, encoding="utf-8")
    time.sleep(0.5)
    return follow_redirect(url, text, kind, refresh)


def follow_redirect(url: str, text: str, kind: str, refresh: bool) -> str:
    """Static-site redirect pages (spdx v2.3 -> v2.3.1) carry the real target in a meta refresh."""
    m = re.search(r'http-equiv="refresh"\s+content="\d+;\s*url=([^"]+)"', text, re.I)
    if m and len(text) < 3000:
        return fetch(urllib.parse.urljoin(url, m.group(1)), kind, refresh)
    return text


def tex_escape(s: str) -> str:
    s = html.unescape(s)
    s = re.sub(r"<[^>]+>", "", s)                       # Crossref titles may carry JATS markup
    for a, b in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"), ("_", r"\_")):
        s = s.replace(a, b)
    return s


PROPER = {"Java", "Python", "JavaScript", "Docker", "GitHub", "Maven", "Rust", "Debian", "Alpine", "Linux", "npm",
          "Syft", "Trivy", "Grype", "cdxgen", "CycloneDX", "SPDX", "SBOM", "SBOMs", "US", "EU", "OSS", "C/C++", "CNCF"}


def must_keep(word: str) -> bool:
    """Words whose capitals the journal's sentence-case style must not change: acronyms (SBOM, IEEE, ECMA-424),
    mixed-case names (CycloneDX, SBOMproof, GitHub) and listed proper nouns. A hyphenated Title-Case word
    ("In-Detail", "System-Level") is ordinary text and is left to the style."""
    core = re.sub(r"^[^\w/+]+|[^\w/+]+$", "", word)
    if not core:
        return False
    if core in PROPER or core.rstrip("s") in PROPER:
        return True
    parts = re.split(r"-", core)
    if all(re.fullmatch(r"[A-Z][a-z]*|\d+[a-z]*", p) for p in parts):     # Title-Case word(s) or numbers
        return False
    return bool(re.search(r"[A-Z].*[A-Z]|[a-z][A-Z]", core))           # acronym or camel/mixed case


def protect(title: str) -> str:
    return " ".join("{" + w + "}" if must_keep(w) else w for w in title.split())


def from_crossref(e: dict, refresh: bool) -> tuple[dict, str]:
    m = json.loads(fetch(f"https://api.crossref.org/works/{urllib.parse.quote(e['doi'])}", "json", refresh))["message"]
    ctype = m.get("type")
    # a chapter of a proceedings volume (e.g. Springer LNCS) is cited like a conference paper
    entry = ("article" if ctype == "journal-article" else "inproceedings" if ctype in ("proceedings-article", "book-chapter")
             else "misc")
    authors = " and ".join(f"{a.get('family', '')}, {a.get('given', '')}".strip(", ") if a.get("family") else a.get("name", "")
                           for a in m.get("author", []))
    date = (m.get("published-print") or m.get("published") or m.get("issued") or {}).get("date-parts", [[None]])[0]
    years = {(m.get(k) or {}).get("date-parts", [[None]])[0][0] for k in ("published-print", "published-online")} - {None}
    if len(years) > 1 and not e.get("year"):
        raise RuntimeError(f"Crossref print/online years disagree {sorted(years)}: set `year` in sources.yaml after checking")
    f = {"author": authors, "title": protect(tex_escape(m["title"][0])), "year": str(e.get("year") or date[0]),
         "doi": m["DOI"], "note": f"doi: {m['DOI']}"}
    venue = tex_escape((m.get("container-title") or [""])[0])
    if ctype == "book-chapter":
        # Crossref lists the book series first (e.g. "Lecture Notes in Computer Science"), then the volume title
        series = {"Lecture Notes in Computer Science"}
        titles = m.get("container-title") or []
        volume_title = [t for t in titles if t not in series]
        venue = tex_escape(volume_title[-1] if volume_title else (titles or [""])[0])
        if any(t in series for t in titles):
            f["series"] = "LNCS"
    if entry == "article":
        f["journal"] = venue
    elif entry == "inproceedings":
        f["booktitle"] = venue
        if m.get("publisher"):
            f["publisher"] = tex_escape(m["publisher"])
    for src, dst in (("volume", "volume"), ("issue", "number"), ("page", "pages")):
        if m.get(src):
            f[dst] = m[src].replace("-", "--")
    if not m.get("page") and m.get("article-number"):
        f["pages"] = m["article-number"]
    if e.get("pages"):                                   # checked override (see the comment in sources.yaml)
        f["pages"] = e["pages"]
    return {"type": entry, "fields": f}, m["title"][0]


PARTICLES = {"di", "de", "da", "del", "della", "van", "von", "der", "den", "du", "dos", "le", "la", "ten", "ter"}


def bib_name(full: str, surnames: list[str]) -> str:
    """'Mario Di Francesco' -> 'Di Francesco, Mario'; explicit compound surnames from sources.yaml win."""
    for sn in surnames:
        if full.endswith(" " + sn):
            return f"{sn}, {full[: -len(sn) - 1]}"
    toks = full.split()
    if len(toks) == 1:
        return full
    i = len(toks) - 1
    while i > 1 and toks[i - 1].lower() in PARTICLES:
        i -= 1
    return f"{' '.join(toks[i:])}, {' '.join(toks[:i])}"


def from_arxiv(e: dict, refresh: bool) -> tuple[dict, str]:
    xml = fetch(f"https://export.arxiv.org/api/query?id_list={e['arxiv']}", "xml", refresh)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    ent = ET.fromstring(xml).find("a:entry", ns)
    title = " ".join(ent.find("a:title", ns).text.split())
    names = [a.find("a:name", ns).text for a in ent.findall("a:author", ns)]
    authors = " and ".join(bib_name(n, e.get("surnames", [])) for n in names)
    year = ent.find("a:published", ns).text[:4]
    f = {"author": authors, "title": protect(tex_escape(title)), "year": str(e.get("year") or year),
         "howpublished": f"arXiv preprint arXiv:{e['arxiv']}", "doi": f"10.48550/arXiv.{e['arxiv']}"}
    return {"type": "misc", "fields": f}, title


def from_manual(e: dict, refresh: bool) -> tuple[dict, str]:
    if e.get("verified_by") == "search":
        if not e.get("evidence"):
            raise RuntimeError(f"{e['key']}: verified_by search needs an evidence note")
        return manual_record(e), e["title"]
    page = fetch(e["url"], "html", refresh)
    text = norm(re.sub(r"<[^>]+>", " ", page))
    words = [w for w in norm(e["title"]).split() if w not in STOP and len(w) > 2 and not w.isdigit()]
    missing = [w for w in words if w not in text]
    people = [p.split(",")[0].strip() for p in e.get("author", "").split(" and ") if not e.get("author", "").startswith("{")]
    missing += [f"author:{p}" for p in people if norm(p) not in text]
    if len(missing) > max(1, len(words) // 5):
        raise RuntimeError(f"{e['key']}: page {e['url']} lacks {missing[:8]}")
    return manual_record(e), e["title"]


def manual_record(e: dict) -> dict:
    f = {k: str(v) for k, v in e.items()
         if k in ("author", "booktitle", "journal", "institution", "volume", "number", "pages", "howpublished", "year", "doi", "url")}
    # standards, laws, reports and software are titled by their owners: keep that capitalisation exactly
    f["title"] = "{" + tex_escape(e["title"]) + "}" if e["manual"] == "misc" else protect(tex_escape(e["title"]))
    if e["manual"] in ("misc", "techreport") and "checked" in e:
        y, mth, d = e["checked"][:10].split("-")
        f["note"] = f"Accessed: {IEEE_MONTHS[int(mth) - 1]} {int(d)}, {y}"
    return {"type": e["manual"], "fields": {k: v for k, v in f.items() if v}}


def title_ok(got: str, want: str, mode: str) -> bool:
    g, w = norm(got), norm(want)
    return g == w or (mode == "prefix" and g.startswith(w))


def bibtex(key: str, rec: dict) -> str:
    if rec["fields"].get("author"):                      # one spelling per person: O’Donoghue == O'Donoghue
        rec["fields"]["author"] = rec["fields"]["author"].replace("’", "'")
    order = ["author", "title", "journal", "booktitle", "series", "publisher", "institution", "howpublished", "volume", "number", "pages",
             "year", "eprint", "archiveprefix", "doi", "url", "note"]
    fields = dict(rec["fields"])
    if PAPER_NAME == "jss" and fields.get("note"):
        # elsarticle-harv prints the doi field itself: a "doi: ..." note would repeat it; dates in day-month-year form
        if fields["note"].startswith("doi: "):
            del fields["note"]
        else:
            m = re.fullmatch(r"Accessed: (\S+) (\d+), (\d{4})", fields["note"])
            if m:
                mon, d, y = m.groups()
                fields["note"] = f"Accessed {d} {MONTHS[IEEE_MONTHS.index(mon)]} {y}"
    body =",\n".join(f"  {k} = {{{fields[k]}}}" for k in order if fields.get(k))
    return f"@{rec['type']}{{{key},\n{body}\n}}\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-fetch every record instead of using the cache")
    a = ap.parse_args()
    entries = yaml.safe_load(SRC.read_text(encoding="utf-8"))
    keys = [e["key"] for e in entries]
    assert len(keys) == len(set(keys)), "duplicate keys in sources.yaml"
    out, rows, failures = [], [], []
    for e in entries:
        # a manual entry may carry a DOI that Crossref does not serve (DataCite, e.g. institutional reports)
        kind = "manual" if "manual" in e else "doi" if "doi" in e else "arxiv" if "arxiv" in e else "manual"
        try:
            rec, got = {"doi": from_crossref, "arxiv": from_arxiv, "manual": from_manual}[kind](e, a.refresh)
            ok = title_ok(got, e["title"], e.get("title_match", "exact"))
            if not ok:
                raise RuntimeError(f"title mismatch: fetched {got!r}")
            out.append(bibtex(e["key"], rec))
            how = "ok (web search: " + e["evidence"] + ")" if e.get("verified_by") == "search" else "ok"
            rows.append({"key": e["key"], "source": kind, "id": e.get("doi") or e.get("arxiv") or e.get("url"),
                         "fetched_title": html.unescape(re.sub(r"<[^>]+>", "", got)), "status": how})
        except Exception as ex:   # noqa: BLE001
            failures.append(f"{e['key']}: {ex}")
            rows.append({"key": e["key"], "source": kind, "id": e.get("doi") or e.get("arxiv") or e.get("url"),
                         "fetched_title": "", "status": f"FAILED: {str(ex)[:200]}"})
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    if failures:
        for f in failures:
            log(f"FAILED {f}")
        log(f"{len(entries) - len(failures)}/{len(entries)} entries verified; references.bib NOT written")
        return 1
    OUT.write_text(f"% Generated by scripts/build_bib.py from {SRC.relative_to(ROOT).as_posix()} -- do not edit by hand.\n\n"
                   + "\n".join(out), encoding="utf-8")
    log(f"{len(entries)}/{len(entries)} entries verified; wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
