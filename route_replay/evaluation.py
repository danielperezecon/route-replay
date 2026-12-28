"""Score finished routing decisions against two independent, ID-keyed evidence sets."""
import hashlib

from . import snapshot
from .snapshot_io import alias, config, exact, local_file, require, table


LIMITS = ("max_new_regressions", "max_candidate_errors")
FLAGS = ("require_baseline_agreement", "require_changed_labels")


def configuration(path, *, historical=False):
    keys = "run entry_context workflow_revision business_revision observed expected requirements"
    plan = config(path, keys + " checks" if historical else keys)
    for key in ("entry_context", "workflow_revision", "business_revision"):
        require(alias(plan[key]), f"use a symbolic alias for {key}")
    rules = plan["requirements"]
    exact(rules, " ".join((*LIMITS, *FLAGS, "min_evaluated")))
    for key in FLAGS:
        require(type(rules[key]) is bool, f"{key} must be true or false")
    for key in (*LIMITS, "min_evaluated"):
        value = rules[key]
        if key in LIMITS and value is None:
            continue
        require(type(value) is int and value >= 0, f"{key} must be a nonnegative integer")
    require(any(rules[k] is not None for k in LIMITS) or any(rules.values()),
            "enable at least one evaluation requirement")
    return plan


def _normalized(value):
    return "".join(c for c in value.casefold() if c.isalnum())


RESERVED = {"destination", "label", "outcome", "provenance", "source", "asof", "entrycontext",
            "workflowrevision", "businessrevision", "snapshotsha256", "record", "baseline", "candidate",
            "blankfields", "businessoutcome", "baselineagrees"}


def check_identity(column):
    key = _normalized(column)
    positions = {unit + suffix for unit in ("row", "record", "line")
                 for suffix in ("", "number", "no", "index", "position", "ordinal")}
    require(key not in RESERVED | positions | {"index", "position", "ordinal"}
            and "email" not in key and "displayname" not in key and not key.endswith("name")
            and not key.startswith(("observed", "expected")),
            "use an opaque ID, not an email, name, position or evaluation result")


def check_feature(column):
    key = _normalized(column)
    require(key not in RESERVED and key != "recordid" and not key.startswith(("observed", "expected")),
            "do not map evidence or evaluation fields as features")


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _labels(path, kind, id_column, context, predictions):
    if path is None:
        return {}, None
    origins = {"observed": ("simulated_history", "workflow_history"),
               "expected": ("simulated_review", "independent_review")}
    labels = {}
    origin = None
    with table(path, "comma") as (headers, rows):
        # Two key columns can hold the same ID set in a different order.
        require(id_column in headers, f"{kind} CSV must use the exact input ID heading")
        require(set(headers) == {id_column, kind, "provenance", *context},
                f"check {kind} CSV headings against the example")
        for number, cells in rows:
            row = dict(zip(headers, cells))
            where = f"{kind} record {number}"
            token = row[id_column]
            require(token in predictions, f"{where}: ID not found in input")
            require(token not in labels, f"{where}: duplicate ID")
            require(row["provenance"] in origins[kind] and origin in (None, row["provenance"]),
                    f"{where}: invalid or inconsistent provenance")
            origin = row["provenance"]
            for key, value in context.items():
                require(row[key] == value, f"{where}: incompatible {key}")
            snapshot.validate_destination(row[kind])
            labels[token] = row[kind]
    return labels, origin


def _ratio(count, total):
    return dict(count=count, total=total, rate=count / total if total else None)


