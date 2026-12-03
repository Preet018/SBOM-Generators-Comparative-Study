"""Check the JSS submission items against the journal's limits and write the plain-text files it asks for.

  highlights     3-5 bullets, each at most 85 characters including spaces (macros expanded)
  abstract       at most 250 words
  keywords       1-7
  vitae          at most 100 words per author
  graphical abs. PNG at least 1328 pixels wide, landscape
  placeholders   no "RESERVED" left (the Zenodo DOI must be filled in before submission)

Writes dist/jss/highlights.txt, dist/jss/vitae.txt and dist/jss/declarations.txt (text to paste into the
submission system; the declarations are taken from sections/09-backmatter.tex).
Exit code 1 if any check fails.

Usage: python scripts/check_submission.py
"""
from __future__ import annotations

import re
import shutil
import struct
import sys

from common import ROOT, log

JSS = ROOT / "paper-jss"
OUT = ROOT / "dist" / "jss"


def macros() -> dict[str, str]:
    text = (JSS / "generated" / "numbers.tex").read_text(encoding="utf-8")
    return {m.group(1): m.group(2) for m in re.finditer(r"\\newcommand\{\\(\w+)\}\{((?:[^{}]|\{,\})*)\}", text)}


def plain(tex: str, mac: dict[str, str]) -> str:
    s = re.sub(r"(?<!\\)%.*", "", tex)
    s = re.sub(r"\\(\w+)\{\}", lambda m: mac.get(m.group(1), m.group(0)), s)
    s = s.replace("{,}", ",")
    s = re.sub(r"\\(textbf|emph|texttt|textit|mbox)\{([^}]*)\}", r"\2", s)
    s = s.replace("\\&", "&").replace("---", "\u2014").replace("--", "\u2013").replace("~", " ").replace("\\%", "%")
    s = s.replace("\\noindent", "").replace("\\medskip", "")
    return " ".join(s.split())


