"""Agreement between the two raters of the ground-truth audit (Cohen's kappa).

  python scripts/audit_agreement.py     -> results/tables/gt_audit_agreement.json

Input:
  results/tables/gt_audit_components.csv, gt_audit_matches.csv   the audited items (scripts/audit_gt.py)
  results/tables/gt_audit_review.csv          first rater: verdict and note for every item that needed a judgment
  results/tables/gt_audit_second_rater.csv    second rater: label, reason and confidence for the same items, decided
                                              independently from a blind sheet (evidence only, no first verdicts)
  results/tables/gt_audit_disagreements.csv   how each disagreement was settled

The first rater confirmed every judgment item, so a correct/incorrect scale would be degenerate (kappa undefined).
Both raters are therefore compared on what each item is, using the labels of the second rater's guide:
  C / X   ground-truth record correct / wrong
  E       same software, identical identity and version
  N       same software, naming differs, versions agree        V   same software, version differs or missing
  P       different software (wrong pairing)
  F       tool component that is not a separately installed package, or whose identity is wrong
  G       real installed component missing from the ground truth
A confirmed first verdict maps to the label of the matcher's class (alias-noversion is a renamed component whose
version is missing or not comparable; it maps to N).
"""
from __future__ import annotations

import json
from collections import Counter

import pandas as pd

from common import RESULTS_DIR, log

T = RESULTS_DIR / "tables"
CLASS_LABEL = {"exact": "E", "alias": "N", "namespace-diff": "N", "eco-diff": "N", "alias-noversion": "N",
               "version-mismatch": "V", "unmatched": "F"}
LABELS = set("CXENVPFG")


def cohen_kappa(a: list[str], b: list[str]) -> tuple[float, float, float]:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return (po - pe) / (1 - pe), po, pe


def main() -> int:
    review = pd.read_csv(T / "gt_audit_review.csv").set_index("id")
    comps = pd.read_csv(T / "gt_audit_components.csv").set_index("id")
    matches = pd.read_csv(T / "gt_audit_matches.csv").set_index("id")
    second = pd.read_csv(T / "gt_audit_second_rater.csv", dtype=str).fillna("").set_index("id")
    settled = pd.read_csv(T / "gt_audit_disagreements.csv", dtype=str).fillna("").set_index("id")

    items = sorted(review.index)
    assert sorted(second.index) == items, "second rater must rate exactly the judgment items"
    assert set(second.label) <= LABELS and (second.label != "").all(), "every item needs a valid label"
    assert set(review.verdict) == {"correct"}, "first-rater verdicts other than 'correct' need their own label mapping"

    first = {}
    for i in items:
        first[i] = "C" if i in comps.index else CLASS_LABEL[matches.loc[i, "class"]]
    a = [first[i] for i in items]
    b = [second.loc[i, "label"] for i in items]
    kappa, po, pe = cohen_kappa(a, b)
    dis = [i for i in items if first[i] != second.loc[i, "label"]]

    assert sorted(settled.index) == dis, "gt_audit_disagreements.csv must list exactly the disagreements"
    for i in dis:
        assert settled.loc[i, "first"] == first[i] and settled.loc[i, "second"] == second.loc[i, "label"], i
    changed = [i for i in dis if settled.loc[i, "final_verdict"] != review.loc[i, "verdict"]]

    out = {"items": len(items), "records": sum(i in comps.index for i in items),
           "matches": sum(i in matches.index for i in items),
           "agree": len(items) - len(dis), "disagree": len(dis), "observed_agreement": po, "expected_agreement": pe,
           "kappa": kappa, "first_labels": dict(Counter(a)), "second_labels": dict(Counter(b)),
           "second_unsure": int((second.confidence == "unsure").sum()),
           "disagreements": {i: {"first": first[i], "second": second.loc[i, "label"],
                                 "final_verdict": settled.loc[i, "final_verdict"], "how": settled.loc[i, "how"]}
                             for i in dis},
           "verdicts_changed": changed}
    (T / "gt_audit_agreement.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    log(f"audit agreement: {out['agree']}/{out['items']} items, kappa {kappa:.3f} (po {po:.3f}, pe {pe:.3f}); "
        f"{len(dis)} disagreements, {len(changed)} verdicts changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
