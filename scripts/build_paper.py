"""Compile the paper in the pinned TeX Live container and fail on anything a reviewer would notice.

  python scripts/build_paper.py             paper/main.tex -> paper/main.pdf
  python scripts/build_paper.py --bibtest   typeset EVERY entry of paper/references.bib (\\nocite{*}) in the
                                            journal's reference style, to prove each one renders

Fails (exit 1) on: LaTeX errors, undefined citations or references, missing files, BibTeX errors or warnings.
Reports the number of overfull boxes (layout problems to fix before submission).
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess

from common import ROOT, WORK, log, plain

PAPER = ROOT / "paper"


def texlive_image() -> str:
    for line in (ROOT / "tools" / "versions.lock").read_text(encoding="utf-8").splitlines():
        if line.startswith("TEXLIVE_IMAGE="):
            return line.split("=", 1)[1].split()[0]
    raise SystemExit("TEXLIVE_IMAGE missing from tools/versions.lock")


def compile_dir(d, main: str) -> int:
    stem = main.removesuffix(".tex")
    for ext in (".aux", ".bbl", ".blg", ".fdb_latexmk", ".fls", ".log", ".out"):
        # always a clean build: a stale .bbl (e.g. an empty one) halts the first pass before BibTeX can refresh it
        (d / f"{stem}{ext}").unlink(missing_ok=True)
    cmd = ["docker", "run", "--rm", "-v", f"{plain(d)}:/w", "-w", "/w", texlive_image(),
           "latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", main]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    logf, blgf = d / f"{stem}.log", d / f"{stem}.blg"
    tex_log = logf.read_text(encoding="utf-8", errors="replace") if logf.exists() else p.stdout + p.stderr
    blg = blgf.read_text(encoding="utf-8", errors="replace") if blgf.exists() else ""
    problems = []
    problems += re.findall(r"^\S+:\d+: .*$", tex_log, re.M)                         # -file-line-error errors
    problems += re.findall(r"(?:Citation|Reference) `[^']+' (?:on page \d+ )?undefined[^\n]*", tex_log)
    problems += re.findall(r"LaTeX Warning: File `[^']+' not found[^\n]*", tex_log)
    problems += [l for l in blg.splitlines() if l.startswith(("Warning--", "I couldn't", "Repeated entry"))
                 or "error message" in l]
    sources = " ".join(f.read_text(encoding="utf-8", errors="replace") for f in d.rglob("*.tex"))
    if "I found no \\citation commands" in blg and not re.search(r"\\(no)?cite[tp]?\*?\{", sources):
        # a draft that cites nothing yet (skeleton): BibTeX's only complaint, accepted until the first \cite exists
        problems = [x for x in problems if "error message" not in x]
    overfull = len(re.findall(r"^Overfull \\hbox", tex_log, re.M))
    pages = re.search(r"Output written on \S+ \((\d+) pages?", tex_log)
    if p.returncode != 0 and not problems:
        problems.append(f"latexmk exit {p.returncode}: {(p.stdout + p.stderr)[-600:]}")
    log(f"{main}: {pages.group(1) if pages else '?'} pages, {overfull} overfull boxes, {len(problems)} problems")
    for x in dict.fromkeys(problems):
        log(f"  {x}")
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bibtest", action="store_true")
    a = ap.parse_args()
    if a.bibtest:
        d = WORK / "tmp" / "bibtest"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        for f in ("IEEEtran.cls", "IEEEtran.bst", "references.bib"):
            shutil.copy2(PAPER / f, d / f)
        (d / "bibtest.tex").write_text(
            "\\documentclass[journal]{IEEEtran}\n\\usepackage{cite,amsmath,xurl}\n\\begin{document}\n"
            "\\title{Reference rendering test}\n"
            "\\maketitle\nEvery entry: \\nocite{*}\n\\bibliographystyle{IEEEtran}\n\\bibliography{references}\n"
            "\\end{document}\n", encoding="utf-8")
        rc = compile_dir(d, "bibtest.tex")
        if rc == 0:
            n = len(re.findall(r"\\bibitem", (d / "bibtest.bbl").read_text(encoding="utf-8")))
            log(f"{n} references typeset -> {plain(d / 'bibtest.pdf')}")
        return rc
    return compile_dir(PAPER, "main.tex")


if __name__ == "__main__":
    raise SystemExit(main())
