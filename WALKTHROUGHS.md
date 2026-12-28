# Route Replay walkthroughs

Start with the [README demo and installation](README.md). The installed examples below assume the virtual environment is active. For a source-only run, work from the checkout root and replace `route-replay` with `python3 -B -m route_replay`.

## Change one rule, no Python edits

These are the same steps the demo and `init` print. Run them **once**, without changing folders. The shell variable `trial` holds the new folder name. Keep the quotes for spaces. You can also use an absolute path. `init` refuses existing paths.

```sh
trial="Routing trial"
route-replay init "$trial"
```

**Continue only after `init` succeeds.** If the folder exists, change `trial` to a fresh name and repeat the block above.

**Returning in a new shell?** Go back to the original parent directory. If you installed into the README’s virtual environment, reactivate it from the checkout with `. .venv/bin/activate` before returning to the trial’s parent directory. Set `trial="Routing trial"` again, using your actual folder name. Don’t rerun `init`.

```sh
route-replay snapshot inspect "$trial/hubspot.csv"
route-replay snapshot compare "$trial/hubspot.json" --cases 5
route-replay snapshot evaluate "$trial/evaluation.json" --explain 4
```

Expect eight rows, two moves from SMB to Enterprise and `PASS_REQUIREMENTS` (8/8). In `"$trial/proposed.json"`, change only `200` to `199`. Leave Portugal first. Save and run:

```sh
route-replay snapshot check "$trial/hubspot.json" --cases 5
route-replay snapshot evaluate "$trial/evaluation.json" --explain 3
```

The three moves fit the budget and keep Portugal local, so `check` passes. `evaluate` reports `regressed` and exits **1**. Change `199` to `201` in `"$trial/proposed.json"` and run:

```sh
route-replay snapshot evaluate "$trial/evaluation.json" --explain 4
```

Record 4 is `still_incorrect`, not a new regression. Restore `200` in `"$trial/proposed.json"` and rerun that last command for 8/8.

### Save one private snapshot report

```sh
route-replay snapshot evaluate "$trial/evaluation.json" --html review.html
```

