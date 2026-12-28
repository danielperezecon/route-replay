"""Compare ordered policies for one decision per record, without inferring an event history."""
from collections import Counter

from .snapshot_io import alias, config, exact, local_file, manifest, mapping, records, require


UNKNOWN = "INDETERMINATE"
UNAVAILABLE = object()  # Unlike None, absent history cannot establish even presence.


def validate_destination(value):
    require(isinstance(value, str), "expected a symbolic destination")
    if value not in ("KEEP", "SUPPRESS", "REVIEW", "NURTURE"):
        kind, _, name = value.partition(":")
        require(kind in ("TEAM", "QUEUE", "USER") and alias(name), "invalid symbolic destination")


def _predicate(clause, fields):
    require(isinstance(clause, list) and len(clause) in (2, 3), "expected a predicate array")
    name, op = clause[:2]
    require(alias(name) and name in fields, "predicate references an unmapped field")
    if op in ("present", "missing"):
        require(len(clause) == 2, "presence tests take no operand")
        return
    require(op in ("eq", "in", "gte", "lt") and len(clause) == 3, "unsupported predicate or missing operand")
    field = fields[name]
    kind = field["type"]
    require(kind == "integer" or op not in ("gte", "lt"), "only integers support gte and lt")
    operands = clause[2] if op == "in" else [clause[2]]
    require(isinstance(operands, list) and operands, "in requires a nonempty array")
    for value in operands:
        if kind == "enum":
            require(value in field["values"].values(), "use a mapped enum alias in the predicate")
        else:
            # JSON booleans must not compare as integer thresholds 0 and 1.
            require(type(value) is (int if kind == "integer" else bool), "predicate type mismatch")


def _rules(items, fields, action):
    require(isinstance(items, list) and 1 <= len(items) <= 256, "expected 1 to 256 rules or assertions")
    used = {"DEFAULT", UNKNOWN}
    for item in items:
        exact(item, "id when " + action)
        name = item["id"]
        require(alias(name) and name not in used, "invalid, reserved or repeated rule ID")
        used.add(name)
        validate_destination(item[action])
        when = item["when"]
        require(isinstance(when, list) and 1 <= len(when) <= 32, "expected 1 to 32 conditions")
        for clause in when:
            _predicate(clause, fields)


def load_policy(path, fields):
    policy = config(path, "rules default")
    validate_destination(policy["default"])
    _rules(policy["rules"], fields, "route")
    return policy


def load_checks(path, fields):
    checks = config(path, "max_changed assertions")
    budget = checks["max_changed"]
    require(type(budget) is int and budget >= 0, "max_changed must be a nonnegative integer")
    _rules(checks["assertions"], fields, "must_route")
    return checks


def _test(value, op, operand=None):
    if value is UNAVAILABLE:
        return None
    if op == "missing":
        return value is None
    if op == "present":
        return value is not None
    if value is None:
        return None
    if op == "eq":
        return value == operand
    if op == "in":
        return value in operand
    if op == "lt":
        return value < operand
    if op == "gte":
        return value >= operand
    raise ValueError("unsupported predicate")


def _matches(when, row, blocked=None):
    """A definite false rules out an AND even if an earlier term was unknown."""
    unknown = set()
    for name, *predicate in when:
        match = _test(row[name], *predicate)
        if match is False:
            return False
        if match is None:
            unknown.add(name)
    if unknown:
        if blocked is not None:
            blocked.update(unknown)
        return None
    return True


def decide(policy, row, *, blocked=None):
    for rule in policy["rules"]:
        match = _matches(rule["when"], row, blocked)
        if match is None:
            return rule["id"], UNKNOWN
        if match:
            return rule["id"], rule["route"]
    return "DEFAULT", policy["default"]


def assertion_counts(checks):
    assertions = checks["assertions"] if checks else []
    counts = {a["id"]: dict(matched=0, unknown=0, baseline_violations=0,
                            candidate_violations=0, new_violations=0) for a in assertions}
    return assertions, counts


def declared_status(report, checks, counts):
    report["incomplete"] = not report["rows"] or bool(report["indeterminate"]) or any(
        c["unknown"] or not c["matched"] for c in counts.values())
    if checks:
        report.update(assertions=counts, max_changed=checks["max_changed"])
        # A known violation remains actionable even if other rows cannot be assessed.
        if report["changed"] > checks["max_changed"] or any(c["candidate_violations"] for c in counts.values()):
            return dict(report, status="FAIL"), 1
    if report["incomplete"]:
        return dict(report, status="INSUFFICIENT"), 3
    return dict(report, status="PASS_DECLARED_CHECKS" if checks else "COMPARED"), 0


