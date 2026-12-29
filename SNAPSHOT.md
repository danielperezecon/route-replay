# Compare one routing decision on a CRM snapshot

Use `compare.py` with Python 3.11+ and the standard library. The question is **where would each record go under these two policies, given the same fields now?** Not where it actually went. An export cannot tell you when the router learned a fact. For dated exports with decision evidence, use [historical replay](HISTORY.md). For time-based experiments see [ownership history](WALKTHROUGHS.md#ownership-history) and [score freshness](WALKTHROUGHS.md#score-freshness).

Use fictional records, trusted files and generic aliases only. Work locally outside Git, shared folders, agents and CI. The snapshot commands read files and print JSON; they do not contact a CRM, assign owners, send messages, update files or publish reports. Keep inputs, terminal output and shell history private.

Have recorded actions or independently reviewed destinations? [Evaluate the same run](EVALUATION.md) against separate evidence files, keeping these checks in force.

## See a failure and fix it

From the project directory:

```sh
python3 -B compare.py inspect examples/localized.csv --sep semicolon --headers
python3 -B compare.py compare examples/hubspot.json --cases 5
python3 -B compare.py check examples/salesforce.json --candidate examples/broken-order.json --cases 5
python3 -B compare.py check examples/salesforce.json --explain 4
python3 -B compare.py check examples/localized.json
python3 -B compare.py check examples/contacts.json --explain 4
```

1. `inspect` counts records and blanks by column position. Only `--headers` prints the actual header names. Inspection checks CSV structure, not the mapping or policy.
2. `compare` shows what changes. Lowering the Enterprise threshold from 250 to 200 employees moves records **4 and 5** from `TEAM:SMB` to `TEAM:ENTERPRISE`. Six stay put. `COMPARED` is **not** a check; this command does not read the checks file.
3. The override deliberately exits **1**. Size now wins before Portugal's local-team rule. Four moves fit the budget of four, but `assertions.pt_stays_local` reports two new violations. The tool flags the proposal; it never performs the assignments.
4. Remove the override to restore the local-team rule first. The same export now passes. `--explain 4` shows `DEFAULT` → `size` and the two destinations. The localized file maps different headings and spellings to the same decision.
5. The separate contact policy raises qualification from 70 to 75. Only record 2 moves to `NURTURE`. The locked contact keeps its owner. An explicit missing-score rule sends record 4 to `REVIEW`.

### Which records broke the protection?

In step 3, `pt_stays_local` requires `TEAM:PT`. `--cases 5` lists records 1, 2, 4 and 5, **not** four violations. Inspect one of those numbers with the same override:

```sh
python3 -B compare.py check examples/salesforce.json --candidate examples/broken-order.json --explain 1
```

Record 1 switches from `["portugal", "TEAM:PT"]` to `["size", "TEAM:ENTERPRISE"]`. Confirm Portugal on the first data record in the same private CSV. Count logical records after the header, not physical lines: a quoted note can span lines. This number is not a stable ID. Subsetting or sorting can renumber records.

Record 2 has the same conflict; 4 and 5 are ordinary threshold moves. The exit code still describes the **whole** snapshot. A sample is not a list of assertion failures: unchanged mistakes may not appear in it at all.

### Choose a starting layout

| Fictional layout | Start with | What to map |
| --- | --- | --- |
| HubSpot-style company view | [hubspot.json](examples/hubspot.json) | Record ID, country/region code, employee count |
| Salesforce-style lead detail rows | [salesforce.json](examples/salesforce.json) | Id, Country, NumberOfEmployees |
| Spanish, semicolon, UTF-8 BOM | [localized.json](examples/localized.json) | ID de registro, Mercado, Plantilla validada |
| Contact qualification | [contacts.json](examples/contacts.json) | Record ID, assignment lock, points |
| Other snapshot | Change `source` in a copied map to `generic.snapshot` | One stable ID plus your decision fields |

These are example layouts, not connectors or interchangeable business objects. Check whether a field means company headquarters or contact residence, for example. Do not treat ranges as integer headcounts.

## Adapt a different export without Python

Choose **one** decision, such as a first team assignment for eligible accounts in a single channel. Filter the population first. Use one row per decision, not a joined row per child or repeated enrollments. Document scope, field meanings, workflow version and fallback privately. Do not use the current owner as a historical label.

Copy [examples](examples/) to a private scratch directory or make these six files there with a text editor. In this example North must retain its regional team; everyone else is routed by seat count.

**1. `accounts.csv`** — keep stable IDs as text.

```csv
Account Ref,Region Name,Seats
AC-001,North,410
AC-002,South,215
AC-003,South,42
```

**2. `run.json`** — use a UTC timestamp describing the export, not a request to reconstruct the past. File names resolve inside the manifest's folder. Only the optional `--candidate` override resolves from the working directory.

```json
{
  "v": 1, "as_of": "2026-12-01T00:00:00Z", "data": "accounts.csv",
  "mapping": "map.json", "baseline": "before.json", "candidate": "after.json", "checks": "guard.json"
}
```

**3. `map.json`** — use `inspect accounts.csv --headers` locally to match exact column names. Give the fields short aliases. Map the source's actual spellings to the values used in rules.

```json
{
  "v": 1, "source": "generic.snapshot", "delimiter": "comma", "id": "Account Ref",
  "fields": {
    "area": {"column":"Region Name", "type":"enum", "values":{"North":"N", "South":"S"}},
    "seats": {"column":"Seats", "type":"integer"}
  }
}
```

**4. `before.json`** — translate the current rules manually, preserving priority and the default. Check overlaps, thresholds, missing values and fallback against independently expected examples. Narrow the scope or stop if a critical branch cannot be represented.

```json
{
  "v": 1,
  "rules": [
    {"id":"reserve", "when":[["area","eq","N"]], "route":"TEAM:LOCAL"},
    {"id":"large", "when":[["seats","gte",250]], "route":"TEAM:LARGE"}
  ],
  "default":"QUEUE:SMALL"
}
```

**5. `after.json`** — copy `before.json` to `after.json`. Change only `250` to `200`. The first rule still protects North.

**6. `guard.json`** — set independent expectations and an absolute movement budget before looking at results.

```json
{
  "v": 1, "max_changed": 1,
  "assertions": [
    {"id":"retain", "when":[["area","eq","N"]], "must_route":"TEAM:LOCAL"}
  ]
}
```

Run from the scratch directory, substituting the absolute path to the project's `compare.py`:

```sh
python3 -B /path/to/compare.py inspect accounts.csv --headers
python3 -B /path/to/compare.py compare run.json --cases 10
python3 -B /path/to/compare.py check run.json --explain 2
```

Expect only record 2 to move, from `QUEUE:SMALL` to `TEAM:LARGE`. To see why missing evidence matters, clear `South` in record 2, leaving `AC-002,,215`. The earlier rule could apply. Both policies stop at `reserve` with `INDETERMINATE` and the check exits 3. Restore `South` and rerun.

## Version 1 rules

- **Files:** UTF-8, optional BOM. Use `comma`, `semicolon` or `tab` for both mapping `delimiter` and `inspect --sep` (default comma). CSV supports quoting and multiline cells. Headers must be printable, nonblank and unique even after trimming and case folding. Ragged or blank rows, invalid mapped values and missing columns stop the run, not just the row. Unmapped columns never drive decisions.
- **IDs:** unique, printable, nonblank, no outer whitespace. Case and leading zeros matter. `salesforce.lead` rejects mixed 15- and 18-character IDs but does not validate or convert them. Other profiles are `hubspot.company`, `hubspot.contact` and `generic.snapshot`; none infer schema or workflow behavior.
- **JSON:** each file at most 1 MiB, `"v": 1`, unique keys, no extra properties, no floating-point numbers. Aliases start with an ASCII letter, then up to 47 letters, digits, underscores or hyphens. Rule and assertion IDs must be unique within their list; `DEFAULT` and `INDETERMINATE` are reserved.
- **Fields:** map 1–64 distinct columns besides the ID. Trim outer whitespace from cells before conversion. Blank means missing. `integer` accepts 1–18 decimal digits and an optional minus sign. `enum` maps exact spellings to aliases. `boolean` uses a dictionary like `"values":{"Yes":true,"No":false}`. Unknown spellings are errors, not blanks. See [the contact map](examples/contacts-map.json).
- **Policies:** 1–256 ordered rules and a required `default`. First true rule wins. Use 1–32 conditions in `when`, all joined by AND. For OR use `in` on one field or adjacent rules with the same destination. Use the same symbolic vocabulary on both sides: `TEAM:alias`, `QUEUE:alias`, `USER:alias`, `KEEP`, `REVIEW`, `NURTURE` or `SUPPRESS`. `KEEP` and assigning the current owner explicitly are different instructions.
- **Conditions:** `eq` takes a mapped value, `in` a nonempty array. `gte` (≥) and `lt` (<) take integers only. For example `[["area","in",["N","S"]],["seats","gte",200]]`. `missing` and `present` take no operand. A definite false defeats an unknown in AND. Otherwise, a potentially winning rule with missing evidence blocks later rules and the default. Put explicit business fallbacks such as `["seats","missing"]` → `REVIEW` first if appropriate.
- **Checks:** `max_changed` is a nonnegative integer. Each of 1–256 assertions checks its own `when` against **every** record, independently of rule order. `matched` counts known matches. `unknown` counts uncertain membership or a matched record with an unresolved decision. Both policies have absolute violation counts. `new_violations` counts only definite candidate violations where the baseline complied. Even identical bad policies fail.

## Read the result

`movements` groups changed destinations. `changed + unchanged = comparable`; add `indeterminate` to recover `rows`. Rule hits count winners or unresolved decisions. `blank_counts` uses field aliases in comparison reports. By default no raw IDs, cell values, paths, headers or individual cases are printed. Aliases, timestamps and even small counts can still identify people or groups. Argument errors omit rejected values for the same reason.

`--cases N` shows the first 1–100 changed **or indeterminate** records in input order. `--explain N` returns any one record, including unchanged cases, with `[rule, destination]` for each policy and blank aliases. These numbers start at 1 after the header, count CSV records rather than physical lines, and can change on re-export. Keep the matching file private.

| Exit | Meaning and next step |
| --- | --- |
| 0 | Inspection complete, `COMPARED`, or `PASS_DECLARED_CHECKS`. Only `check` can issue the last status, and only for the supplied checks and rows. |
| 1 | `FAIL`: any known candidate violation or moves above budget. Check priority and `incomplete`; a known failure takes precedence over missing evidence. |
| 2 | Invalid input or arguments. Check `--help`, file locations, `inspect --headers`, delimiter, JSON types and category spellings. No partial report. |
| 3 | No data rows, or `INSUFFICIENT`: unresolved decisions, unknown assertion evidence or a protected group never exercised. Supply evidence rather than treating this as approval. |

This is a local experiment for trusted inputs, not a hardened importer. Memory grows with distinct IDs; the Python CSV field-size limit applies. No native workflow translation, joins, history reconstruction, formulas, capacity or round-robin scheduling, live validation or write-back. A pass cannot establish production compatibility, business accuracy or financial savings.
