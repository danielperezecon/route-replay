"""R4B: explain repeated visits and delayed evidence without changing the historical run."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from route_replay import cli, evaluation, history
from test_timed import EmbeddedData


class HistoricalReport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'fictional visits'
        shutil.copytree(Path(__file__).with_name('examples') / 'history', self.root)
        self.output = self.root / 'report.html'

    def edit(self, name, **updates):
        path = self.root / (name + '.json')
        path.write_text(json.dumps(dict(json.loads(path.read_bytes()), **updates)))

    def two_visits(self):
        self.edit('visits', expected_events=2, expected_ids=['V-01', 'V-02'])
        for name in ('visits', 'actions', 'reviews'):
            path = self.root / (name + '.csv')
            lines = path.read_bytes().splitlines(keepends=True)[:3]
            if name == 'visits':
                lines[1] = lines[1].replace(b'199', b'205')
                lines[2] = lines[2].replace(b'02T09:05', b'01T09:10')
            path.write_bytes(b''.join(lines))
        self.edit('protections', max_changed=2, assertions=[dict(
            id='large', when=[['employees', 'gte', 210]], must_route='TEAM:ENTERPRISE')])
        self.edit('evaluation', requirements=dict(require_baseline_agreement=True, require_changed_labels=True,
                  min_evaluated=1, max_new_regressions=0, max_candidate_errors=None))

    def invoke(self, name, *args):
        command = 'evaluate' if name == 'evaluation' else 'replay'
        parser = cli.Parser()
        cli.history_commands(parser)
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.run_history(parser.parse_args([command, str(self.root / (name + '.json')), *map(str, args)]))
        return code, out.getvalue(), err.getvalue()

    def generate(self, name, code, *args):
        plain = self.invoke(name, *args)
        self.assertEqual(plain[0], code, plain[2])
        self.assertEqual(self.invoke(name, *args, '--html', self.output), plain)
        parser = EmbeddedData()
        parser.feed(self.output.read_text(encoding='utf-8'))
        parser.close()
        self.output.unlink()
        view = json.loads(parser.payload)
        self.assertEqual((view['exit'], view['status']), (code, json.loads(plain[1])['status']))
        return view

    def test_tied_score_and_missing_review_follow_visit_keys_not_file_order(self):
        self.two_visits()
        for name in ('reviews', 'visits', 'actions'):
            path = self.root / (name + '.csv')
            header, a, b = path.read_bytes().splitlines(keepends=True)
            path.write_bytes(header + b + a)
            view = self.generate('evaluation', 1, '--explain', '2')
            self.assertEqual((view['agreed'], view['before'], view['after'], view['paired']), (2, 1, 1, 2))
            self.assertEqual((view['wrong'], view['fixed'], view['persistent']), (1, 1, 0))
            first, second = view['rows']
            self.assertEqual((first['state'], second['state']), ('regressed', 'corrected'))
            self.assertEqual((first['offset'], second['offset']), (0, 300))
            self.assertEqual(first['entity'], second['entity'])
            self.assertEqual(first['next'], second['number'])
            self.assertEqual(second['fields'][1]['changedSince'], first['number'])
            self.assertEqual(first['number'], 1 if name == 'reviews' else 2)
            self.assertEqual(first['review'], first['current'])
            self.assertEqual(second['review'], second['proposed'])
        reviews = self.root / 'reviews.csv'
        header, second_review, first_review = reviews.read_bytes().splitlines(keepends=True)
        reviews.write_bytes(header + second_review)
        partial = self.generate('evaluation', 3)
        self.assertEqual((partial['after'], partial['paired'], partial['reviewed'], partial['total']), (1, 1, 1, 2))
        self.assertEqual((partial['rows'][0]['state'], partial['rows'][0]['review']), ('unreviewed', 'Missing'))
        for old, new in zip(view['rows'], partial['rows']):
            for key in ('number', 'current', 'proposed'):
                self.assertEqual(old[key], new[key])
        reviews.write_bytes(header + second_review + first_review.replace(b'V-01', b'V-99'))
        self.assertEqual(self.invoke('evaluation', '--html', self.output)[:2], (2, ''))
        self.assertFalse(self.output.exists())

    def test_one_routing_and_scoring_pass_with_override(self):
        self.two_visits()
        policy = self.root / 'cutoff.json'
        policy.write_bytes((self.root / 'candidate.json').read_bytes().replace(b'200', b'210'))
        with patch.object(history, 'decide', wraps=history.decide) as decide, \
             patch.object(evaluation, '_score', wraps=evaluation._score) as score:
            code, out, err = self.invoke('evaluation', '--candidate', policy, '--html', self.output, '--explain', 2)
        self.assertEqual((code, err, decide.call_count, score.call_count), (0, '', 4, 1))
        self.assertEqual(json.loads(out)['candidate_correctness']['count'], 2)
        self.assertTrue(self.output.is_file())

    def test_newest_effective_version_wins_not_last_delivery(self):
        roster = self.root / 'read-events.csv'
        head, first, _, last = roster.read_bytes().splitlines(keepends=True)
        roster.write_bytes(head + first + last)
        self.edit('observed', expected_events=2)
        policy = self.root / 'candidate.json'
        policy.write_bytes(policy.read_bytes().replace(b'200', b'210'))
        facts = self.root / 'observations.csv'
        original = facts.read_bytes().replace(b'199', b'205')
        for arrival, expected in [('09:07', ['stay', 'move']), ('09:03', ['move', 'move']),
                                  ('09:11', ['stay', 'stay']), ('09:05', ['unknown', 'move'])]:
            facts.write_bytes(original.replace(b'09:07', arrival.encode()))
            view = self.generate('observed', 3 if arrival == '09:05' else 0, '--cases', 2)
            a, b = sorted(view['rows'], key=lambda row: row['number'])
            self.assertEqual([a['state'], b['state']], expected)
            if arrival == '09:07':
                self.assertEqual(view['rows'][0]['number'], 2)
                self.assertEqual(a['fields'][1]['later'], [[-180, 120], [-240, 240]])
                self.assertEqual(b['fields'][1]['selected'], [-480, -180])
                self.assertEqual(b['fields'][1]['older'], [-540, -60])
            if arrival == '09:11':
                self.assertNotEqual(a['current'], b['current'])
                self.assertEqual(b['fields'][1]['later'], [[-480, 60]])
            if arrival == '09:05':
                self.assertEqual(a['fields'][1]['state'], 'cutoff_tie')
                self.assertNotIn('selected', a['fields'][1])

    def test_unresolved_versions_keep_both_clocks_without_a_selection(self):
        facts = self.root / 'observations.csv'
        header, market, _, first, second = facts.read_bytes().splitlines(keepends=True)
        for version, clocks in [(first.replace(b'09:07', b'09:05'), [-180, 0]),
                                (first.replace(b'09:07', b'09:03').replace(b'09:02', b'09:05'), [0, -120])]:
            facts.write_bytes(header + market + version)
            view = self.generate('observed', 3)
            field = view['rows'][0]['fields'][1]
            self.assertEqual(field['unresolved'], [clocks])
            self.assertNotIn('selected', field)
        facts.write_bytes(header + market + first + second.replace(b'09:01', b'09:02'))
        view = self.generate('observed', 3)
        field = next(row for row in view['rows'] if row['number'] == 3)['fields'][1]
        self.assertEqual(field['state'], 'unordered_changes')
        self.assertEqual(field['unresolved'], [[-480, -180], [-480, -60]])
        self.assertNotIn('selected', field)

    def test_crm_estimate_review_route_and_absent_identity(self):
        view = self.generate('hubspot', 3)
        self.assertEqual((view['mode'], view['entities'], view['total']), ('crm_proxy', 5, 6))
        self.assertEqual((view['changed'], view['unchanged'], view['unknown']), (1, 3, 2))
        self.assertEqual(view['rows'][0]['state'], 'unknown')
        review = next(row for row in view['rows'] if row['number'] == 5)
        self.assertEqual((review['state'], review['fields'][1]['state']), ('stay', 'confirmed_clear'))
        self.assertTrue(review['alerts'])
        self.assertNotIn('selected', review['fields'][1])
        self.assertIsNone(self.generate('forms', 0)['entities'])
        self.edit('evaluation', run='hubspot.json')
        unscored = self.generate('evaluation', 3)
        self.assertTrue(unscored['gaps'])
        self.assertNotIn('paired', unscored)

    def test_concurrent_budget_failure_and_missing_review(self):
        self.two_visits()
        self.edit('protections', max_changed=0)
        self.edit('evaluation', expected=None)
        result = self.generate('evaluation', 1)
        self.assertEqual((result['missing'], result['paired']), (2, 0))
        self.assertTrue(result['failures'])
        self.assertTrue(result['gaps'])

    def test_private_export_and_collision(self):
        path = self.root / 'visits.csv'
        path.write_bytes(path.read_bytes().replace(b'C-100', b'</script><script>privateCanary()</script>'))
        self.assertEqual(self.invoke('evaluation', '--html', self.output)[0], 0)
        content = self.output.read_bytes()
        for token in (b'privateCanary', b'V-01', b'2026-12', b'segment_v7', b'ENTERPRISE', b'fictional visits',
                      b'Employees', b'verified_empty', b'Portugal', b'215'):
            self.assertNotIn(token, content)
        self.assertEqual(self.invoke('observed', '--html', self.output)[:2], (2, ''))
        self.assertEqual(self.output.read_bytes(), content)
