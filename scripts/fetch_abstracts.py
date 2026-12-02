"""Fetch the abstract of every cited paper, for two checks on the paper's text:
  1. claims about prior work are compared against what the authors themselves wrote;
  2. the originality check (scripts/check_originality.py) compares our sentences with these texts.

Sources: arXiv API (preprints), Semantic Scholar Graph API by DOI (published papers). Cached in work/cache/abstracts/.
Standards, reports and software are not fetched (they are cited for definitions, not findings).

Usage: python scripts/fetch_abstracts.py
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import yaml

from common import PAPER_DIR, ROOT, WORK, log

OUT = WORK / "cache" / "abstracts"
UA = {"User-Agent": "p16-sbom-study (abstract check)"}


def get(url: str) -> bytes:
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            err = e
            if e.code == 404:
                break
            time.sleep(5 * (attempt + 1))
        except Exception as e:   # noqa: BLE001 - retried, then reported
            err = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"{url}: {err}")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    entries = yaml.safe_load((PAPER_DIR / "bib" / "sources.yaml").read_text(encoding="utf-8"))
    got = missing = 0
    for e in entries:
        f = OUT / f"{e['key']}.json"
        if f.exists() or not ("doi" in e or "arxiv" in e):
            got += f.exists()
            continue
        if "arxiv" in e:
            xml = get(f"https://export.arxiv.org/api/query?id_list={e['arxiv']}")
            ent = ET.fromstring(xml).find("{http://www.w3.org/2005/Atom}entry")
            title = " ".join(ent.find("{http://www.w3.org/2005/Atom}title").text.split())
            abstract = " ".join(ent.find("{http://www.w3.org/2005/Atom}summary").text.split())
            src = "arXiv API"
        else:
            try:
                d = json.loads(get("https://api.semanticscholar.org/graph/v1/paper/DOI:" + urllib.parse.quote(e["doi"])
                                   + "?fields=title,abstract"))
            except RuntimeError as ex:
                log(f"lookup failed for {e['key']}: {str(ex)[-60:]}")
                d = {}
            title, abstract, src = d.get("title"), d.get("abstract"), "Semantic Scholar"
            time.sleep(3)
        if not abstract:
            missing += 1
            log(f"no abstract available: {e['key']}")
            continue
        f.write_text(json.dumps({"key": e["key"], "title": title, "abstract": abstract, "source": src}, indent=1),
                     encoding="utf-8")
        got += 1
    log(f"abstracts cached: {got}; unavailable: {missing}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
