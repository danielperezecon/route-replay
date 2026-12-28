"""Audit, replay or evaluate historical routing locally. See HISTORY.md."""
from collections import Counter

from . import evaluation
from .history_io import Inputs, check_evaluation_roles
from .snapshot import (UNAVAILABLE, UNKNOWN, assertion_counts, audit_assertion, decide, declared_status,
                       load_checks, load_policy)
from .snapshot_io import local_file, require, table


def inspect(path, sep, headers):
    with table(path, sep, positional=True) as (names, rows):
        report = dict(columns=len(names), records=sum(1 for _ in rows))
        if headers:
            report['private_headers'] = dict(enumerate(names, 1))
        return report, 0 if report['records'] else 3


def compare(path, *, audit=False, require_captured=False, cases=0, explain=None, traces=None):
    require(0 <= cases <= 100, 'request up to 100 cases')
    return _replay(Inputs(path, timing=traces is not None), audit=audit, require_captured=require_captured,
                   cases=cases, explain=explain, traces=traces)


def _replay(data, *, audit=False, require_captured=False, cases=0, explain=None,
            override=None, checks=None, predictions=None, traces=None):
    run = data.run
    events = run['events']
    before = load_policy(local_file(data.folder, run['baseline']), data.fields)
    after = load_policy(override or local_file(data.folder, run['candidate']), data.fields)
    assertions, counts = assertion_counts(checks)
    coverage = {name: Counter() for name in data.fields}
    blocked, gaps, moves = Counter(), Counter(), Counter()
    entities, keys = set(), set()
    samples = []
    n = unresolved = 0
    report = {}
    if traces is not None:
        from .history_report import TraceBuilder
        builder = TraceBuilder(data, before, after)
    for attempt in data.attempts():
        n = attempt.number
        entities.add(attempt.entity)
        if attempt.key is not None:
            keys.add(attempt.key)
        for name, reason in attempt.reasons.items():
            coverage[name][reason] += 1
            if attempt.values[name] is UNAVAILABLE:
                gaps[reason] += 1
        missing = set()
        left, a = decide(before, attempt.values, blocked=missing)
        right, b = decide(after, attempt.values, blocked=missing)
        if predictions is not None:
            predictions[attempt.key] = a, b
        if traces is not None:
            trace = builder.attempt(attempt, left, a, right, b, missing)
            traces.append(trace)
        for index, assertion in enumerate(assertions, 1):
            issue = audit_assertion(assertion, counts[assertion['id']], attempt.values, a, b)
            if traces is not None and issue:
                trace['protections'].append((index, issue))
        if UNKNOWN in (a, b):
            unresolved += 1
            blocked.update({attempt.reasons[k] for k in missing})
        elif a != b:
            moves[a, b] += 1
        if not audit:
            if len(samples) < cases and (missing or a != b):
                samples.append(dict(event_number=n, baseline=a, candidate=b))
            if explain == n:
                report['explain'] = dict(event_number=n, baseline=a, candidate=b, baseline_rule=left,
                                         candidate_rule=right, blocked_fields=sorted(missing),
                                         field_states=attempt.reasons)
    require(explain is None or 'explain' in report, 'select an existing 1-based data record')
    stats = data.counts
    if data.join:
        stats['unjoined_field_series'] = sum(entity not in entities for entity, _ in data.index)
    size = run['expected_events']
    cohort = 'unverified' if size is None else 'matches_count_only' if size == n else 'mismatch'
    if data.expected is not None:
        report.update(missing_attempts=len(data.expected - keys), extra_attempts=len(keys - data.expected))
        if keys != data.expected:
            cohort = 'mismatch'
        elif cohort == 'matches_count_only':
            cohort = 'matches_ids'
    unmet = require_captured and (data.mode != 'captured' or not events['revision'] or size is None)
    incomplete = (not n or unresolved or unmet or cohort in ('unverified', 'mismatch') or
                  any(stats[k] for k in ('chain_discontinuities', 'excluded_deleted', 'other_fields')))
    report.update(v=1, mode=data.mode, source=data.spec['source'], events=n,
                  unique_entities=len(entities) if events['entity'] else None,
                  key='source' if events['event'] else 'file_ordinal_only', cohort=cohort,
                  revision_check='column' if events['revision'] else 'operator_declared',
                  bucket=run['precision'], comparable=n - unresolved, indeterminate=unresolved,
                  field_coverage=coverage, field_gaps=gaps, blocking_reasons=blocked, history_counts=stats,
                  require_captured_unmet=unmet, release_approval=False,
                  status='INSUFFICIENT' if incomplete else 'DESCRIPTIVE_ONLY')
    if data.mode == 'crm_proxy':
        report['availability_assumption'] = 'instant_at_crm_update_not_measured'
    if not audit:
        changed = sum(moves.values())
        report.update(changed=changed, unchanged=n - unresolved - changed,
                      moves=[dict(before=a, after=b, count=count) for (a, b), count in sorted(moves.items())])
        if cases:
            report['changed_or_unknown_sample'] = samples
    if checks:
        report.update(rows=n, history_mode=data.mode)
        if cohort != 'matches_ids':
            report['insufficient'] = ['attempt_membership']
        return declared_status(report, checks, counts)
    return report, 3 if incomplete else 0


def evaluate(path, *, override=None, explain=None, traces=None):
    plan = evaluation.configuration(path, historical=True)
    folder = path.resolve().parent
    data = Inputs(local_file(folder, plan['run']), timing=traces is not None)
    run = data.run
    events = run['events']
    if data.mode != 'captured' or not events['revision']:
        report, _ = _replay(data, require_captured=True, override=override, explain=explain, traces=traces)
        report.update(insufficient=['captured_with_revision'], incomplete=True)
        return report, 3
    require(run['revision'] == plan['workflow_revision'], 'workflow revision must match the captured run')
    check_evaluation_roles(events['event'], data.fields)
    checks = load_checks(local_file(folder, plan['checks']), data.fields)
    files = {k: local_file(folder, plan[k]) if plan[k] is not None else None for k in ('observed', 'expected')}
    sources = [local_file(data.folder, events['file'])]
    for file in files.values():
        if file is not None:
            require(not any(file.samefile(other) for other in sources), 'use separate attempt and evidence files')
            sources.append(file)

    # Complete every attempt (including re-entry) before either label stream becomes visible.
    predictions = {}
    report, _ = _replay(data, require_captured=True, override=override, explain=explain,
                        checks=checks, predictions=predictions, traces=traces)
    context = dict(source=data.spec['source'], entry_context=plan['entry_context'],
                   workflow_revision=run['revision'], decision_from=run['decision_from'], decision_until=run['window'][1])
    return evaluation.score_predictions(plan, report, predictions, files, events['event'], context, explain, traces)
