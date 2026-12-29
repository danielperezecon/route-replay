# Replay one historical routing decision

Use `history.py` to ask **what would these two policies have done with the inputs at each attempt?** It reads local CSV and JSON files, not a connected CRM. Audit and replay never read labels. Only [evaluate](#evaluate-captured-attempts) checks historical correctness. No command writes back or approves a rollout. Use Python 3.11+ with the standard library. Named zones need an OS time zone database.

## Try the fictional exports

Run individually from the project directory. The two CRM histories intentionally return **3** (incomplete evidence), including the audit.

```sh
python3 -B history.py inspect examples/history/hs-size.csv --headers
python3 -B history.py audit examples/history/hubspot.json
python3 -B history.py replay examples/history/hubspot.json --cases 5 --explain 1
python3 -B history.py replay examples/history/salesforce.json --explain 4
python3 -B history.py replay examples/history/forms.json
python3 -B history.py replay examples/history/observed.json --explain 3
python3 -B history.py replay examples/history/captured.json --require-captured
```

Choose one [example manifest](examples/history/) by what you actually know. Don't pool these experiments.

| Manifest | Evidence at the routing point | Comparable | Changed |
| --- | --- | ---: | ---: |
| `forms.json` | `intake`: original submission, not a later workflow read | 4/4 | 1 |
| `hubspot.json` | `crm_proxy`: dated wide property exports | 4/6 | 1 |
| `salesforce.json` | `crm_proxy`: opening state and field changes | 4/6 | 1 |
| `observed.json` | `observed`: independently measured effective and consumer availability times | 3/3 | 2 |
| `captured.json` | `captured`: actual inputs logged at each decision, before mutation | 6/6 | 1 |

**CRM proxy assumes immediate availability at the CRM update.** That is an estimate, never evidence of a router read. If you have only today's export, use [snapshot comparison](SNAPSHOT.md) instead. A creation date, last owner or absence of an owner change cannot reconstruct prior inputs.

The two CRM layouts describe the same six attempts on five records. The proposal lowers the Enterprise threshold from 250 to 200 employees, after protecting Portugal and handling verified clears.

| Attempt | Result | Why |
| --- | --- | --- |
| 1 | SMB → Enterprise | 215 at the branch. Moving only the cutoff to 09:00, 09:02, 09:05 and 09:07 UTC gives SMB under both, a tie, the move, then Enterprise under both. |
| 2 | Enterprise under both | Same record, different attempt the next day; size is now 310. |
| 3 | Portugal under both | The first rule wins without needing size. |
| 4 | Indeterminate | No earlier wide value, versus an ambiguous blank in the opening file. A later old value is not a seed. |
| 5 | `REVIEW` under both | An explicit clear is evidence. Review is an action, not an unresolved decision. |
| 6 | Indeterminate | Two conflicting sizes share a clock bucket. File order cannot settle it. |

In a copy, change only `200` to `230` in `candidate.json`. The known move disappears, but the two unresolved decisions remain. In the separate observed example, 215 is effective at 09:02 but arrives at 09:07. The first read still sees 199. The 310 delivered at 09:09 is older, so the last read still uses 215.

## Map a different export without editing Python

1. Work locally in an approved private folder outside Git, assistants, CI and shared storage. Copy the closest example's manifest, mapping and policy JSON there. Keep original exports unchanged. Use separate files for each source and put paths relative to the manifest inside its folder. Keep all aliases generic. Even small counts, rule names, record positions and terminal history can be sensitive.
2. Select **one object, one workflow decision point, one channel, one revision** and a short uninterrupted time slice. Prepare the roster of every attempt that reached the point, including no-change paths. Reconcile skipped, suppressed or failed entries that never arrived separately. Don't derive this roster from assignment changes. Split known gaps and revisions into independent runs; after a gap, establish new anchors. The declared `window` is your assertion of continuous evidence, not proof from silence.
3. Run `python3 -B /path/to/history.py inspect roster.csv --sep semicolon --headers`. Omit `--headers` for counts only. **Check the width, not just the exit code:** a wrong separator can still parse successfully as one combined column. Use UTF-8, optional BOM, `comma`, `semicolon` or `tab`. Map exact headings. Preserve case, leading zeros and ID formats. `events.sep` and mapping `delimiter` must agree. Each history file has its own `sep`.
4. Set `events.event` to a unique stable **attempt** ID, `entity` to the CRM key (mapping `id`), `time` to the decision clock and `revision` to the checked revision column. Set manifest `revision` to the matching alias. Null revision column means a manually separated slice. Only intake can omit either key with JSON `null`; keep an unused mapping ID heading if there is no entity. Without an attempt ID the ordinal locates a row only in that frozen file. Never use an email, name, row number, owner, timestamp or change ID to identify a visit. Reserve the mapping ID even in intake. Do not select `event_number`, `HistoryId` or `ChangeId` as an attempt key. A history `Id` identifies a change, `LeadId` identifies a lead, not an attempt. Do not mix 15- and 18-character Salesforce IDs.
5. Set `expected_events` to an independent control total or `null` for unverified. Prefer supplying `expected_ids` too: an array of unique exact attempt ID strings for this slice, not labels. The report counts missing and extra IDs without displaying them. `matches_count_only` cannot detect substitution. No mode authenticates the roster or a capture claim.
6. Edit the [typed mapping and policy format](SNAPSHOT.md). For example, for a semicolon intake file with `Fecha;Pais;Plantilla`, set `events.time` to `Fecha`, both delimiters to `semicolon`, and `market.column` and `employees.column` to `Pais` and `Plantilla`. Translate the exact raw market values into the enum aliases in your rules. Use `format: "%d/%m/%Y %H:%M"`, `zone: "Europe/Madrid"` and minute precision only if that local clock is confirmed. Set `clear` to `null` unless you have a distinct documented marker. Blank text is ambiguous, not a verified clear. If a separate operation column proves a clear, put a unique token such as `[CLEARED]` in that value cell in a separate normalized copy. Never replace all blanks.
7. Run `audit` first, then `replay` with the same manifest. Investigate gaps, unmatched series, exclusions, zero-hit fields and unverified totals before interpreting moves. Run both policies identically as a control. Compare results with private source rows using `--explain N` on the same roster.

Only mapped typed fields enter the ordered policies. Unrelated columns are ignored. Never select recorded actions, labels, adjudication or outputs, even indirectly. The importer rejects overlapping roles and common reserved names but cannot detect misleading renames or fabricated evidence. Confirm meaning and provenance independently. Keep outcome exports separate.

## Time and source contracts

- `window` is `[evidence start, exclusive end)`. `decision_from` starts the decision subset within it. Supply offset-bearing ISO boundaries aligned to the declared bucket. Earlier history must include a usable anchor; facts outside the visibility window are counted and ignored. Events outside the decision subset are invalid. No automatic expiry, feedback, association history or correction ordering applies.
- Set `precision` to the coarsest trustworthy clock (`second` or `minute`); finer components collapse into that bucket. Use `format: "iso"` with `zone: "offset"` for timestamps like `2026-12-01T09:05:00Z`, or a numeric Python `strptime` format including full date and time. Use full widths for adjacent numeric components: `%H%M%S` needs `090700`, not `0907`. Naive times need `UTC` or a confirmed IANA zone. Folds and gaps require offsets. If clock alignment is unknown, stop. A version becoming eligible in the decision bucket is unresolved; this join does not apply to direct intake or captures. **Receipt alone can tie**: if a 09:02 change first arrives at 09:07:00, a 09:07:00 read cannot order it. At second precision, 09:07:01 can use it. Do not shift actual reads to force a result.
- **Wide:** one `key` per property file. Declare 1-based `entity_column`, `[value, time]` pairs in `positions`, and every unused position in `ignore`. Only this layout permits repeated headers. Verify positions on each export even when width is unchanged. Empty pairs are padding; a value requires a time.
- **Changes:** map `cols` to distinct row ID, entity, field code, timestamp and value columns. Map each exact code in `fields` to its alias and allowed scalar `types`. Use `[]` only after independently checking representation. Set `old`, `deleted` or `type` to `null` only if unavailable and checked. Unmapped or deleted rows make results insufficient. A mapped deletion makes that field unavailable from its clock bucket until a new anchor. `old` diagnoses a broken chain, never backfills. An optional `snapshot` must represent actual state exactly at evidence start with subsequent history for every field. Omit it if unavailable. A later trustworthy version can restore a field.
- **Observed:** supply one stream with unique observation IDs, mapped property codes, values and separate `effective` and `available` columns. A version must be both in effect and available to the consumer before the cutoff. The newest effective time wins, not last delivery. Conflicting visible values at that time stay unknown until a newer effective version applies.

### Observed history with the installed command

Run `route-replay init "Observed trial" --template history` in the same shell. After success, copy that folder’s `hubspot.json` to `observed.json` beside it. The source example is not in the starter. Adapt the roster, clocks, controls, mapping and policy paths as above. Replace **both** `mode` and the entire `history` array using these members (not a complete manifest):

```json
{
  "mode": "observed",
  "history": [{
    "kind": "observations",
    "file": "observations.csv", "sep": "comma", "zone": "offset", "format": "iso",
    "cols": {
      "entity": "Record ID", "id": "Observation", "field": "Property",
      "effective": "Effective", "available": "Available", "value": "Value"
    },
    "fields": {"Market": "market", "Size": "employees"}
  }]
}
```

`cols` names exact CSV headings. `id` identifies a measurement, not an attempt. `fields` maps exact **cell values** in the property column to typed mapping aliases. Cover every mapped field once in this single stream. Use actual consumer availability, not export time. These observations are neither logged actions nor proof of a router read.

```sh
route-replay history audit "Observed trial/observed.json"
route-replay history replay "Observed trial/observed.json" --explain 1
```

## Interpret audit and replay JSON

`audit` checks both policies' reachability without printing destinations. `replay` counts symbolic moves among attempts decidable under both policies. `--cases N` selects at most the first 100 changed or unresolved attempts in roster order. `--explain N` uses a 1-based data record and shows aliases, field states and blocking fields, not source values. The reported rule can be the **blocking** rule: an unknown earlier match prevents fallback. A definite false rules out an AND. Only a verified clear satisfies `missing`. `field_gaps` counts cells, `blocking_reasons` counts each reason once per affected attempt. Whole-file integrity counts can change when future evidence is removed, even though prior routes do not.

Exit **0** means descriptive completion only. **2** rejects invalid input. **3** means insufficient evidence, a continuity warning, no attempts, an unverified or inconsistent cohort, or unmet strength. `--require-captured` requires declared capture with a revision column and control total; other modes never substitute. Neither status nor a matching count approves deployment. Keep initial slices small: histories and keys are indexed in memory.

## Offline history reports

Add `--html PATH` to `history replay` or `history evaluate`, not `audit`. Try `python3 -B history.py replay examples/history/observed.json --html delayed.html`. Open the file locally with JavaScript enabled. No server needed. Keep it private: aliases, counts and relative times can reveal patterns.

Each file covers one full run, even with `--cases` or `--explain`. Filters never change totals or verdicts. Jump by roster number, then follow earlier or later attempts on the same record. Numbers are local, not join keys. Observed times are relative to each cutoff. The preview samples up to two later visibility buckets per field, never feeding them into that decision. CRM times are estimates of availability only.

JSON and exits stay the same, including reports for exits 1 and 3. Invalid input creates no report. Use a new filename in an existing folder that supports hard links. A write refusal returns 2.

## Evaluate captured attempts

```sh
python3 -B history.py evaluate examples/history/evaluation.json --explain 2
python3 -B history.py evaluate examples/history/evaluation.json --candidate examples/history/current.json
```

The fictional [visit roster](examples/history/visits.csv) contains **six attempts on five entities**. The first entity returns with 215 employees instead of 199. Portugal always goes first. The historical 250 threshold matches [recorded actions](examples/history/actions.csv) 6/6 but matches [independent reviews](examples/history/reviews.csv) only 4/6. The first command fixes the second visit and the 200 boundary. The second uses the baseline as a control.

| Enterprise threshold | Correct | Fixed | New mistakes | Preserved correct | Still wrong | Exit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 250 | 4/6 | 0 | 0 | 4 | 2 | 0 |
| 200 | 6/6 | 2 | 0 | 4 | 0 | 0 |
| 199 | 5/6 | 2 | 1 | 3 | 0 | 1 |
| 201 | 5/6 | 1 | 0 | 4 | 1 | 0 |

Try a private copy of `candidate.json` with only `200` changed. Pass its path with `--candidate` (relative to the working directory). At 199, `--explain 1` shows a **new** mistake: SMB becomes Enterprise. At 201, `--explain 4` shows a **persistent** mistake: SMB stays SMB. The zero-regression cap rejects only the new mistake. Set `max_candidate_errors` to `0` in a copied evaluation plan to reject both alternatives and the control.

### Prepare another slice

1. Start with a [captured run](examples/history/visits.json). Audit it first. Require one revision column, exact opaque attempt keys, a separate entity column and independent `expected_events` and `expected_ids` controls. Scope to one source, decision point, channel, revision and time slice. Freeze the raw captures and mapping. Keep aliases generic; never include actions or reviews as inputs.
2. Copy the [evaluation plan](examples/history/evaluation.json). Set `run` and [checks](examples/history/protections.json) to your historical manifest and snapshot-format movement budget and protected-route assertions. Use paths inside the plan folder; the run resolves its own files. Set `entry_context` for this decision, `workflow_revision` equal to the run revision, and `business_revision` for the reviewed intent. Use [evaluation aliases, provenance, destinations and requirements](EVALUATION.md). Set the requirements before comparing policies.
3. Freeze two distinct UTF-8 comma CSVs independently of the policies. Use the linked action and review headers exactly, replacing `Attempt` in **both** with the exact `events.event` heading. On every row match `source`, `entry_context`, `workflow_revision`, `decision_from` and `decision_until` (the exact exclusive `window` end). Reviews also match `business_revision`. Use a stable attempt ID, never entity, name, email, position or a time approximation. File order does not matter. Omit an unknown label's row; use `null` for an omitted source. `REVIEW` means an actual decision.
4. Translate the logged action at that point, not today's owner. Have reviewers judge the captured inputs without seeing actions or predictions. Keep the files private and unchanged across proposals. Unlike snapshot evaluation, the join checks attempt membership and scope, **not** a byte digest. It cannot authenticate provenance, detect a disguised proxy or prove that someone hasn't changed a value under the same ID.

### Interpret the evaluation

- `events` (`rows`) counts attempts, not `unique_entities`. `comparable + indeterminate = events`. Each coverage denominator is all attempts. `baseline_agreement` uses observed actions with known baselines. Both correctness rates and the four `outcomes` use only `paired` reviews with both decisions known. A zero denominator gives a null rate. See [scoring and caps](EVALUATION.md#read-the-json) for partial evidence. Require full `min_evaluated` for a whole-slice score.
- `changed_without_label` counts known moves without review. `assertions` separates existing, candidate and new violations per protection. Use `replay` on the same roster and policy files to locate moves; `evaluate --explain N` adds one record's evidence and outcome to its rule and field states. Ordinals can change after sorting. No raw identifiers are needed in the report.
- **0** passes the specified requirements only. **1** means a known failure, even with gaps. **2** rejects invalid inputs including duplicate or foreign evidence keys and wrong revisions. **3** means insufficient evidence: inspect `insufficient`, `cohort`, `blocking_reasons` and `assertions`. Count-only or mismatched membership cannot pass. Without captured inputs and a revision column, evaluation returns only descriptive diagnostics, never scores. No result authorizes deployment.
