# Route Replay

Would you change a routing policy if it made fewer mistakes but delivered fewer correct decisions before the deadline?

Run `python3 render.py` first. Open **Route-Replay.html** locally in a browser. Select a single rule or all four changes. Move the deadline from 60 to 73 seconds and check E02. Inspect E07 to see the cost of skipping a lookup, then choose **Verified aliases** to test a different way to identify that account.

This is a fictional experiment. There is no login, CRM connection, outbound action or model call.

## Reproduce

Use Python 3.11 or newer in this folder. No third-party packages are needed.

~~~sh
python3 -m unittest
python3 replay.py
python3 render.py
python3 compare.py open_deal
~~~

The commands run the test suite, replace the local report.json and Route-Replay.html outputs, and check one candidate against the baseline. Both outputs use the same policy functions and benchmark. The viewer also reads aliases.json, ownership.json, ownership_expectations.json, scores.json and score_expectations.json. [Ownership history](WALKTHROUGHS.md#ownership-history) and [score freshness](WALKTHROUGHS.md#score-freshness) use separate cases and labels; the slider applies only to the original and alias comparisons.

Run `python3 compare.py guarded` to see an **intentional exit code of 1**. The example check fails on any newly incorrect automatic decision or a reduction in total correct on-time decisions. This is a sample acceptance rule. A passing result says nothing about safety on other records. Costs, unresolved cases and existing errors still require review. The browser deadline measures elapsed time after each arrival, not a time on the replay clock. It only changes the display. The CLI uses 60 simulated seconds.

## Results on the included fixtures

| Policy | Correct by 60 s | Correct overall | Wrong | Review | Mock credits | Late |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 6 | 6 | 3 | 0 | 11 | 0 |
| All four changes | 5 | 6 | 1 | 2 | 11 | 1 |
| Prioritize open deals | 7 | 7 | 2 | 0 | 11 | 0 |
| Resolve shared domains | 5 | 6 | 2 | 1 | 19 | 1 |
| Review expired scores | 6 | 6 | 2 | 1 | 9 | 0 |
| Skip low-score lookups | 5 | 5 | 4 | 0 | 5 | 0 |

Nine hand-labeled scenarios arrive in ten deliveries. All policies skip an exact retry by event ID before charging for another lookup. A suppression flag overrides routing. Correct automatic decisions include suppression and nurture where appropriate. Reviews stay unresolved. Late decisions overlap with the outcome counts.

The baseline takes the first matching account in sorted ID order. It buys a lookup on a domain miss, then uses a score threshold of 70 if still unmatched. The combined policy prioritizes open deals on unique matches, reviews scores older than 24 hours, pays to resolve shared domains and skips paid lookups on unmatched low scores. The four single-rule variants each change one baseline behavior. Effects need not be additive.

- **E01** changes from the account owner to the open opportunity owner. Only one case exercises this improvement. Try a closed deal or expired assignment before generalizing it.
- **E02** reaches the correct account manager after a slow lookup. Its 73 seconds exceed the 60-second target.
- **E04** goes to review. The baseline happened to select the right account despite an ambiguous domain.
- **E07** is a regression. The cheaper path misses a known account using an alternate domain. The original guarded candidate still fails the check.

## Verified identity before lookup

**Decision:** A low score can justify skipping a paid search, not ignoring an identity already verified at intake. After suppression, resolve identity before applying the existing ownership, score-age and lookup rules. An alias identifies an account, never an owner. An open deal can therefore change the owner under `open_deal` and `guarded`, but not `baseline`.

`aliases.json` version 1 describes three alternative histories, not cumulative updates. The fictional customer domain attestation V5 links `alias.example` to A5. Its source is independent of the mock lookup and the scoring label. No verification service runs. The input domain stays unchanged. Domains are exact matches against a fixed account snapshot.

- At first delivery time `t = at_s`, accept only verified records with an existing account, `known_s <= t` and `valid_from_s <= t < valid_to_s`. Evidence observed at the same second is available before routing. Neither the one-second processing cost nor waiting for a lookup extends this cutoff. A retry never reopens a decision.
- Repeated evidence for one account agrees. Distinct eligible accounts, including disagreement with any primary match, require review without a lookup. Missing or unknown account references cannot authorize a match. Without an eligible alias, the selected original policy runs unchanged, including its shared-domain behavior.
- The viewer shows retrospective evidence separately from the decision. At 625 s, V5 (known at 624 s) qualifies. The late alternative (known at 626 s) does not, despite the same earlier validity start. The conflict alternative adds an eligible A4 claim and leaves E07 unresolved.

### Known before arrival · nine unique events at 60 seconds

| Original → with aliases | Correct on time | Wrong | Review | Late | Mock credits |
| --- | ---: | ---: | ---: | ---: | ---: |
| Score and domain (`baseline`) | 6 → 6 | 3 → 3 | 0 → 0 | 0 → 0 | 11 → 8 |
| Prioritize open deals (`open_deal`) | 7 → 7 | 2 → 2 | 0 → 0 | 0 → 0 | 11 → 8 |
| All four changes (`guarded`) | 5 → 6 | 1 → 0 | 2 → 2 | 1 → 1 | 11 → 11 |

Only E07 changes. The first two policies still assign AM-5, now in 1 s for zero credits instead of 12 s for three. Both still miss E02 and E03; baseline also misses E01. Guarded replaces nurture with AM-5 in 1 s at no extra cost. It still reviews E03 and E04 and finishes E02 at 73 s. This experiment assigns no cost to obtaining or maintaining attestations.

`python3 -B render.py --json` prints the viewer data. Join each `scenarios[].comparisons[].policy` to `policies[].id` for its original run. `with_aliases` gives the paired run, `changed_events` includes cost-only differences, and `regressions` applies the same limited acceptance rule to that pair. An empty list does not mean every decision succeeded. Scenario `inputs` align with delivery rows and show even late records; decision `identity` lists only eligible evidence and a null account on conflict. `python3 -B replay.py` still writes the original six runs independently, without reading aliases.

## Change a case

Edit events.json to change the account snapshot or deliveries. Use fictional data only. Each lookup describes what a simulated vendor would return if called. A null account means the lookup found no match. Supply a lookup for unmatched and ambiguous domains. Give redeliveries identical payloads except for arrival time. Add a manually adjudicated destination for every unique event in expectations.json. The policy receives no answer labels. For E03 a later review placed the prospect in nurture, and for E04 a reviewer confirmed the first of two accounts. Both are fictional labels.

The decision clock is one simulated second plus any lookup delay. It stops upon assignment, suppression, nurture or escalation. It excludes time spent waiting for a human or contacting a prospect. Credits are made-up units. There is no live CRM, persistent queue, parallel worker, real vendor, capacity model or revenue estimate. This small, deliberately difficult sample illustrates rule behavior. It cannot establish production accuracy, financial savings or conversion lift.

## Provenance

AI-generated starter for independent review. Policies, timings and labels are illustrative. No employer data, production workflows or third-party source code are included. Before releasing an open-source version, review the code and select a license for the work you have rights to publish.