def _score(report, predictions, observed, expected, explain, traces):
    partition = dict(still_correct=0, corrected=0, regressed=0, still_incorrect=0)
    observed_total = agreed = changed_without_label = candidate_errors = 0
    for number, (token, (before, after)) in enumerate(predictions.items(), 1):
        actual, intended = observed.get(token), expected.get(token)
        agreement = None
        if actual is not None and before != snapshot.UNKNOWN:
            observed_total += 1
            agreement = before == actual
            agreed += agreement
        # A known candidate error is actionable even when the baseline cannot be paired.
        candidate_error = intended is not None and after != snapshot.UNKNOWN and after != intended
        if candidate_error:
            candidate_errors += 1
        outcome = None
        if snapshot.UNKNOWN not in (before, after):
            if intended is None:
                changed_without_label += before != after
            else:
                if before == intended:
                    outcome = "still_correct" if after == intended else "regressed"
                else:
                    outcome = "corrected" if after == intended else "still_incorrect"
                partition[outcome] += 1
        if number == explain or traces is not None:
            evidence = dict(observed=actual, expected=intended, baseline_agrees=agreement, business_outcome=outcome)
            if number == explain:
                report["explain"].update(evidence)
            if traces is not None:
                traces[number - 1].update(evidence, record=number, baseline=before, candidate=after,
                                          candidate_error=candidate_error)

    paired = sum(partition.values())
    rows = report["rows"]
    report.update(observed_coverage=_ratio(len(observed), rows), expected_coverage=_ratio(len(expected), rows),
                  baseline_agreement=_ratio(agreed, observed_total),
                  baseline_correctness=_ratio(partition["still_correct"] + partition["regressed"], paired),
                  candidate_correctness=_ratio(partition["still_correct"] + partition["corrected"], paired),
                  paired=paired, outcomes=partition, labeled_indeterminate=len(expected) - paired,
                  candidate_errors=candidate_errors, changed_without_label=changed_without_label)


def _verdict(report, plan):
    rules = plan["requirements"]
    violations, missing = [], list(report.get("insufficient", []))
    if report["status"] == "FAIL":
        violations.append("declared_checks")
    if report["incomplete"]:
        missing.append("declared_checks")
    for kind in ("observed", "expected"):
        if plan[kind] is not None and not report[kind + "_coverage"]["count"]:
            missing.append("empty_" + kind)
    agreement = report["baseline_agreement"]
    if rules["require_baseline_agreement"]:
        if agreement["count"] < agreement["total"]:
            violations.append("baseline_disagreement")
        if not agreement["total"] or agreement["total"] < report["rows"]:
            missing.append("baseline_agreement")
    if rules["require_changed_labels"] and report["changed_without_label"]:
        missing.append("changed_labels")
    if report["paired"] < rules["min_evaluated"]:
        missing.append("min_evaluated")
    if not report["paired"] and (rules["require_changed_labels"] or any(rules[k] is not None for k in LIMITS)):
        missing.append("paired_decisions")
    for key, count in (("max_new_regressions", report["outcomes"]["regressed"]),
                       ("max_candidate_errors", report["candidate_errors"])):
        if rules[key] is not None and count > rules[key]:
            violations.append(key)
    status = "FAIL" if violations else "INSUFFICIENT" if missing else "PASS_REQUIREMENTS"
    report.update(mode="evaluation", declared_status=report["status"], status=status, incomplete=bool(missing),
                  requirements=rules, violations=violations, insufficient=missing)
    return report, 1 if violations else 3 if missing else 0


def score_predictions(plan, report, predictions, files, id_column, context, explain, traces=None):
    observed, report["observed_provenance"] = _labels(
        files["observed"], "observed", id_column, dict(context, workflow_revision=plan["workflow_revision"]),
        predictions)
    expected, report["expected_provenance"] = _labels(
        files["expected"], "expected", id_column, dict(context, business_revision=plan["business_revision"]),
        predictions)
    _score(report, predictions, observed, expected, explain, traces)
    return _verdict(report, plan)


def evaluate(path, *, override=None, explain=None, traces=None):
    plan = configuration(path)
    folder = path.resolve().parent
    run, base, spec, data = snapshot.load_run(local_file(folder, plan["run"]))
    check_identity(spec["id"])
    for name, field in spec["fields"].items():
        check_feature(name)
        check_feature(field["column"])
    files = {k: local_file(folder, plan[k]) if plan[k] is not None else None for k in ("observed", "expected")}
    for file in files.values():
        require(file is None or not data.samefile(file), "keep evidence separate from snapshot data")

    # Finish both policies and all declared checks before reading either evidence file.
    predictions = {}
    report, _ = snapshot.compare_run(run, base, spec, data, check=True, override=override,
                                     explain=explain, predictions=predictions, traces=traces)
    require(all("@" not in token for token in predictions), "use opaque record IDs without @, never email addresses")
    context = dict(source=spec["source"], as_of=run["as_of"], entry_context=plan["entry_context"],
                   snapshot_sha256=_digest(data))
    return score_predictions(plan, report, predictions, files, spec["id"], context, explain, traces)
