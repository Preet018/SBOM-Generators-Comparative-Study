# Second-rater guide: ground-truth audit (91 items)

You are the **independent second rater** for the audit in Section 4.3 of the paper. The paper
checks three SBOM generators (Syft, Trivy, cdxgen) against a *ground truth* (GT): the list of
components that are really inside each container image. An audit re-checked a random sample of
GT records and of the matcher's decisions. 91 of them needed a human judgment. You judge the
same 91 items **without seeing the first rater's verdicts**, and we then measure how often you
agree (Cohen's kappa).

Time needed: about 2 to 3 hours. Many rows repeat the same situation.

## Rules for independence

1. Do **not** open `results/tables/gt_audit_review.csv` or `results/tables/gt_audit_matches.csv`,
   and do not read Section 4.3's audit details or the replication package notes before you finish.
2. Do not discuss items with anyone until you have returned the sheet.
3. Decide from the evidence in the sheet. You may look things up yourself (for example on
   Maven Central, PyPI or npm), but write down what you used in REASON.

## The sheet: `rating_sheet_second_rater.csv`

Open it in Excel (it is UTF-8). One row per item. The columns:

| Column | Meaning |
|---|---|
| `id` | Item number (A = ground-truth record, B = tool component) |
| `item_type` | `GT record`, `tool component, paired with a GT record`, or `tool component, no GT partner` |
| `tool`, `target` | Which generator reported it, and in which image (target) |
| `tool_name`, `tool_version`, `tool_purl` | What the tool reported. A purl is a package identity such as `pkg:maven/group/artifact@version` or `pkg:pypi/name@version` |
| `tool_location` | Where in the image the tool found it, taken from the tool's own SBOM (file paths, which cataloger found it, how it was identified) |
| `gt_name`, `gt_version`, `gt_purl` | The ground-truth component the matcher paired it with (empty if there is none) |
| `gt_source`, `gt_files` | Where the ground truth took that record from (for example the installed `dist-info/METADATA`, `pom.properties`, the Go build info) and the file(s) |
| `gt_records_at_same_file` | For unpaired items: ground-truth records whose file is the same file the tool read (`none` if there are none) |
| `image_search` | For unpaired items without a file location: image files whose name contains the tool's name, and build files that mention it |
| `evidence` | For the two GT records: the facts from the build record and the binary |
| **`LABEL`** | **You fill in: one letter, see below** |
| **`REASON`** | **You fill in: one short line, why** |
| **`CONFIDENCE`** | **You fill in: `sure` or `unsure`** |

## How to decide: answer the questions in order

### A. Rows with `item_type` = `GT record` (2 rows)

Question: does the evidence show that this component is really in the image, with this name and
version?

- **C**: yes, the record is correct.
- **X**: no, the record is wrong (component absent, or wrong name or version).

### B. Rows with `item_type` = `tool component, paired with a GT record` (44 rows)

1. Are the tool's component and the GT component **the same software** (the same library or
   program), even if the group, the package type or the spelling of the name differs?
   - No: **P** (wrong pairing, they are different software).
2. Do the **versions agree**? Ignore pure formatting: a leading `v`, or a `+build` suffix such as
   `+2` (build number) when the release numbers are the same.
   - Yes, and the identity is written identically: **E** (exact).
   - Yes, but the identity is written differently (another group or namespace, another
     package type, or another name for the same software): **N** (naming differs).
   - No, or the tool gives no version: **V** (version differs).

### C. Rows with `item_type` = `tool component, no GT partner` (45 rows)

1. Is the tool's component a **separately installed package**: does it have its own package
   metadata (its own `package.json` at the top of a package, `dist-info`, `pom.properties`,
   a package-database entry) that a package manager would list?
   - No: **F** (false positive): the tool reported something that is only part of another
     package, or a file or name that is not an installed package.
2. Yes, it is a real package, but the **tool's identity is wrong**, so it cannot match any
   GT record (compare with `gt_records_at_same_file`, which shows what the GT recorded for
   the same file): **F**.
3. Yes, it is a real package, the tool's identity is right, and the GT has no record of it:
   **G** (the ground truth is missing a real component). This is a ground-truth error; please
   explain carefully in REASON.

## Labels at a glance

| Label | Meaning | Used for |
|---|---|---|
| C | GT record correct | A rows |
| X | GT record wrong | A rows |
| E | same software, identical identity and version | paired B rows |
| N | same software, naming differs, versions agree | paired B rows |
| V | same software, version differs or missing | paired B rows |
| P | different software (wrong pairing) | paired B rows |
| F | not a separately installed component, or tool identity wrong | unpaired B rows |
| G | real installed component missing from the GT | unpaired B rows |

## Practice first

Do the 6 rows in `practice_rows_with_answers.csv` first (two are real items that the automatic
rules already confirmed, four are invented examples). Cover the `ANSWER` column, rate them,
then compare. They are not part of the 91.

## When you are done

Save the file as `rating_sheet_second_rater_DONE.csv` (keep it as CSV) and send it back. Every
row needs a LABEL. If you are unsure, still choose the most likely label and write `unsure`.