Open `review.html` locally in a browser. Try a fresh filename for each proposal. The report opens on a priority record and separates reviewed correctness from agreement with logged actions. The command still prints JSON and returns the evaluation status, including 1 for a failed check and 3 for insufficient evidence. [Report controls and privacy](EVALUATION.md#offline-snapshot-report).

### Other starting points

HubSpot companies are the default. For Salesforce leads or a custom semicolon CSV, choose one pair below. Follow the printed command from the same directory only after `init` succeeds.

```sh
trial="Salesforce leads"
route-replay init "$trial" --template salesforce
```

```sh
trial="Custom CSV"
route-replay init "$trial" --template custom
```

In the chosen folder, map exact headings, a stable opaque ID and category values in `hubspot-map.json`, `salesforce-map.json` or `custom-map.json`. Edit `"$trial/current.json"`, `"$trial/proposed.json"` and `"$trial/checks.json"` for your fictional CSV. [Snapshot guide](SNAPSHOT.md) · [Evaluation guide](EVALUATION.md). Only the HubSpot snapshot starter includes reviews. Its evidence is bound to the exact CSV bytes; changing inputs needs fresh evidence.

## From a CRM export to a result

Use fictional files only, locally outside Git. After installing, choose **one** path in the same shell. The vendor links describe export formats, not guaranteed headings or routing evidence.

### HubSpot companies

1. Model a company view as CSV with Record ID and all properties your rules read. [Export your records](https://knowledge.hubspot.com/import-and-export/export-records) explains property selection and column language. Read the actual headings and values separately; translating a heading need not translate its values.
2. Set `trial="Company test"` and `run=hubspot`, then run `route-replay init "$trial"`. After success, place the fictional CSV inside as `export.csv` and follow the steps below. Map the exact Record ID heading in `hubspot-map.json`. Preserve leading zeros. A missing column needs a better export; a blank cell is missing, not zero. Add a `missing` rule only if the business specifies that action.

### Salesforce leads

1. Model a Lead report with the actual Lead ID and necessary custom fields. Use [Details Only → Comma Delimited .csv](https://trailhead.salesforce.com/content/learn/projects/create-reports-and-dashboards-for-sales-and-marketing-managers/manage-reported-data#export-a-report-as-csv), not a formatted report. Keep IDs as text: [15-character IDs are case-sensitive](https://developer.salesforce.com/docs/atlas.en-us.api.meta/api/field_types.htm). Use one ID format across all files.
2. Set `trial="Lead test"` and `run=salesforce`, then run `route-replay init "$trial" --template salesforce`. After success, place the fictional CSV inside as `export.csv` and continue below. In `salesforce-map.json`, map the ID heading, not a name or owner, and map custom picklist spellings to the aliases your rules use.

### Compare and investigate either export

1. Run `route-replay snapshot inspect "$trial/export.csv" --sep comma --headers` privately. Check width and blanks. Use the actual separator (`comma`, `semicolon` or `tab`) here and in the map’s `delimiter`.
2. In `"$trial/$run.json"`, set `data` to `export.csv` and `as_of` to the snapshot time. Finish the [typed mapping](SNAPSHOT.md), then edit `current.json` and `proposed.json` in that folder. The first matching rule wins. Set the movement budget and protections in `checks.json`. Freeze any reviews and evaluation requirements before comparing.
3. Run each line separately. Replace `1` with a changed **record number** from the comparison, not a CRM ID.

```sh
route-replay snapshot compare "$trial/$run.json" --cases 5
route-replay snapshot check "$trial/$run.json" --explain 1
```

`compare` shows moves; `check` explains rules and tests protections. Neither detects a newly wrong assignment without reviews. For [evaluation](EVALUATION.md), use a fresh default `init` folder as a model for `evaluation.json` and both evidence headers. Never reuse sample labels. Save the plan as `evaluation.json` beside your run. Set `run` to the manifest filename, require changed labels and set `max_new_regressions` to zero. Run `route-replay snapshot evaluate "$trial/evaluation.json" --explain 1` with `1` replaced by the changed record number. Look for `regressed` even if overall accuracy rose.

| Question | Standard company or lead CSV | Additional evidence needed |
| --- | --- | --- |
| Who would move now? | Yes, for decidable rows with the required inputs | Two ordered policies; checks for protected assignments |
| Did the baseline match actual actions? | No | Logged branch actions, matching inputs, context and workflow revision, bound to the exact snapshot and IDs |
| Did a correct decision get worse? | No | Independent versioned reviews bound to the same snapshot; require full coverage for a population claim |
| What was knowable at each attempt? | No | Attempt roster, revision, clocks, opening values and history; measured availability for observed replay |
| Was a historical decision correct? | No | Decision-time captures, unique attempt keys, cohort controls and independent reviews; separate action evidence for agreement |

Never substitute current values for missing history. A matching owner or a perfect partial score cannot establish correctness. The tool cannot authenticate a file’s origin.

## What was known at the time?

Run the lines individually, once each. **`route-replay demo history` exits 0** because it reproduced the expected refusal. The **3** it prints belongs to the incomplete CRM replay. Direct `audit` and `replay` below each return **3** because two attempts lack sufficient evidence. The separate captured `evaluate` returns **0**.

```sh
route-replay demo history
trial="Historical trial"
route-replay init "$trial" --template history
```

Only after `init` succeeds:

```sh
route-replay history audit "$trial/hubspot.json"
route-replay history replay "$trial/hubspot.json" --cases 5 --explain 1 --html estimate.html
route-replay history evaluate "$trial/evaluation.json" --explain 2 --html visits.html
```

Replay shows six attempts: one move, three unchanged and two unresolved. CRM updates don’t prove when the router read each value. The separate captured example improves from 4/6 to 6/6 against reviews. [Historical guide](HISTORY.md) · `route-replay --help`.

Open the [private reports](HISTORY.md#offline-history-reports) locally. In `visits.html`, jump to attempt 1 and follow the later visit for the same record. Omit `--html PATH` for JSON alone, or use a new filename each time.

**Limits and privacy.** Data commands return 0 for completion, 1 for failed checks, 2 for invalid input and 3 for insufficient evidence. No result approves deployment. Use fictional files only. No CRM connection, credentials or write-back. `--headers` reveals column names; even aliases, counts and record positions can be sensitive. Keep private data, outputs and experiments out of Git and shared logs.

## More experiments from source

Run the original scripts from the project root. `python3 -B compare.py` and `python3 -B history.py` accept the same data subcommands as `route-replay snapshot` and `route-replay history`, respectively. The separate offline viewers below use built-in examples, not your CSV.

## Score freshness

Which score should we trust when updates arrive out of order? Run `python3 -B render.py`, open **Route-Replay.html** directly and choose **Score freshness**. Start with **Older high score arrives last**, then switch **Case** to **Expired score just delivered**. Read the selected observations and compare the age each approach used with the actual age. All times are integer seconds from the start of each independent case.

| Decision | Score (computed → arrived) | A: last received + receipt age | B: last received + calculation age | C: newest calculated eligible score | Expected |
| ---: | --- | --- | --- | --- | --- |
| 31 | 40 (20 → 21), 95 (0 → 30) | BDR | BDR | NURTURE | NURTURE |
| 86,402 | 95 (0 → 86,401) | BDR | REVIEW | REVIEW | REVIEW |
| 86,400 | 70 (0 → 0) | BDR | BDR | BDR | BDR |
| 86,401 | 70 (0 → 0) | REVIEW | REVIEW | REVIEW | REVIEW |
| 20 | 95 (5 → 21) | REVIEW | REVIEW | REVIEW | REVIEW |
| 21 | 95 (5 → 21) | BDR | BDR | BDR | BDR |
| Matches | | 4 of 6 | 5 of 6 | 6 of 6 | |

- **Replacement error:** At 31 s, both scores are fresh. A and B select 95 because it arrived last. Changing the age clock cannot fix this. C keeps the 40 computed at 20 s, now 11 s old.
- **Age error:** At 86,402 s, all three select the same 95. A sees only one second since delivery. B and C measure 86,402 seconds since calculation, so they hold the lead for review.

### Score evidence and limits

`scores.json` contains six separately identified fictional prospects, with no ownership claim or account conflict. Each has one `decision_at`. `scores.decision` uses only that lead's observations with `observed_at <= decision_at`. Timestamps must be nonnegative integer seconds, with `computed_at <= observed_at`. A future calculation cannot qualify. The export validates even later observations for display, but their values never enter an earlier decision.

1. Suppression overrides scoring. Within a prospect, the same `evidence_id` and payload count once. Conflicting reuse requires review. Only **Intent feed / Fit v1** is applicable; neither another feed nor a new model version can displace it. Scores are integers from 0 to 100. Invalid values or impossible clocks raise `ValueError` rather than producing a route.
2. A and B rank by `observed_at`; C ranks by `computed_at`. Tied winners must agree on both score and computation time. Keep all agreeing IDs. Do not break disputes by file order, receipt order for C, or ID. Missing evidence, a missing winning value or ambiguity requires `REVIEW`.
3. Test age **after** selection, without falling back. C and B use `decision_at - computed_at`. A deliberately uses `decision_at - observed_at`. Exactly 86,400 seconds passes; any older requires `REVIEW`. A fresh score of 70 or higher qualifies for business development (`BDR`); a lower one goes to `NURTURE`.

`python3 -B render.py --json` includes `scores.approaches` and `scores.rows`. Each row separates raw `available` and `later` observations from `decisions`, which include reasons, selected IDs, ignored evidence and the actual and tested ages when selected. Hand-written `score_expectations.json` labels supply `expected` and score `matches` only. An expected review counts as a match here, not as a successful handoff in the original benchmark. No denominator is shared.

This replay assumes reliable timestamps, a fixed scoring scale and a known applicable model. It does not evaluate model quality, clock skew, model migrations or whether a score should override an owner. The offline file includes later evidence for inspection; it is not an access boundary.

## Ownership history

Who should have received a lead, given what the router knew at arrival? Run `python3 -B render.py`, open **Route-Replay.html** directly and choose **Ownership history**. Switch between four distinct leads for account N1. Times are seconds from the start of this separate replay, not an allowance for processing.

Opportunity D1 opens with AE-1 at 0 s. The transfer to AE-2 takes effect at 15 s but reaches the router at 25 s. The opportunity closes at 35 s; the router learns of that closure at 40 s. AM-1 owns the account throughout.

| Arrival | Latest snapshot | Effective time only | As known at decision time | Expected at arrival |
| ---: | --- | --- | --- | --- |
| 20 s | AM-1 | AE-2 | AE-1 | AE-1 |
| 25 s | AM-1 | AE-2 | AE-2 | AE-2 |
| 36 s | AM-1 | AM-1 | AE-2 | AE-2 |
| 40 s | AM-1 | AM-1 | AM-1 | AM-1 |
| Matches | 1 of 4 | 2 of 4 | 4 of 4 | |

- **Latest snapshot** applies the final state to every lead. Even at 25 s it imports a closure that has not happened yet. A current CRM export alone cannot tell us when the router learned about earlier changes.
- **Effective time only** reconstructs the business state using all changes effective by arrival, even ones observed later. At 20 and 36 s a synchronization delay explains the disagreement with the intake labels. It does not show a routing error.
- **As known at decision time** requires both clocks to be at or before arrival. A router sending the 25 s lead to AM-1 despite the known transfer would make a genuine logic error under these rules.

### Evidence and limits

`ownership.json` is an append-only fictional history. Each verified observation has a stable `evidence_id`, source, `account_id`, `opportunity_id` (null for the account), owner, `effective_s` and `known_s`. Opportunity versions include the complete open or closed state. No inferred end time on an older record reveals a later transfer or closure. Evidence known early waits for its effective time. Observations in the arrival second count before routing. Retries with the same event ID and payload do not reopen decisions.

1. Suppress first. Hold identity fixed across reconstructions: use the primary domain and the same [verified alias rules](STATIC.md#verified-identity-before-lookup) at arrival. Missing or competing identities require review. There is no paid lookup in this experiment.
2. Filter versions for the chosen clock **before** selecting the greatest effective time per entity. A late older event cannot displace a newer effective one. Exact duplicates add no votes. A correction has its own ID and `corrects` the named prior observation of the same entity and effective time. It replaces that observation only once eligible. Equal effective times without explicit correction must agree; arrival order never breaks ties. Reusing an ID for different observations is malformed input.
3. Conflicting opportunity versions or competing eligible open owners require `REVIEW`. Multiple open opportunities can agree on one eligible owner. A missing owner or `owner_eligible: false` contributes no candidate. Without an eligible open opportunity owner, use the account owner, or review if missing, unavailable or disputed. These precedence rules illustrate one policy, not universal CRM behavior.

`python3 -B render.py --json` includes `ownership.rows`, `ownership.retries` and match totals in `ownership.approaches`. Each row separates `decisions` and their supporting versions from `expected` and `evaluation`. The latter compares each route with the hand-written `ownership_expectations.json` label (`logic_error` for as known, `hindsight_disagreement` for effective, `snapshot_disagreement` for latest). `future_state_disagreement` compares latest with effective. The diagnosis and the two hindsight controls use retrospective information; only `decisions.as_known` describes the historical decision. The standalone file contains all results, not an access boundary. The example assumes trustworthy timestamps and complete versions. It does not model CRM ingestion or measure real-world error rates.

## Verified company aliases

Run `python3 -B render.py` and open **Route-Replay.html** directly in a browser. Choose **Verified aliases**. E07 arrives at 625 s with a low score. A customer attestation known at 624 s links its alternate domain to A5. **All four changes** now assigns AM-5 instead of nurture, without buying a lookup. Two reviews and one late decision remain.

1. Change **Alias evidence** to **Learned too late** or **Conflicting accounts**. Compare the reasons for nurture and review.
2. Restore **Known before arrival**. Try **Score and domain** or **Prioritize open deals**. The destination stays the same, but the lookup cost and delay disappear for E07.
3. Choose **Original policies** to return to the six-policy comparison. `python3 -B render.py --json` prints all four comparisons. See [the decision and paired results](STATIC.md#verified-identity-before-lookup) for assumptions and limits.

## Timed walkthrough

Run `python3 -B timed.py`, then open **Route-Replay-Timed.html** directly in a browser. The file works offline. It contains all seven fictional cases, not a live feed or a way to hide data from someone inspecting the file.

1. Start on **Seller claim** (`human_claim`). Use **Next event** to see a retry during one lookup, then AE-7’s claim.
2. Choose **Deadline 60 s**. Both policies still show the seller and zero queue intents. Choose **Final** to see the reply at 73 s. Only the blind control replaces AE-7 with AM-3 and queues outreach.
3. Select an earlier step to inspect what was known then. **Reset** returns to intake for the selected case. Try **Delayed evidence** to see why a reply that occurred at 5 s was unavailable at the deadline. The timeline orders observations, not equal intervals. Use Tab and Enter or Space on buttons.

The deadline is fixed. `python3 -B timed.py --json` prints the same versioned data the page embeds. Each step carries the two decisions, cumulative violations to that point and the zero-based index of the first differing outcome, if any. `handoff.py --json` still prints a list of policy runs; each trace row now also gives `proposed_owner` on replies and null otherwise.

## Checks and raw traces

~~~sh
python3 -B verify.py
python3 -B handoff.py
python3 -B handoff.py --json
~~~

The first command runs all tests in a disposable copy and verifies both the successful and intentionally rejected static candidates. It checks both viewers against their JSON data, the timed steps against the policy traces and repeatability of timed traces. It does not automate a browser.

## One lead, five moments

| Seconds from intake | Observed event | What should happen |
| ---: | --- | --- |
| 0 | A shared-domain request arrives | Start one simulated lookup |
| 2 | The intake retries while the lookup is in flight | No second lookup |
| 20 | A seller claims the lead | Preserve their ownership |
| 60 | The decision deadline arrives | Record the state at the cutoff |
| 73 | The provider proposes another owner | Keep the evidence, preserve the seller's claim |

The blind control assigns and queues an action on the first provider response regardless of what happened while it waited. The protected policy checks the current state. Each case concerns a single lead with one request. A simulated action means an assignment and a queue intent. No contact takes place.

Run the seven paired cases in handoffs.json. The independent effect checks flag the blind control on five of the seven hand-written cases. Two have both a late reply and another defect. The protected policy has no such flags. Separate tests check the expected final owner, queue count, total lookups and successful handoffs. This is a deliberately difficult regression suite. It cannot establish an expected error rate or revenue lift.

## Replay semantics

- Time is a nonnegative integer in seconds. Facts become usable at observed_s. A backdated occurred_s never changes an earlier trace. The simulator validates each whole file up front, including timestamps. It does not claim streaming validation.
- Events with the same observation time are handled as submit, claim, suppress, reply, deadline. A reply at exactly 60 seconds is eligible. Suppression blocks actions but does not erase the existing owner. The seed supports one manual claim, one outstanding request and one event of each kind per tick.
- A missed deadline places a pending protected handoff in review. Its eventual provider result remains visible in the trace and has no authority to assign the lead. A review is not an automatic success.
- A late suppression cannot erase an earlier queue intent. Distinguish exposure discovered later from a decision that ignored a known fact. Sending, cancellation, parallel workers, persistence, API acknowledgements and retries after a crash are outside this model.
- The check in handoff.py flags selected effects. An exit code of zero there is insufficient for release. Run verify.py to catch missed handoffs and other failures. This is a single-process simulation. It provides no live delivery guarantee.

## Original six-policy comparison

Run `python3 -B replay.py` and `python3 -B render.py` for the static JSON report and the offline HTML viewer. See [the static experiment](STATIC.md) for all nine events, selection rules and labels. The static viewer changes how timing is scored and switches between precomputed Python runs. It does not rerun timed business logic. Its test data and denominators differ from the seven race cases.
