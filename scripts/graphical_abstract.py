"""Graphical abstract for the JSS submission (paper-jss/figures/graphical_abstract.{png,pdf}).

Every number shown is read from paper-jss/generated/numbers.tex, the same ledger the paper prints, so the graphic
cannot disagree with the text. Journal limits: at least 1328 px wide, landscape, readable at 13 cm.

Usage: P16_PAPER=jss python scripts/graphical_abstract.py
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt                                            # noqa: E402
from matplotlib.patches import FancyBboxPatch                              # noqa: E402

from check_submission import macros                                        # noqa: E402
from common import ROOT, log                                               # noqa: E402

OUT = ROOT / "paper-jss" / "figures"
COLOR = {"Syft": "#2a78d6", "Trivy": "#eb6834", "cdxgen": "#1baf7a"}       # as in scripts/figures.py
NEUTRAL, INK, INK2, GRID = "#6b6a66", "#0b0b0b", "#52514e", "#e4e3df"


def val(m: dict[str, str], name: str) -> float:
    return float(m[name].replace("{,}", ""))


def main() -> int:
    m = macros()
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 12, "pdf.fonttype": 42,
                         "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})
    fig = plt.figure(figsize=(16, 6.4), dpi=110)
    fig.patch.set_facecolor("white")

    # --- panel 1: what was done
    ax = fig.add_axes([0.01, 0.06, 0.30, 0.80]); ax.axis("off"); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    fig.text(0.012, 0.90, "Ground-truth study of\nthree SBOM generators", fontsize=17, color=INK, fontweight="bold",
             va="bottom")
    boxes = [
        (0.80, f"{m['NTargets']} controlled targets ({m['NImages']} images)\n+ {m['NSampleImages']} Docker Hub official images"),
        (0.52, "Syft  ·  Trivy  ·  cdxgen\nSBOMs (CycloneDX, SPDX)"),
        (0.24, f"matched against a validated inventory\n({m['NGtPrimaryImages'].replace('{,}', ',')} image components)"),
    ]
    for y, text in boxes:
        ax.add_patch(FancyBboxPatch((0.03, y - 0.10), 0.94, 0.20, boxstyle="round,pad=0.01,rounding_size=0.03",
                                    fc="#f4f3f0", ec=GRID, lw=1.2))
        ax.text(0.5, y, text, ha="center", va="center", fontsize=13.5, color=INK, linespacing=1.4)
    for y in (0.66, 0.38):
        ax.annotate("", xy=(0.5, y - 0.03), xytext=(0.5, y + 0.03),
                    arrowprops=dict(arrowstyle="-|>", color=INK2, lw=1.6))
    ax.text(0.03, 0.03, "Silent failures: pnpm hard links, registry throttling,\n"
            f"failed Gradle build with exit code {m['EvGSOneCdxgenExit']}",
            fontsize=12, color=INK2, va="bottom")

    # --- panel 2: cross-vendor loss of OS findings
    ax = fig.add_axes([0.415, 0.14, 0.26, 0.66])
    pairs = [("Grype", "Syft"), ("Grype", "Trivy"), ("Grype", "cdxgen"), ("Trivy", "Trivy"), ("Trivy", "Syft"), ("Trivy", "cdxgen")]
    ys = [5.6, 4.6, 3.6, 2.0, 1.0, 0.0]
    for y, (sc, gen) in zip(ys, pairs):
        key = f"FindRecOS{sc}{gen.capitalize() if gen != 'cdxgen' else 'Cdxgen'}"
        v = val(m, key)
        ax.barh(y, v, height=0.72, color=COLOR[gen], edgecolor="white", linewidth=2)
        same = (sc, gen) in (("Grype", "Syft"), ("Trivy", "Trivy"))
        ax.text(max(v, 0) + 0.02, y, f"{m[key]}" + ("  same vendor" if same else ""), va="center", fontsize=12.5, color=INK)
        ax.text(-0.02, y, f"{sc} on {gen}", va="center", ha="right", fontsize=12.5, color=INK)
    ax.set_xlim(0, 1.45); ax.set_ylim(-0.6, 6.2); ax.set_yticks([]); ax.set_xticks([0, 0.5, 1.0])
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.set_xlabel("share of OS vulnerability findings kept", fontsize=12)
    fig.text(0.315, 0.90, "Scanner on another vendor's SBOM\nloses most OS findings", fontsize=17, color=INK,
             fontweight="bold", va="bottom")

    # --- panel 3: no single best tool; merging helps
    ax = fig.add_axes([0.80, 0.14, 0.18, 0.66])
    bars = [("Syft", val(m, "RecImgSyft"), m["RecImgSyft"]), ("Trivy", val(m, "RecImgTrivy"), m["RecImgTrivy"]),
            ("cdxgen", val(m, "RecImgCdxgen"), m["RecImgCdxgen"]),
            ("Syft +\ncdxgen", val(m, "RecUnionSyftCdxgenImg"), m["RecUnionSyftCdxgenImg"])]
    for i, (name, v, label) in enumerate(bars):
        ax.bar(i, v, width=0.72, color=COLOR.get(name, NEUTRAL), edgecolor="white", linewidth=2)
        ax.text(i, v + 0.015, label, ha="center", va="bottom", fontsize=12.5, color=INK)
    ax.set_xticks(range(4)); ax.set_xticklabels([b[0] for b in bars], fontsize=12.5, color=INK)
    ax.set_ylim(0, 1.1); ax.set_yticks([0, 0.5, 1.0])
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_ylabel("image recall (pooled)", fontsize=12)
    fig.text(0.725, 0.90, "No tool is best;\nmerging two raises recall", fontsize=17, color=INK, fontweight="bold",
             va="bottom")

    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "graphical_abstract.png", dpi=110, facecolor="white")
    fig.savefig(OUT / "graphical_abstract.pdf", facecolor="white")
    plt.close(fig)
    log(f"wrote {OUT / 'graphical_abstract.png'} and .pdf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
