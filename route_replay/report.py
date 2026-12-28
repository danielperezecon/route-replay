"""Project a finished run onto a private, one-run viewer."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .snapshot import UNKNOWN
from .snapshot_io import Invalid


def decision_rows(traces, report):
    aliases = {}

    def route(value):
        if value is None:
            return 'Missing'
        if value == UNKNOWN:
            return 'Unknown'
        return aliases.setdefault(value, f'Route {len(aliases) + 1}')

    def reason(position, value):
        if value == UNKNOWN:
            return f'Rule {position} lacked input; routing stopped.'
        if position is None:
            return 'Default: no rule matched.'
        return f'Rule {position} matched first.'

    failed = report.get('violations', [])
    gaps = report.get('insufficient', [])
    for t in traces:
        before, after = t['baseline'], t['candidate']
        unresolved = UNKNOWN in (before, after)
        changed = not unresolved and before != after
        row = dict(number=t['record'], current=route(before), proposed=route(after), changed=changed,
                   currentReason=reason(t['current_rule'], before), proposedReason=reason(t['proposed_rule'], after))
        if 'business_outcome' not in t:
            row.update(state='unknown' if unresolved else 'move' if changed else 'stay',
                       priority=0 if unresolved else 1 if changed else 2, alerts=[])
            yield row
            continue
        state = t['business_outcome'] or ('unknown' if unresolved else 'unreviewed')
        alerts = [f'Protection {n}: {issue}.' for n, issue in t['protections']]
        if t['baseline_agrees'] is False:
            alerts.append('The current decision differs from the logged action.')
        if unresolved and t['candidate_error']:
            alerts.append('The proposal is wrong even though the current decision is unknown.')

        # Put records behind actual failures ahead of waived errors or optional evidence.
        if state == 'regressed' and ('max_new_regressions' in failed or 'max_candidate_errors' in failed):
            priority = 0
        elif (any(issue == 'violation' for _, issue in t['protections'])
              or (t['candidate_error'] and 'max_candidate_errors' in failed)
              or (t['baseline_agrees'] is False and 'baseline_disagreement' in failed)):
            priority = 1
        elif changed and (report['changed'] > report['max_changed']
                          or (state == 'unreviewed' and 'changed_labels' in gaps)):
            # A budget breach concerns the whole set of moves, not a particular assignment.
            priority = 2
        elif (unresolved or t['protections'] or (t['baseline_agrees'] is None and 'baseline_agreement' in gaps)
              or (t['expected'] is None and 'min_evaluated' in gaps)):
            priority = 3
        elif state == 'regressed':
            priority = 4
        elif changed and state == 'unreviewed':
            priority = 5
        elif t['candidate_error'] or alerts:
            priority = 6
        else:
            priority = 7 if changed else 8
        row.update(logged=route(t['observed']), review=route(t['expected']), alerts=alerts,
                   state=state, priority=priority, blanks=t.get('blanks'))
        yield row


def _checks(report, unit):
    rules = report['requirements']
    agreement = report['baseline_agreement']
    mismatches = agreement['total'] - agreement['count']
    budget = report['max_changed']
    protections = list(report['assertions'].values())
    failures, gaps = [], []
    if 'declared_checks' in report['violations']:
        if report['changed'] > budget:
            failures.append(f"Changes exceed the limit of {budget}.")
        if any(p['candidate_violations'] for p in protections):
            failures.append('The proposal violates a protected assignment.')
    if 'baseline_disagreement' in report['violations']:
        failures.append('The current rule disagrees with logged actions.')
    if 'max_new_regressions' in report['violations']:
        failures.append(f"New errors exceed the limit of {rules['max_new_regressions']}.")
    if 'max_candidate_errors' in report['violations']:
        failures.append(f"Proposed errors exceed the limit of {rules['max_candidate_errors']}.")
    if 'declared_checks' in report['insufficient']:
        if not report['rows']:
            gaps.append('The snapshot has no records.' if unit == 'record' else 'The roster has no attempts.')
        if report['indeterminate']:
            gaps.append('Some decisions lack required input.')
        if any(not p['matched'] or p['unknown'] for p in protections):
            gaps.append('Some protections have no matches or unresolved checks.')
    messages = {
        'attempt_membership': 'The roster does not verify exact attempt membership.',
        'empty_observed': 'The supplied action log is empty.',
        'empty_expected': 'The supplied review file is empty.',
        'baseline_agreement': 'Not every current decision can be checked against a logged action.',
        'changed_labels': 'Not every changed assignment has a review.',
        'min_evaluated': f"Fewer than {rules['min_evaluated']} {unit}s have reviews and two known decisions.",
        'paired_decisions': f'No {unit} has a review and two known decisions.',
    }
    gaps.extend(messages[key] for key in report['insufficient'] if key in messages)

    def cap(key):
        return 'no limit' if rules[key] is None else f"limit {rules[key]}"

    def requirement(key):
        return 'required' if rules[key] else 'optional'

    checks = [f"Changes: {report['changed']} · limit {budget}",
              f"New errors: {report['outcomes']['regressed']} · {cap('max_new_regressions')}",
              f"Known proposed errors: {report['candidate_errors']} · {cap('max_candidate_errors')}",
              f"Reviewed pairs: {report['paired']} · minimum {rules['min_evaluated']}",
              f"Review every change: {requirement('require_changed_labels')} · {report['changed_without_label']} missing",
              f"Logged agreement on every {unit}: {requirement('require_baseline_agreement')} · {mismatches} mismatches"]
    for i, p in enumerate(protections, 1):
        checks.append(f"Protection {i}: {p['matched']} matched · {p['candidate_violations']} proposed violations"
                      f" · {p['unknown']} unresolved")
    return checks, failures, gaps


def evaluation_view(report, status, traces):
    unit = 'attempt' if 'history_mode' in report else 'record'
    rows = sorted(decision_rows(traces, report), key=lambda row: row['priority'])
    checks, failures, gaps = _checks(report, unit)
    lead = rows[0] if rows else None
    if lead and lead['priority'] == 0:
        reason = f"{unit.title()} {lead['number']} was correct, but the proposal sends it away from the reviewed route."
    elif lead and lead['priority'] == 2 and not failures:
        reason = f"{unit.title()} {lead['number']} changes routes without a review, so the score leaves it out."
    elif failures or gaps:
        reason = (failures or gaps)[0]
    elif report['requirements']['max_new_regressions'] == 0:
        reason = 'No reviewed pair introduces a new error, but passing does not authorize deployment.'
    else:
        reason = 'The proposal meets the configured requirements; this does not authorize deployment.'
    return dict(status=report['status'], exit=status, reason=reason, failures=failures, gaps=gaps,
                checks=checks, rows=rows, total=report['rows'], changed=report['changed'],
                unchanged=report['unchanged'], unknown=report['indeterminate'],
                reviewed=report['expected_coverage']['count'], logged=report['observed_coverage']['count'],
                agreed=report['baseline_agreement']['count'], compared=report['baseline_agreement']['total'],
                paired=report['paired'], before=report['baseline_correctness']['count'],
                after=report['candidate_correctness']['count'], fixed=report['outcomes']['corrected'],
                wrong=report['outcomes']['regressed'], persistent=report['outcomes']['still_incorrect'],
                missing=report['changed_without_label'])


def write_report(path, report, status, traces):
    write_view(path, evaluation_view(report, status, traces))


def write_view(path, view):
    payload = json.dumps(view, allow_nan=False, separators=(',', ':'))
    try:
        template = Path(__file__).with_name('report.template.html').read_text(encoding='utf-8')
        # Publish only complete private files. A hard link refuses even a dangling destination symlink.
        output = NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False)
        try:
            with output:
                output.write(template.replace('<!--DATA-->', payload.replace('<', r'\u003c')))
            os.link(output.name, path)
        finally:
            os.unlink(output.name)
    except FileExistsError:
        raise Invalid('HTML destination already exists; choose a new file') from None
    except (OSError, ValueError):
        raise Invalid('cannot write HTML report; check the folder, permissions and hard link support') from None
