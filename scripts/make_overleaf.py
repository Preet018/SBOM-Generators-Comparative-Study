"""Package the paper for Overleaf and prove the package compiles on its own.

  dist/p16-paper-overleaf.zip contains exactly what LaTeX needs, with main.tex at the top level:
    main.tex, sections/*.tex, generated/numbers.tex and generated/tab_*.tex, figures/*.pdf,
    references.bib, IEEEtran.cls, IEEEtran.bst
  Not included: build outputs, the review ledgers (numbers.csv, numbers_review.md, bib_check.csv), PNG previews.

The zip is then unpacked into a fresh directory and compiled there with the same checks as build_paper.py
(pinned TeX Live, no errors, no undefined citations or references, no missing files, no BibTeX warnings).
On Overleaf: New Project > Upload Project > select the zip; the compiler is pdfLaTeX, main document main.tex.

Usage: python scripts/make_overleaf.py   (P16_PAPER=jss: paper-jss/ -> dist/jss/p16-paper-jss-source.zip,
       with elsarticle.cls and elsarticle-harv.bst instead of the IEEE files, plus the compiled main.bbl,
       which must match what BibTeX produces in the stand-alone build)
"""
from __future__ import annotations

import re
import shutil
import zipfile

from build_paper import compile_dir
from common import PAPER_DIR, PAPER_NAME, ROOT, WORK, log, plain

PAPER = PAPER_DIR
ZIP = (ROOT / "dist" / "jss" / "p16-paper-jss-source.zip" if PAPER_NAME == "jss"   # with the other submission files
       else ROOT / "dist" / "p16-paper-overleaf.zip")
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
    if PAPER_NAME == "jss":
        files.append(PAPER / "main.bbl")   # Elsevier asks for the compiled bibliography with the LaTeX source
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
    shipped_bbl = (test / "main.bbl").read_bytes() if (test / "main.bbl").exists() else None
    rc = compile_dir(test, "main.tex")      # deletes the shipped main.bbl first and lets BibTeX rebuild it
    if rc == 0 and shipped_bbl is not None:
        if (test / "main.bbl").read_bytes().replace(b"\r\n", b"\n") != shipped_bbl.replace(b"\r\n", b"\n"):
            log("shipped main.bbl differs from the one BibTeX produces (rebuild the paper first)")
            rc = 1
        else:
            log("shipped main.bbl matches the stand-alone BibTeX run")
    log("package compiles stand-alone" if rc == 0 else "package FAILED to compile stand-alone")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
