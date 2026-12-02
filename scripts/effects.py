"""Effect sizes with bootstrap confidence intervals, resampled by image (RQ1).

The image, not the component, is the unit: components of one image are not independent (they share a base image,
a build and a package manager), so component-level tests overstate significance. For every tool and every pair of
tools, on the images of the current study (main corpus or sample, P16_STUDY):

  per tool   pooled recall, mean per-image recall, pooled precision, each with a 95% percentile bootstrap CI
  per pair   difference in pooled recall and in mean per-image recall (A - B), each with a 95% CI;
             matched-pairs rank-biserial correlation of the per-image recalls (effect size, -1..1) with its CI;
             images where A is better / worse / equal

Bootstrap: 10,000 resamples of images with replacement, fixed seed 16; pooled values are recomputed from the
resampled images' counts (cluster bootstrap). Scoreable images only (at least one primary GT component).

Output: <results>/tables/rq1_effects.csv
Usage:  python scripts/effects.py        (P16_STUDY=sample for the in-the-wild sample)
"""
from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd

from common import RESULTS_DIR, STUDY, log

TOOLS = ["syft", "trivy", "cdxgen"]
B, SEED = 10_000, 16
IMAGE_STAGES = {"S3", "P"}


def rank_biserial(d: np.ndarray) -> float:
    """Matched-pairs rank-biserial correlation of paired differences (zeros dropped, average ranks for ties)."""
    d = d[d != 0]
    if d.size == 0:
        return 0.0
    ranks = pd.Series(np.abs(d)).rank().to_numpy()
    return float((ranks[d > 0].sum() - ranks[d < 0].sum()) / ranks.sum())


def ci(values: np.ndarray) -> tuple[float, float]:
    lo, hi = np.percentile(values, [2.5, 97.5])
    return float(lo), float(hi)


def main() -> int:
    m = pd.read_csv(RESULTS_DIR / "metrics.csv")
    m = m[(m.config == "default") & (m.rep == 1) & (m.format == "cyclonedx") & (m.layer == "all")
          & m.stage.isin(IMAGE_STAGES)]
    m = m[m.gt_primary > 0]
    piv = {col: m.pivot(index="target", columns="tool", values=col).reindex(columns=TOOLS)
           for col in ("gt_primary", "tp_gt_strict", "tool_identities", "tp_tool_strict")}
    # A tool run that failed on an image (no SBOM, e.g. Trivy's timeout) counts as finding nothing there, as in RQ5.
    images = sorted(piv["gt_primary"].dropna(how="all").index)
    n = len(images)
    gt_n = piv["gt_primary"].loc[images].max(axis=1).to_numpy(float)     # the same for every tool that ran
    hit = {t: piv["tp_gt_strict"].loc[images, t].fillna(0).to_numpy(float) for t in TOOLS}
    ids = {t: piv["tool_identities"].loc[images, t].fillna(0).to_numpy(float) for t in TOOLS}
    ok = {t: piv["tp_tool_strict"].loc[images, t].fillna(0).to_numpy(float) for t in TOOLS}
    rec = {t: hit[t] / gt_n for t in TOOLS}

    rng = np.random.default_rng(SEED)
    draws = rng.integers(0, n, size=(B, n))                                # one set of resamples for everything
    rows = []
    for t in TOOLS:
        pooled = hit[t].sum() / gt_n.sum()
        bs_pooled = hit[t][draws].sum(1) / gt_n[draws].sum(1)
        bs_mean = rec[t][draws].mean(1)
        prec = ok[t].sum() / ids[t].sum()
        bs_prec = ok[t][draws].sum(1) / np.maximum(ids[t][draws].sum(1), 1)
        for metric, est, bs in (("pooled_recall", pooled, bs_pooled), ("mean_image_recall", rec[t].mean(), bs_mean),
                                ("pooled_precision", prec, bs_prec)):
            lo, hi = ci(bs)
            rows.append({"study": STUDY, "kind": "tool", "a": t, "b": "", "metric": metric, "estimate": est,
                         "ci_low": lo, "ci_high": hi, "n_images": n})
    for a, b in combinations(TOOLS, 2):
        d = rec[a] - rec[b]
        pooled_diff = hit[a].sum() / gt_n.sum() - hit[b].sum() / gt_n.sum()
        bs_pooled = (hit[a][draws].sum(1) - hit[b][draws].sum(1)) / gt_n[draws].sum(1)
        bs_mean = d[draws].mean(1)
        bs_rb = np.array([rank_biserial(d[ix]) for ix in draws])
        for metric, est, bs in (("pooled_recall_diff", pooled_diff, bs_pooled), ("mean_image_recall_diff", d.mean(), bs_mean),
                                ("rank_biserial", rank_biserial(d), bs_rb)):
            lo, hi = ci(bs)
            rows.append({"study": STUDY, "kind": "pair", "a": a, "b": b, "metric": metric, "estimate": est,
                         "ci_low": lo, "ci_high": hi, "n_images": n,
                         "a_better": int((d > 0).sum()), "b_better": int((d < 0).sum()), "equal": int((d == 0).sum())})
    out = pd.DataFrame(rows)
    (RESULTS_DIR / "tables").mkdir(exist_ok=True)
    out.to_csv(RESULTS_DIR / "tables" / "rq1_effects.csv", index=False)
    log(f"{STUDY}: {n} images, {B} resamples -> {(RESULTS_DIR / 'tables' / 'rq1_effects.csv').as_posix()}")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(out.round(3).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