def audit_assertion(assertion, counts, row, before, after):
    applies = _matches(assertion["when"], row)
    if applies is None:
        counts["unknown"] += 1
        return "unknown"
    elif applies:
        required = assertion["must_route"]
        counts["matched"] += 1
        counts["unknown"] += UNKNOWN in (before, after)
        counts["baseline_violations"] += before not in (required, UNKNOWN)
        if after not in (required, UNKNOWN):
            counts["candidate_violations"] += 1
            counts["new_violations"] += before == required
            return "violation"
        if UNKNOWN in (before, after):
            return "unknown"


def _summarize(rows, baseline, candidate, checks, cases, explain, predictions, traces):
    assertions, counts = assertion_counts(checks)
    if traces is not None:
        positions = [{rule["id"]: i for i, rule in enumerate(policy["rules"], 1)}
                     for policy in (baseline, candidate)]
    baseline_hits, candidate_hits = Counter(), Counter()
    movements, blanks = Counter(), Counter()
    samples = []
    total = unknown = 0
    report = {}
    for total, token, row in rows:
        missing = [key for key, value in row.items() if value is None]
        blanks.update(missing)
        old_rule, before = decide(baseline, row)
        new_rule, after = decide(candidate, row)
        if predictions is not None:
            predictions[token] = before, after
        baseline_hits[UNKNOWN if before == UNKNOWN else old_rule] += 1
        candidate_hits[UNKNOWN if after == UNKNOWN else new_rule] += 1
        unresolved = UNKNOWN in (before, after)
        if unresolved:
            unknown += 1
        elif before != after:
            movements[before, after] += 1
        sample = cases and len(samples) < cases and (unresolved or before != after)
        if sample or total == explain:
            detail = dict(record=total, baseline=[old_rule, before], candidate=[new_rule, after])
            if sample:
                samples.append(detail)
            if total == explain:
                report["explain"] = dict(detail, blank_fields=sorted(missing))
        if traces is not None:
            # Rule positions are local to each policy. DEFAULT has no position.
            trace = dict(current_rule=positions[0].get(old_rule), proposed_rule=positions[1].get(new_rule),
                         blanks=len(missing), protections=[])
            traces.append(trace)
        for index, assertion in enumerate(assertions, 1):
            issue = audit_assertion(assertion, counts[assertion["id"]], row, before, after)
            if traces is not None and issue:
                trace["protections"].append((index, issue))

    require(explain is None or "explain" in report, "--explain expects an existing 1-based data record")
    changed = sum(movements.values())
    report.update(rows=total, comparable=total - unknown, indeterminate=unknown,
                  changed=changed, unchanged=total - unknown - changed,
                  blank_counts=blanks, baseline_hits=baseline_hits, candidate_hits=candidate_hits,
                  movements=[dict(before=a, after=b, count=n) for (a, b), n in sorted(movements.items())])
    if cases:
        report["changed_or_unknown_sample"] = samples
    return declared_status(report, checks, counts)


def load_run(path):
    run = manifest(path)
    folder = path.resolve().parent
    spec = mapping(local_file(folder, run["mapping"]))
    return run, folder, spec, local_file(folder, run["data"])


def compare_run(run, folder, spec, data, *, check=False, override=None, cases=None,
                explain=None, predictions=None, traces=None):
    require(cases is None or 1 <= cases <= 100, "--cases expects a number from 1 to 100")
    fields = spec["fields"]
    baseline = load_policy(local_file(folder, run["baseline"]), fields)
    candidate = load_policy(override or local_file(folder, run["candidate"]), fields)
    checks = load_checks(local_file(folder, run["checks"]), fields) if check else None
    report, status = _summarize(records(data, spec), baseline, candidate, checks, cases, explain, predictions, traces)
    report.update(v=1, mode="snapshot", source=spec["source"], as_of=run["as_of"])
    return report, status


def compare(path, *, check=False, override=None, cases=None, explain=None):
    return compare_run(*load_run(path), check=check, override=override, cases=cases, explain=explain)
