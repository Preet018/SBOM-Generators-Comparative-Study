"""Originality check: find word sequences that the paper shares with the abstracts of the works it cites.

The abstracts are cached by scripts/fetch_abstracts.py (work/cache/abstracts/). The paper's sections are reduced to plain
words (LaTeX commands, citations and macros removed) and every run of N or more consecutive words that also occurs in
an abstract is reported with its source. Short shared phrases are normal ("software bill of materials", tool names);
a long shared run means a sentence was taken over and must be rewritten or quoted.

Usage: python scripts/check_originality.py [--n 6] [--fail-at 8]
  --n        shortest run reported (default 6 words)
  --fail-at  exit 1 if any shared run is this long or longer (default 8 words)
"""
from __future__ import annotations

import argparse
import json
import re

from common import PAPER_DIR, ROOT, WORK, log

ABS = WORK / "cache" / "abstracts"


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", text.lower())


def latex_to_text(s: str) -> str:
    s = re.sub(r"(?<!\\)%.*", " ", s)
    s = re.sub(r"\\(cite[tp]?|ref|label|input|includegraphics|url|bibliography\w*)\*?(\[[^\]]*\])?\{[^}]*\}", " ", s)
    s = re.sub(r"\\(begin|end)\{[^}]*\}(\{[^}]*\})?", " ", s)
    s = re.sub(r"\\[A-Za-z]+\*?", " ", s)          # commands and number macros (keep their text arguments)
    return re.sub(r"[{}~\\$&]", " ", s)


def shared_runs(a: list[str], b: list[str], n: int) -> list[tuple[int, int]]:
    """Maximal runs (start in a, length) of >= n consecutive words of a that also occur consecutively in b."""
    grams = {tuple(b[i:i + n]) for i in range(len(b) - n + 1)}
    bt = " " + " ".join(b) + " "
    runs, i = [], 0
    while i <= len(a) - n:
        if tuple(a[i:i + n]) in grams:
            j = i + n
            while j < len(a) and (" " + " ".join(a[i:j + 1]) + " ") in bt:
                j += 1
            runs.append((i, j - i))
            i = j
        else:
            i += 1
    return runs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=6)
    ap.add_argument("--fail-at", type=int, default=8)
    a = ap.parse_args()
    sources = {}
    for f in sorted(ABS.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        sources[d["key"]] = words((d.get("title") or "") + " . " + d["abstract"])
    if not sources:
        log("no cached abstracts: run scripts/fetch_abstracts.py first")
        return 1
    files = sorted((PAPER_DIR / "sections").glob("*.tex")) + [PAPER_DIR / "main.tex"]   # main.tex: abstract
    longest, hits = 0, 0
    for f in files:
        ws = words(latex_to_text(f.read_text(encoding="utf-8")))
        for key, src in sources.items():
            for start, length in shared_runs(ws, src, a.n):
                hits += 1
                longest = max(longest, length)
                flag = "  TOO LONG" if length >= a.fail_at else ""
                log(f"{f.name} ~ {key}: {length} words: \"{' '.join(ws[start:start + length])}\"{flag}")
    log(f"originality: {hits} shared runs of >= {a.n} words against {len(sources)} abstracts; longest {longest} words")
    return 1 if longest >= a.fail_at else 0


if __name__ == "__main__":
    raise SystemExit(main())
