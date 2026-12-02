"""Package the paper for Overleaf and prove the package compiles on its own.

  dist/p16-paper-overleaf.zip contains exactly what LaTeX needs, with main.tex at the top level:
    main.tex, sections/*.tex, generated/numbers.tex and generated/tab_*.tex, figures/*.pdf,
    references.bib, IEEEtran.cls, IEEEtran.bst
  Not included: build outputs, the review ledgers (numbers.csv, numbers_review.md, bib_check.csv), PNG previews.

The zip is then unpacked into a fresh directory and compiled there with the same checks as build_paper.py
(pinned TeX Live, no errors, no undefined citations or references, no missing files, no BibTeX warnings).
On Overleaf: New Project > Upload Project > select the zip; the compiler is pdfLaTeX, main document main.tex.

Usage: python scripts/make_overleaf.py   (P16_PAPER=jss: paper-jss/ -> dist/p16-paper-jss-overleaf.zip,
       with elsarticle.cls and elsarticle-harv.bst instead of the IEEE files)
"""
from __future__ import annotations

import re
import shutil
import zipfile

from build_paper import compile_dir
from common import PAPER_DIR, PAPER_NAME, ROOT, WORK, log, plain

PAPER = PAPER_DIR
ZIP = ROOT / "dist" / ("p16-paper-jss-overleaf.zip" if PAPER_NAME == "jss" else "p16-paper-overleaf.zip")
CLASS_FILES = ("elsarticle.cls", "elsarticle-harv.bst") if PAPER_NAME == "jss" else ("IEEEtran.cls", "IEEEtran.bst")


def members() -> list:
    files = [PAPER / f for f in ("main.tex", "references.bib", *CLASS_FILES)]
    files += sorted((PAPER / "sections").glob("*.tex"))
    files += [PAPER / "generated" / "numbers.tex"] + sorted((PAPER / "generated").glob("tab_*.tex"))
    used = set()            # only the figures the text includes (the others stay in the repository)
    for f in (PAPER / "sections").glob("*.tex"):
        text = re.sub(r"(?<!\\)%.*", "", f.read_text(encoding="utf-8"))
        used |= {m.group(2) for m in re.finditer(r"\\includegraphics(\[[^\]]*\])?\{([^}]+)\}", text)}
    files += [PAPER / "figures" / (u if u.endswith(".pdf") else u + ".pdf") for u in sorted(used)]
    missing = [f for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"missing: {[plain(f) for f in missing]}")
    return files


def check_inputs(files) -> list[str]:
    """Every \\input and \\includegraphics in the sources must resolve to a file in the package."""
    have = {f.relative_to(PAPER).as_posix() for f in files}
    bad = []
    for f in files:
        if f.suffix != ".tex":
            continue
        text = re.sub(r"(?<!\\)%.*", "", f.read_text(encoding="utf-8"))
        for m in re.finditer(r"\\input\{([^}]+)\}", text):
            name = m.group(1) if m.group(1).endswith(".tex") else m.group(1) + ".tex"
            if name not in have:
                bad.append(f"{f.name}: \\input{{{m.group(1)}}} not in package")
        for m in re.finditer(r"\\includegraphics(\[[^\]]*\])?\{([^}]+)\}", text):
            name = m.group(2) if "." in m.group(2).rsplit("/", 1)[-1] else m.group(2) + ".pdf"
            if f"figures/{name}" not in have and name not in have:
                bad.append(f"{f.name}: figure {m.group(2)} not in package")
    return bad


def main() -> int:
    files = members()
    bad = check_inputs(files)
    for b in bad:
        log(f"  {b}")
    if bad:
        return 1
    ZIP.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.relative_to(PAPER).as_posix())
    log(f"{len(files)} files -> {plain(ZIP)} ({ZIP.stat().st_size // 1024} KiB)")

    test = WORK / "tmp" / "overleaf-test"
    shutil.rmtree(test, ignore_errors=True)
    test.mkdir(parents=True)
    with zipfile.ZipFile(ZIP) as z:
        z.extractall(test)
    rc = compile_dir(test, "main.tex")
    log("package compiles stand-alone" if rc == 0 else "package FAILED to compile stand-alone")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
