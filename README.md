# Route Replay

**Route Replay helps GTM and RevOps engineers test lead and account routing rules before changing a CRM workflow.**

[Watch the Route Replay launch video (45 seconds)](https://github.com/user-attachments/assets/6e201569-d051-4c4b-b954-8a5796fbb0fa)

Suppose a sales team wants to lower the Enterprise cutoff from 250 to 200 employees. Which accounts would move out of the small business (SMB) queue? Would the change send any of them to the wrong team?

Map the columns of a fictional CSV export and model the current and proposed rules in JSON. Supply logged actions to check the current rules and expected assignments to judge both policies. Run the evaluation locally and open the **offline HTML report** to see moves, fixes and new mistakes.

There are **no direct CRM integrations**. Route Replay does not fetch records, import workflows or write changes back.

## Run the demo

From the checkout root with Python 3.11 or later, no install needed:

```sh
python3 -B -m route_replay demo
```

**Two routing rules get 7 of 8 accounts right. Why does only one pass?**

In this fictional HubSpot-style example, the current 250-employee cutoff matches all eight simulated logged actions, but only **6/8** expected assignments. Every proposal keeps Portuguese accounts local first, then routes other companies at or above the cutoff to Enterprise.

| Enterprise cutoff | Correct | Review result |
| ---: | ---: | --- |
| 199 employees | 7/8 | **Fails.** Fixes two accounts but sends a 199-person Spanish company to Enterprise instead of SMB. |
| 201 employees | 7/8 | **Passes.** Fixes one account and leaves one existing mistake; no new mistakes. |
| 200 employees | 8/8 | **Passes.** Fixes both mistakes without introducing one. |

The demo’s movement check allows up to four moves and protects local routing for Portugal. The 199 proposal moves three accounts and respects both rules. It still fails the separate evaluation because the plan forbids new regressions. The plan does not cap remaining errors.

## Save the report

The bundled plan links the CSV, mapping, policies and evidence for the 200-employee proposal. From the checkout root:

```sh
python3 -B -m route_replay snapshot evaluate examples/evaluation.json --html ../review.html
```

Open `../review.html` locally to see the corrections on records 4 and 5. Use a fresh filename and keep reports out of Git.

## Inspect the decision

Run these lines separately from the checkout root. They use the bundled fictional records without editing a policy file.

```sh
python3 -B -m route_replay snapshot check examples/hubspot.json --candidate examples/lower.json --cases 5
python3 -B -m route_replay snapshot evaluate examples/evaluation.json --candidate examples/lower.json --explain 3
python3 -B -m route_replay snapshot evaluate examples/evaluation.json --candidate examples/higher.json --explain 4
python3 -B -m route_replay snapshot evaluate examples/evaluation.json --explain 4
```

1. **199, movement check:** `PASS_DECLARED_CHECKS` (exit 0).
2. **199, business evaluation:** `FAIL` (exit 1). Record 3 is `regressed`: it should stay in SMB.
3. **201, business evaluation:** `PASS_REQUIREMENTS` (exit 0). Record 4 has 200 employees and is `still_incorrect` in SMB.
4. **200, business evaluation:** `PASS_REQUIREMENTS` (exit 0). Record 4 is `corrected`, and all eight assignments match the expected labels.

The guided demo exits 0 because it reproduced the intended rejection. The direct evaluation returns the proposal’s actual status.

## Install from a checkout

In a macOS or Linux shell, start at the checkout root. Use Python 3.11+ with `venv` and pip. This installs the `route-replay` command into a local virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
route-replay demo
route-replay demo history
```

The source build uses `setuptools==84.2.1`, which pip may need to download. Route Replay has no third-party Python runtime packages. Historical configurations that name a time zone need local IANA time-zone data.

The history demo also shows when not to guess: two of six replay attempts are unresolved. A separate example uses decision-time captures; it does not fill the gaps in the first dataset. For a hands-on installed example, follow the [fictional routing trial](WALKTHROUGHS.md#change-one-rule-no-python-edits).

## What the results can tell you

- **Snapshot comparison** shows where records would go under manually modeled, ordered rules. It does not import CRM workflows, join data or model round robin and capacity. [Snapshot guide](SNAPSHOT.md)
- **Evaluation** distinguishes agreement with logged actions from correctness against expected assignments. A CSV alone establishes neither. The tool cannot authenticate provenance, independence or completeness. [Evaluation guide](EVALUATION.md)
- **Historical replay** needs a decision roster and suitable clocks or captures. An update timestamp does not prove when a router read a value. Direct data commands return exit 3 for insufficient evidence. [History guide](HISTORY.md)

Use native CRM tests to verify the configured workflow. A local pass is not approval to deploy. Use trusted fictional inputs only and keep reports out of Git and shared logs; they can expose case-level details. See the [walkthroughs](WALKTHROUGHS.md) for export-shaped examples and offline reports, and the [original experiment](STATIC.md) for the source-only viewer and benchmark.

## Attribution

This initial source was generated with AI assistance. The synthetic expected outcomes and the implementation share an authoring process. Separately reviewed holdout labels are still needed. The examples demonstrate behavior, not independent validation or production accuracy.

Route Replay is maintained by **danielperezecon**. HubSpot and Salesforce are named only to describe example formats; Route Replay is not affiliated with either.

## License and contributions

The project’s code, documentation, templates and fictional examples are available under the [MIT License](LICENSE) to the extent rights in those materials are controlled by the licensor. The copyright notice applies to controlled contributions and does not assert exclusive rights over material that is not copyrightable.

See the [contribution guidance](CONTRIBUTING.md) for what to include with a change.