def png_size(path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    return struct.unpack(">II", head[16:24])


def main() -> int:
    mac, bad = macros(), []
    OUT.mkdir(parents=True, exist_ok=True)

    # highlights
    hl = (JSS / "highlights.tex").read_text(encoding="utf-8")
    items = [plain(x, mac) for x in re.findall(r"\\item\s+(.+)", hl)]
    if not 3 <= len(items) <= 5:
        bad.append(f"highlights: {len(items)} bullets (3-5 required)")
    for it in items:
        if "\\" in it:
            bad.append(f"highlight has an unexpanded command: {it}")
        if len(it) > 85:
            bad.append(f"highlight has {len(it)} > 85 characters: {it}")
        log(f"  highlight ({len(it):2d} chars): {it}")
    (OUT / "highlights.txt").write_text("Highlights\n\n" + "\n".join(f"- {x}" for x in items) + "\n", encoding="utf-8")

    # abstract
    ab = (JSS / "sections" / "00-abstract.tex").read_text(encoding="utf-8")
    ab = re.sub(r"\\(begin|end)\{abstract\}", "", ab)
    n = len(plain(ab, mac).split())
    log(f"  abstract: {n} words")
    if n > 250:
        bad.append(f"abstract has {n} > 250 words")

    # keywords
    main_tex = (JSS / "main.tex").read_text(encoding="utf-8")
    kw = re.search(r"\\begin\{keyword\}(.*?)\\end\{keyword\}", main_tex, re.S).group(1)
    kws = [k.strip() for k in kw.split("\\sep")]
    log(f"  keywords: {len(kws)}")
    if not 1 <= len(kws) <= 7:
        bad.append(f"{len(kws)} keywords (1-7 allowed)")

    # vitae
    vt = (JSS / "sections" / "10-vitae.tex").read_text(encoding="utf-8")
    bios = re.findall(r"\\noindent\\textbf\{([^}]+)\}(.*?)(?=\\medskip|\Z)", vt, re.S)
    if len(bios) != 4:
        bad.append(f"{len(bios)} vitae (4 authors)")
    lines = []
    for name, body in bios:
        text = plain(name + body, mac)
        w = len(text.split())
        log(f"  vita {name}: {w} words")
        if w > 100:
            bad.append(f"vita of {name} has {w} > 100 words")
        lines.append(text)
    (OUT / "vitae.txt").write_text("\n\n".join(lines) + "\n", encoding="utf-8")

    # declarations, copied from the back matter so the submission form and the PDF say the same thing
    bm = (JSS / "sections" / "09-backmatter.tex").read_text(encoding="utf-8")
    bib = (JSS / "references.bib").read_text(encoding="utf-8")
    doi = re.search(r"@\w+\{p16dataset,.*?doi\s*=\s*\{([^}]+)\}", bib, re.S)
    if not doi:
        bad.append("p16dataset has no DOI in references.bib")
    bm = bm.replace("\\citep{p16dataset}", f"(https://doi.org/{doi.group(1) if doi else '?'})")
    bm = re.sub(r"\\url\{([^}]+)\}", r"\1", bm)
    parts = re.findall(r"\\section\*\{([^}]+)\}(.*?)(?=\\section\*|\Z)", bm, re.S)
    decl = []
    for title, body in parts:
        paras = [plain(p, mac) for p in re.split(r"\n\s*\n", body) if p.strip()]
        if title.startswith("CRediT"):    # one line per author
            paras = [plain(p, mac) for p in re.split(r"\n(?=\\textbf)", body.strip())]
        decl.append(title + "\n\n" + "\n".join(paras))
        if any("\\" in p or "{" in p for p in paras):
            bad.append(f"declaration '{title}' has unconverted LaTeX: {paras}")
    if len(parts) != 5:
        bad.append(f"{len(parts)} back-matter sections (expected 5: CRediT, competing interest, funding, data, AI)")
    (OUT / "declarations.txt").write_text("\n\n\n".join(decl) + "\n", encoding="utf-8")
    log(f"  declarations: {len(parts)} sections")

    # graphical abstract
    ga = JSS / "figures" / "graphical_abstract.png"
    if not ga.exists():
        bad.append("graphical abstract missing (python scripts/graphical_abstract.py)")
    else:
        w, h = png_size(ga)
        log(f"  graphical abstract: {w} x {h} px")
        if w < 1328 or w <= h:
            bad.append(f"graphical abstract is {w} x {h} px (at least 1328 wide, landscape)")

    # placeholders (the paper sources and the archive metadata at the repository root)
    for f in sorted(JSS.rglob("*")) + [ROOT / "CITATION.cff", ROOT / ".zenodo.json"]:
        if f.suffix in (".tex", ".bib", ".yaml", ".cff", ".json") and f.exists() \
                and "RESERVED" in f.read_text(encoding="utf-8", errors="replace"):
            bad.append(f"placeholder RESERVED in {f.relative_to(ROOT).as_posix()} (fill in the Zenodo DOI)")

    # gather the files uploaded to the submission system (built PDFs must be newer than their sources)
    for src, dst in (("main.pdf", "p16-paper-jss.pdf"), ("highlights.pdf", "highlights.pdf"),
                     ("cover_letter.pdf", "cover_letter.pdf"), ("figures/graphical_abstract.png", "graphical_abstract.png"),
                     ("figures/graphical_abstract.pdf", "graphical_abstract.pdf")):
        s = JSS / src
        if not s.exists():
            bad.append(f"{src} missing (build it first)")
            continue
        newest = max(f.stat().st_mtime for f in [*JSS.rglob("*.tex"), JSS / "references.bib"])
        if s.suffix == ".pdf" and "figures" not in src and s.stat().st_mtime < newest:
            bad.append(f"{src} is older than its sources (rebuild: P16_PAPER=jss python scripts/build_paper.py)")
        shutil.copy2(s, OUT / dst)

    for b in bad:
        log(f"FAIL {b}")
    log(f"submission: {'all checks pass' if not bad else f'{len(bad)} problems'}; wrote {OUT.relative_to(ROOT).as_posix()}/")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
