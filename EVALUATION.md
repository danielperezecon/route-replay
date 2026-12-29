# Did the proposal introduce a mistake?

For repeated visits or decision-time captures, use [historical evaluation](HISTORY.md#evaluate-captured-attempts) instead. The snapshot command below assumes one decision per record.

Run from the project directory with Python 3.11+ and trusted fictional files. Nothing connects to a CRM or writes results back.

```sh
python3 -B compare.py evaluate examples/evaluation.json
python3 -B compare.py evaluate examples/evaluation.json --explain 4
```

The first command runs the existing [snapshot checks](SNAPSHOT.md) **and** compares the routes with two separate sets of evidence. The example uses the unchanged HubSpot company export. Both evidence files are fictional and manually specified, not predictions or measurements of an actual CRM.

- **Translation:** the baseline agrees with 8 of 8 simulated workflow decisions.
- **Business intent:** reviewers want Enterprise from 200 employees, with Portugal first. The old policy gets 6 of 8 right; the proposal gets 8 of 8 right.
- **Regressions:** records 4 and 5 improve, none gets worse. Record 4 explains the difference: the observed action was `TEAM:SMB`, the expected action is `TEAM:ENTERPRISE`.

`--explain N` selects a logical data record starting at 1 after the header, not a physical line or stable ID. It shows rule and destination aliases, comparison results and any blank field aliases. To locate a regression, run `check` on the same manifest and proposal with `--cases 100`, then use `evaluate --explain N` on those records and look for `business_outcome: regressed`. The sample can omit later changes. Never join evidence on these numbers: sorting the input can renumber records. Keep counts, output and aliases private; never put names, emails or CRM identifiers in aliases.

## Offline snapshot report

After `route-replay init trial` in a fresh directory, run `route-replay snapshot evaluate trial/evaluation.json --html review.html`. From the project root, try `python3 -B compare.py evaluate examples/evaluation.json --candidate examples/lower.json --html review.html` for a failure. Open the file directly in a browser with JavaScript enabled. No server or network is needed.

- The report shows one Python evaluation, including all failed checks and evidence gaps. **Passing is not deployment approval.** Expand **Configured checks and evidence** for limits and protections. Only records with reviews and two known routes contribute to the two scores.
- Filter the list or enter a record number and choose **Go** to jump across all records. Select a row with Enter or Space. Filters never rescore the run. The file contains every record but draws at most ten rows at once; size and loading cost grow with the export.
- Route numbers are aliases within this report only. Rule and protection numbers are positions within each policy or checks file. Use `--explain N` with the same inputs to recover private labels. Keep the report and JSON local: counts, limits, routes and record numbers may still be sensitive.
- Use a new path in an existing private folder that supports hard links. Exit 0, 1 or 3 writes a report and leaves JSON unchanged. Invalid input or a write error exits 2 with a diagnostic instead of JSON. Existing files, including inputs, are never replaced.

## Prepare a different decision without editing Python

1. In a private scratch directory, start with a working [version 1 snapshot run](SNAPSHOT.md#adapt-a-different-export-without-python). Scope it to one enrollment or entry context and one decision per stable record ID. Freeze the exact input fields available **at that step**. Keep the CSV unchanged, including encoding and line endings. On Linux run `sha256sum accounts.csv` (on macOS, `shasum -a 256 accounts.csv`). Use the 64 lowercase digits as `snapshot_sha256` on every evidence row.
2. **Observed:** for HubSpot, identify the workflow revision, enrollment event and branch/action in workflow history. For Salesforce, identify the active Flow version or assignment rule, entry criteria and outcome from contemporaneous run or audit records. Check the decision-time field values and exclude later owner changes. Manually translate the recorded action to the same symbolic vocabulary as the snapshot. If the action, revision or input state cannot be established, omit the evidence row. Never substitute today's owner or a replay prediction.
3. **Expected:** have a business reviewer apply a specified version of the intended rules to those inputs, independently of CRM history, current owner and both predictions. Resolve disagreements before labeling. Freeze the labels before comparing proposals. Record the review source and scope privately. If no decision is available, omit the row; `REVIEW` means an explicit business action, not missing evidence.
4. Copy [evaluation.json](examples/evaluation.json) beside the run. Set `run` to the snapshot manifest name. Choose short aliases for `entry_context`, `workflow_revision` (native version being translated) and `business_revision` (reviewed intent). Start aliases with a letter; use up to 48 ASCII letters, digits, `_` or `-`. Keep revisions fixed while testing alternate translations or proposals against that same evidence. Use new evidence if the underlying context changes.
5. Create two UTF-8 comma CSVs. Replace `Record ID` in **both headers** with the exact ID column heading from the frozen snapshot (for example `Account Ref`). Keep the other headings as shown. Paths resolve inside the evaluation file's folder; the referenced run still resolves its own files. From any directory use `python3 -B /path/to/compare.py evaluate /path/to/evaluation.json`.

**[observed.csv](examples/observed.csv)** — one example row:

```csv
Record ID,observed,provenance,source,as_of,entry_context,workflow_revision,snapshot_sha256
00004200004,TEAM:SMB,simulated_history,hubspot.company,2026-12-01T00:00:00Z,first_assignment,company_v5,c8a9f5d2910e7cc3d98651013e691a217c4cbd0b636797f27ebe61ca604d30d2
```

**[expected.csv](examples/expected.csv)** — the same record, independently reviewed:

```csv
Record ID,expected,provenance,source,as_of,entry_context,business_revision,snapshot_sha256
00004200004,TEAM:ENTERPRISE,simulated_review,hubspot.company,2026-12-01T00:00:00Z,first_assignment,segment_v6,c8a9f5d2910e7cc3d98651013e691a217c4cbd0b636797f27ebe61ca604d30d2
```

- Match `source` to the mapping, `as_of` to the run, and context and revision to the evaluation file. Use one provenance per file: `simulated_history` or `workflow_history` for observed; `simulated_review` or `independent_review` for expected. The tool checks consistency, **not** authenticity, independence, correct translation or correct business scope.
- Use stable opaque IDs without `@`. Never use email, display name or row position, even when unique. Preserve leading zeros and case. Row order is irrelevant. No duplicate, orphan or ambiguous matches. Use [symbolic destinations](SNAPSHOT.md#version-1-rules), not blanks or `INDETERMINATE`.
- Do not export labels alongside features. Evaluation reserves the evidence metadata, `record_id`, `destination`, `label`, `outcome`, all explanation fields (including `business_outcome` and `baseline_agrees`) and names beginning `expected` or `observed` as feature aliases or mapped columns, ignoring punctuation and case. It cannot recognize a disguised proxy.
- Use JSON `null` instead of a filename to omit a source. Keep all configuration keys. A supplied file with only headings lacks evidence; a missing file or missing header is invalid.

## Decide what must pass

`evaluate` always enforces the snapshot's movement budget and assertions. Set `requirements` before looking at results. Enable at least one evaluation check.

| Requirement | Meaning |
| --- | --- |
| `require_baseline_agreement` | `true` requires a known matching observation for **every** row. A known mismatch fails even with gaps. |
| `require_changed_labels` | `true` requires an expected label on every known change. |
| `max_new_regressions` | Maximum formerly correct decisions now wrong, or `null` for no cap. |
| `max_candidate_errors` | Maximum known candidate errors on labeled records, or `null`. Zero requires no mistakes, including persistent ones. |
| `min_evaluated` | Minimum count of comparable records with expected labels. Set to the full population to require complete coverage. |

For **observed only**, set `expected` and both caps to `null`, `min_evaluated` to 0 and only `require_baseline_agreement` to `true`. For **expected only**, set `observed` to `null` and `require_baseline_agreement` to `false`. A business check needs at least one paired decision. An explicitly relaxed check can pass on a subset; that says nothing about the rest.

### Try a hidden regression

Copy `examples` to a scratch directory. The bundled `lower.json` changes only the cutoff in `proposed.json` from `200` to `199`. From the copy, substitute the absolute CLI path:

```sh
python3 -B /path/to/compare.py check hubspot.json --candidate lower.json
python3 -B /path/to/compare.py evaluate evaluation.json --candidate lower.json --explain 3
```

The override resolves from the working directory. The ordinary checks pass. The proposal improves the score to 7/8 but newly misroutes record 3. Evaluation exits 1. Delete **only** that record's row from the **copied expected CSV**: now 7/7 evaluated are correct, but one change lacks evidence, so evaluation exits 3. This is not a score for all eight.

Restore the labels. Try 201 instead: 7/8 again, but now one mistake persists and none is new. The zero-regression cap passes. Set `max_candidate_errors` to 0 to reject that remaining mistake. Separately, with the original 200 proposal, changing the copied baseline from 250 to 251 reduces observed agreement to 7/8 and fails even though the proposal gets 8/8 right.

## Read the JSON

- `rows` is the eligible population after your own scoping. `changed + unchanged = comparable`; add `indeterminate` to recover `rows`. `declared_status`, `assertions` and `max_changed` retain the snapshot checks.
- Ratios give `count`, `total` and `rate` (`null` means unavailable at zero denominator). Both coverage totals use all rows. `baseline_agreement` uses observed rows with a known baseline, regardless of the proposal.
- Both correctness totals use `paired`: expected labels with two known decisions. Add `labeled_indeterminate` to recover expected coverage count. The four `outcomes` sum to `paired`. Baseline correct = `still_correct + regressed`; candidate correct = `still_correct + corrected`. `candidate_errors` also counts a known wrong proposal when only the baseline is unresolved. `changed_without_label` counts known moves without expected evidence.
- Exit **0** `PASS_REQUIREMENTS` covers only the declared scope. **1** `FAIL` takes precedence over **3** `INSUFFICIENT`; read both `violations` and `insufficient`. Missing required evidence, unknown decisions, unexercised assertions and empty populations prevent approval. **2** means invalid input or configuration; read the diagnostic on stderr. No partial scores.
