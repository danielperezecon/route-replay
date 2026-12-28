"""R3C2 acceptance: score frozen fictional visits, not entities or current owners."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from history import compare, evaluate
from snapshot_io import Invalid


ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / 'examples/history'


class HistoricalEvaluation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / 'private trial'
        shutil.copytree(EXAMPLES, self.folder)
        self.plan = self.folder / 'evaluation.json'

    def edit(self, name, change):
        path = self.folder / name
        if path.suffix == '.json':
            value = json.loads(path.read_bytes())
            change(value)
            path.write_text(json.dumps(value), encoding='utf-8')
        else:
            with path.open(newline='', encoding='utf-8') as stream:
                rows = list(csv.reader(stream))
            change(rows)
            with path.open('w', newline='', encoding='utf-8') as stream:
                csv.writer(stream).writerows(rows)

    def cell(self, file, row, column, value):
        def replace(rows):
            rows[row][column] = value
        self.edit(file, replace)

    def threshold(self, name, size):
        self.edit(name, lambda policy: policy['rules'][-1].update(when=[['employees', 'gte', size]]))

    def test_equal_scores_hide_a_new_error_or_a_persistent_one(self):
        for size, code, score, fixed, new, preserved, remaining in (
                (250, 0, 4, 0, 0, 4, 2), (200, 0, 6, 2, 0, 4, 0),
                (199, 1, 5, 2, 1, 3, 0), (201, 0, 5, 1, 0, 4, 1)):
            with self.subTest(size=size):
                self.threshold('candidate.json', size)
                report, status = evaluate(self.plan)
                self.assertEqual((status, report['events'], report['unique_entities']), (code, 6, 5))
                self.assertEqual(report['baseline_correctness'], dict(count=4, total=6, rate=4/6))
                self.assertEqual(report['candidate_correctness'], dict(count=score, total=6, rate=score/6))
                self.assertEqual(report['outcomes'], dict(corrected=fixed, regressed=new,
                                                         still_correct=preserved, still_incorrect=remaining))
                self.assertEqual(report['violations'], ['max_new_regressions'] if new else [])
        self.edit(self.plan, lambda p: p['requirements'].update(max_candidate_errors=0))
        strict, status = evaluate(self.plan, explain=4)
        self.assertEqual((status, strict['violations']), (1, ['max_candidate_errors']))
        self.assertEqual(strict['explain']['business_outcome'], 'still_incorrect')

    def test_independent_orders_keep_both_visits_and_their_own_decisions(self):
        for file, shift in [('visits.csv', 1), ('actions.csv', 2), ('reviews.csv', 3)]:
            def rotate(rows):
                rows[1:] = rows[1 + shift:] + rows[1:1 + shift]
            self.edit(file, rotate)
        first, status = evaluate(self.plan, explain=6)
        second, _ = evaluate(self.plan, explain=1)
        self.assertEqual((status, first['baseline_agreement']), (0, dict(count=6, total=6, rate=1)))
        self.assertEqual(first['explain']['business_outcome'], 'still_correct')
        self.assertEqual(second['explain']['business_outcome'], 'corrected')

    def test_duplicate_foreign_and_ambiguous_keys_are_invalid(self):
        for file in ('visits.csv', 'actions.csv', 'reviews.csv'):
            self.cell(file, 2, 0, 'V-01')
            with self.subTest(file=file), self.assertRaises(Invalid):
                evaluate(self.plan)
            shutil.copyfile(EXAMPLES / file, self.folder / file)
        for bad in ('V-07', 'v-02', 'C-100'):
            self.cell('reviews.csv', 2, 0, bad)
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                evaluate(self.plan)
        shutil.copyfile(EXAMPLES / 'reviews.csv', self.folder / 'reviews.csv')
        self.cell('actions.csv', 0, 0, 'Record ID')
        with self.assertRaises(Invalid):
            evaluate(self.plan)

    def test_matching_files_cannot_turn_positions_or_entities_into_attempt_keys(self):
        for heading in ('Account ID', 'HubSpot Record ID', 'hs_object_id', 'Salesforce Lead ID',
                        'Row Order', 'Row Num', 'File Line Number', 'Attempt Position'):
            self.edit('visits.json', lambda m: m['events'].update(event=heading))
            for file in ('visits.csv', 'actions.csv', 'reviews.csv'):
                self.cell(file, 0, 0, heading)
            with self.subTest(heading=heading), self.assertRaises(Invalid):
                evaluate(self.plan)

    def test_explicit_decision_labels_cannot_be_features(self):
        def add_actions(rows):
            rows[0].append('Segment')
            for row, action in zip(rows[1:], ('SMB', 'SMB', 'PT', 'SMB', 'SMB', 'ENTERPRISE')):
                row.append(action)

        self.edit('visits.csv', add_actions)
        for label in ('Recorded Decision', 'Reviewed Decision', 'Native Routing Action'):
            for alias, heading in [('segment', label), (label.replace(' ', '_'), 'Segment')]:
                def map_result(spec):
                    spec['fields'][alias] = dict(column=heading, type='enum',
                                                 values={'SMB': 'SMB', 'PT': 'PT', 'ENTERPRISE': 'ENTERPRISE'})

                shutil.copyfile(EXAMPLES / 'capture-map.json', self.folder / 'capture-map.json')
                self.edit('capture-map.json', map_result)
                self.cell('visits.csv', 0, -1, heading)
                self.edit('candidate.json', lambda p: p['rules'][-1].update(when=[[alias, 'eq', 'ENTERPRISE']]))
                with self.subTest(alias=alias, heading=heading), self.assertRaises(Invalid):
                    evaluate(self.plan)

    def test_membership_is_stronger_than_a_matching_total(self):
        def substitute(manifest):
            manifest['expected_ids'][0] = 'V-07'
        self.edit('visits.json', substitute)
        report, status = evaluate(self.plan)
        self.assertEqual((status, report['missing_attempts'], report['extra_attempts']), (3, 1, 1))
        self.edit('visits.json', lambda m: m.pop('expected_ids'))
        report, status = evaluate(self.plan)
        self.assertEqual((status, report['cohort'], report['insufficient']),
                         (3, 'matches_count_only', ['attempt_membership']))

    def test_each_source_is_bound_to_attempt_scope_and_revision(self):
        for file, column in [('visits.csv', 'Revision'), ('actions.csv', 'workflow_revision'),
                             ('reviews.csv', 'workflow_revision'), ('reviews.csv', 'business_revision'),
                             ('reviews.csv', 'decision_until'), ('actions.csv', 'entry_context')]:
            def mismatch(rows):
                rows[2][rows[0].index(column)] = 'other'
            self.edit(file, mismatch)
            with self.subTest(file=file, column=column), self.assertRaises(Invalid):
                evaluate(self.plan)
            shutil.copyfile(EXAMPLES / file, self.folder / file)
        self.edit(self.plan, lambda p: p.update(workflow_revision='other'))
        with self.assertRaises(Invalid):
            evaluate(self.plan)

    def test_missing_review_on_a_move_is_not_a_sixth_success(self):
        self.edit('reviews.csv', lambda rows: rows.pop(2))
        report, status = evaluate(self.plan, explain=2)
        self.assertEqual((status, report['changed_without_label'], report['paired']), (3, 1, 5))
        self.assertIn('changed_labels', report['insufficient'])
        self.assertEqual(report['expected_coverage'], dict(count=5, total=6, rate=5/6))
        self.assertEqual(report['candidate_correctness'], dict(count=5, total=5, rate=1))
        self.assertIsNone(report['explain']['business_outcome'])

    def test_empty_files_have_no_rates(self):
        def headings_only(rows):
            del rows[1:]
        for name in ('visits.csv', 'reviews.csv', 'actions.csv'):
            self.edit(name, headings_only)
        self.edit('visits.json', lambda m: m.update(expected_events=0, expected_ids=[]))
        report, status = evaluate(self.plan)
        self.assertEqual((status, report['events'], report['paired']), (3, 0, 0))
        for key in ('baseline_agreement', 'expected_coverage', 'candidate_correctness'):
            self.assertEqual(report[key], dict(count=0, total=0, rate=None))

    def test_baseline_mistranslation_fails_despite_perfect_proposal_and_gaps(self):
        self.threshold('current.json', 251)
        self.edit('actions.csv', lambda rows: rows.pop(1))
        report, status = evaluate(self.plan)
        self.assertEqual((status, report['violations'], report['insufficient']),
                         (1, ['baseline_disagreement'], ['baseline_agreement']))
        self.assertEqual(report['baseline_agreement'], dict(count=4, total=5, rate=4/5))
        self.assertEqual(report['candidate_correctness']['count'], 6)

    def test_a_correct_proposal_still_respects_the_movement_budget(self):
        self.edit('protections.json', lambda p: p.update(max_changed=1))
        result, status = evaluate(self.plan)
        self.assertEqual((status, result['changed'], result['violations']), (1, 2, ['declared_checks']))

    def test_protection_distinguishes_new_from_existing_violations_without_labels(self):
        self.edit(self.plan, lambda p: p.update(observed=None, expected=None))
        for policy, old, new in [('candidate.json', 0, 1), ('current.json', 1, 0)]:
            self.edit(policy, lambda p: p['rules'].reverse())
            result, status = evaluate(self.plan)
            self.assertEqual((status, result['violations']), (1, ['declared_checks']))
            self.assertEqual(result['assertions']['portugal'], dict(matched=1, unknown=0,
                             baseline_violations=old, candidate_violations=1, new_violations=new))

    def test_later_capture_and_either_label_cannot_rewrite_first_prediction(self):
        original = compare(self.folder / 'visits.json', explain=1)[0]['explain']
        for file, row, column, value in [('visits.csv', 2, -1, '310'), ('actions.csv', 1, 1, 'KEEP'),
                                         ('reviews.csv', 1, 1, 'SUPPRESS')]:
            self.cell(file, row, column, value)
            detail = evaluate(self.plan, explain=1)[0]['explain']
            self.assertEqual({k: detail[k] for k in original}, original)
        self.assertEqual((detail['observed'], detail['expected']), ('KEEP', 'SUPPRESS'))

    def test_ambiguous_blank_is_not_a_review_action(self):
        for file in ('actions.csv', 'reviews.csv'):
            self.cell(file, 5, 1, 'REVIEW')
        for raw, code, paired, outcome in [('', 3, 5, None), ('[CLEARED]', 0, 6, 'still_correct')]:
            self.cell('visits.csv', 5, -1, raw)
            report, status = evaluate(self.plan, explain=5)
            self.assertEqual((status, report['paired'], report['explain']['business_outcome']), (code, paired, outcome))
            self.assertEqual(report['labeled_indeterminate'], 6 - paired)

    def test_only_captures_with_revision_get_scores(self):
        self.edit('visits.json', lambda m: m['events'].update(revision=None))
        for run in ('hubspot.json', 'observed.json', 'forms.json', 'visits.json'):
            self.edit(self.plan, lambda p: p.update(run=run))
            report, status = evaluate(self.plan)
            self.assertEqual((status, report['status'], report['release_approval']), (3, 'INSUFFICIENT', False))
            self.assertNotIn('paired', report)

    def test_cli_override_and_private_diagnostics(self):
        shutil.copyfile(self.folder / 'candidate.json', self.folder / 'lower.json')
        self.threshold('lower.json', 199)
        self.cell('visits.csv', 1, 1, 'C-PRIVATE-100')
        for code, policy in [(0, 'candidate.json'), (1, 'lower.json'), (2, 'lower.json')]:
            proc = subprocess.run([sys.executable, '-B', ROOT / 'history.py', 'evaluate', self.plan,
                                   '--candidate', policy, '--explain', '1'],
                                  cwd=self.folder, capture_output=True, timeout=5, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            for private in ('V-01', 'C-PRIVATE-100', 'segment_v7', 'private trial', 'fiction.invalid', 'Traceback'):
                self.assertNotIn(private, proc.stdout + proc.stderr)
            if code == 0:
                self.assertFalse(json.loads(proc.stdout)['release_approval'])
            elif code == 1:
                self.assertEqual(json.loads(proc.stdout)['explain']['business_outcome'], 'regressed')
                self.cell('actions.csv', 1, 0, 'private@fiction.invalid')
            else:
                self.assertEqual(proc.stdout, '')
                self.assertIn('Invalid', proc.stderr)
