"""Private historical explanations from one routing pass, never from re-scoring the roster."""
from collections import defaultdict

from .report import decision_rows, evaluation_view, write_view
from .snapshot import UNAVAILABLE, UNKNOWN


class TraceBuilder:
    def __init__(self, data, before, after):
        self.data = data
        self.entities = {}
        self.fields = {key: i for i, key in enumerate(data.fields, 1)}
        self.policies = []
        for policy in (before, after):
            rules = policy['rules']
            self.policies.append(({rule['id']: i for i, rule in enumerate(rules, 1)}, rules))

    def rule(self, policy, key, destination):
        positions, rules = self.policies[policy]
        position = positions.get(key)
        # Default implies every rule was false. A failed conjunction cannot identify a failed term.
        clauses = rules[(position or len(rules)) - 1]['when']
        if destination == UNKNOWN or len(clauses) != 1:
            return position, ''
        name, op, *_ = clauses[0]
        if op not in ('gte', 'lt'):
            if position is None:
                return position, ''
            return position, f' Field {self.fields[name]} satisfied the condition.'
        reached = (op == 'gte') == (position is not None)
        result = 'met the threshold' if reached else 'was below the threshold'
        return position, f' Field {self.fields[name]} {result}.'

    def attempt(self, attempt, left, before, right, after, missing):
        entity = None
        if attempt.entity is not None:
            entity = self.entities.setdefault(attempt.entity, len(self.entities) + 1)
        fields = []
        for key, reason in attempt.reasons.items():
            field = dict(state=reason, blocked=key in missing)
            series = self.data.index.get((attempt.entity, key))
            if series:
                field.update(series.context(attempt.cutoff, reason))
            fields.append(field)
        current, current_note = self.rule(0, left, before)
        proposed, proposed_note = self.rule(1, right, after)
        return dict(record=attempt.number, baseline=before, candidate=after, current_rule=current,
                    proposed_rule=proposed, current_note=current_note, proposed_note=proposed_note,
                    protections=[], entity=entity, cutoff=attempt.cutoff, fields=fields,
                    values=tuple(attempt.values.values()))


MODES = {
    'crm_proxy': 'CRM estimates assume immediate availability. Change times do not prove when a router read a value.',
    'observed': 'Both clocks must precede the decision. The newest effective version wins, not the last delivery.',
    'captured': 'Inputs were captured at the decision. Separate receipt times are not known.',
    'intake': 'Inputs describe the original submission, not a later workflow read.',
}


def _movement(report, status, traces):
    gaps = []
    if report['require_captured_unmet']:
        gaps.append('This run requires captured inputs, a revision column and a control total.')
    if not report['events']:
        gaps.append('The roster has no attempts.')
    if report['indeterminate']:
        gaps.append('Some attempts lack decisive evidence.')
    if report['cohort'] in ('mismatch', 'unverified'):
        gaps.append('The roster differs from its controls or lacks a control total.')
    for key, message in [('chain_discontinuities', 'Broken change sequences'),
                         ('excluded_deleted', 'Excluded deletions'), ('other_fields', 'Unmapped changes')]:
        count = report['history_counts'][key]
        if count:
            gaps.append(f'{message}: {count}.')
    rows = sorted(decision_rows(traces, report), key=lambda row: row['priority'])
    return dict(status=report['status'], exit=status, failures=[], gaps=gaps, checks=[], rows=rows,
                total=report['events'], changed=report['changed'], unchanged=report['unchanged'],
                unknown=report['indeterminate'], reason=MODES[report['mode']])


def write_history(path, report, status, traces):
    scored = 'paired' in report
    view = evaluation_view(report, status, traces) if scored else _movement(report, status, traces)
    mode = report.get('history_mode', report['mode'])
    unscored = 'captured_with_revision' in report.get('insufficient', ())
    view.update(mode=mode, modeNote=MODES[mode], entities=report['unique_entities'],
                comparable=report['comparable'], unscored=unscored)
    if unscored:
        view['reason'] = 'No evaluation scores: the run lacks captured inputs or a revision column.'
    if scored and view['wrong'] and view['fixed']:
        regression = next(row for row in view['rows'] if row['state'] == 'regressed')
        fix = next(row for row in view['rows'] if row['state'] == 'corrected')
        view['reason'] = (f"The proposal introduces an error on attempt {regression['number']} "
                          f"and fixes a mistake on attempt {fix['number']}.")
    view['checks'].append({'matches_ids': 'Attempt IDs and count match the roster controls.',
                           'matches_count_only': 'Only the count matches. It cannot verify membership.',
                           'mismatch': 'The roster does not match its controls.',
                           'unverified': 'No control total supplied.'}[report['cohort']])
    visits = defaultdict(list)
    for row in view['rows']:
        # Positions reunite the display with its own trace only after the engine's exact-key joins.
        trace = traces[row['number'] - 1]
        row.update(entity=trace['entity'], fields=trace['fields'])
        if trace['entity'] is not None:
            visits[trace['entity']].append(row)
        row['currentReason'] += trace['current_note']
        row['proposedReason'] += trace['proposed_note']
        if 'REVIEW' in (trace['baseline'], trace['candidate']):
            which = 'Both policies' if trace['baseline'] == trace['candidate'] else (
                'The current policy' if trace['baseline'] == 'REVIEW' else 'The proposal')
            row['alerts'].append(f'{which} chose manual review. This is a known route.')
    for series in visits.values():
        _link_visits(series, traces)
    write_view(path, view)


def _link_visits(series, traces):
    def trace(row):
        return traces[row['number'] - 1]

    series.sort(key=lambda row: (trace(row)['cutoff'], row['number']))
    first = trace(series[0])['cutoff']
    for i, row in enumerate(series):
        row['offset'] = int((trace(row)['cutoff'] - first).total_seconds())
        if not i:
            continue
        prior = series[i - 1]
        row['previous'] = prior['number']
        prior['next'] = row['number']
        # A tie allows navigation, not a claim about the order of changes.
        if row['offset'] == prior['offset']:
            continue
        for field, a, b in zip(row['fields'], trace(prior)['values'], trace(row)['values']):
            if a is not UNAVAILABLE and b is not UNAVAILABLE and a != b:
                field['changedSince'] = prior['number']
