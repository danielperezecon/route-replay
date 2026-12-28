"""R4A: one private HTML view must explain, not change, a snapshot evaluation."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from route_replay import cli, evaluation, snapshot
from test_timed import EmbeddedData


class SnapshotReport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / 'fictional trial'
        shutil.copytree(Path(__file__).with_name('examples'), self.folder)
        self.plan = self.folder / 'evaluation.json'
        self.output = self.folder / 'review.html'

    def invoke(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            parser = cli.Parser()
            cli.snapshot_commands(parser)
            code = cli.run_snapshot(parser.parse_args(['evaluate', str(self.plan), *map(str, args)]))
        return code, out.getvalue(), err.getvalue()

    def generate(self, code, *args):
        plain = self.invoke(*args)
        self.assertEqual(plain[0], code, plain[2])
        self.assertEqual(self.invoke(*args, '--html', self.output), plain)
        parser = EmbeddedData()
        parser.feed(self.output.read_text(encoding='utf-8'))
        parser.close()
        view = json.loads(parser.payload)
        self.assertEqual((view['exit'], view['status']), (code, json.loads(plain[1])['status']))
        return view

    def test_equal_scores_distinguish_new_from_persistent_errors(self):
        for name, code, correct, new, persistent in [('lower', 1, 7, 1, 0), ('proposed', 0, 8, 0, 0),
                                                     ('higher', 0, 7, 0, 1)]:
            with self.subTest(candidate=name):
                self.output = self.folder / (name + '.html')
                view = self.generate(code, '--candidate', self.folder / (name + '.json'), '--explain', '4')
                self.assertEqual((view['before'], view['after'], view['paired']), (6, correct, 8))
                self.assertEqual((view['wrong'], view['persistent']), (new, persistent))
                self.assertCountEqual([row['number'] for row in view['rows']], range(1, 9))
                if new:
                    lead = view['rows'][0]
                    self.assertEqual((lead['number'], lead['state']), (3, 'regressed'))
                    self.assertEqual(lead['current'], lead['review'])
                    self.assertEqual(lead['current'], lead['logged'])
                    self.assertNotEqual(lead['proposed'], lead['review'])
                    self.assertIn('Default', lead['currentReason'])
                    self.assertIn('Rule 2', lead['proposedReason'])

    def test_html_and_explain_share_one_real_routing_and_grading_pass(self):
        with patch.object(snapshot, 'decide', wraps=snapshot.decide) as decide, \
             patch.object(evaluation, '_score', wraps=evaluation._score) as score:
            status, out, err = self.invoke('--explain', '4', '--html', self.output)
        self.assertEqual((status, err), (0, ''))
        self.assertEqual(json.loads(out)['explain']['business_outcome'], 'corrected')
        self.assertEqual((decide.call_count, score.call_count), (2 * 8, 1))
        self.assertTrue(self.output.is_file())

    def test_missing_review_excludes_the_changed_record_not_its_explanation(self):
        expected = self.folder / 'expected.csv'
        lines = expected.read_bytes().splitlines(keepends=True)
        del lines[3]
        expected.write_bytes(b''.join(lines))
        view = self.generate(3, '--candidate', self.folder / 'lower.json')
        self.assertEqual((view['after'], view['paired'], view['reviewed'], view['total']), (7, 7, 7, 8))
        lead = view['rows'][0]
        self.assertEqual((lead['number'], lead['state'], lead['review']), (3, 'unreviewed', 'Missing'))
        self.assertTrue(lead['changed'])
        self.assertEqual(view['missing'], 1)

    def test_specific_failure_opens_before_fixes_over_the_movement_budget(self):
        checks = self.folder / 'checks.json'
        config = json.loads(checks.read_bytes())
        config['max_changed'] = 1
        checks.write_text(json.dumps(config))
        plan = json.loads(self.plan.read_bytes())
        plan['requirements']['max_candidate_errors'] = 0
        protected = dict(id='small', when=[['employees', 'lt', 100]], must_route='REVIEW')
        config['assertions'].append(protected)
        observed, expected = self.folder / 'observed.csv', self.folder / 'expected.csv'

        def review_last(path):
            return path.read_bytes().replace(b'00004200008,TEAM:SMB', b'00004200008,REVIEW')

        for issue, changes in [('logged mismatch', {observed: review_last(observed)}),
                               ('protection', {checks: json.dumps(config).encode()}),
                               ('error cap', {expected: review_last(expected), self.plan: json.dumps(plan).encode()})]:
            with self.subTest(issue=issue):
                self.output = self.folder / (issue + '.html')
                originals = {path: path.read_bytes() for path in changes}
                try:
                    for path, content in changes.items():
                        path.write_bytes(content)
                    view = self.generate(1)
                    self.assertEqual(len(view['failures']), 2)
                    self.assertEqual(view['rows'][0]['number'], 8)
                finally:
                    for path, content in originals.items():
                        path.write_bytes(content)

    def test_empty_reviews_do_not_hide_budget_and_protection_failures(self):
        expected = self.folder / 'expected.csv'
        expected.write_bytes(expected.read_bytes().splitlines(keepends=True)[0])
        checks = self.folder / 'checks.json'
        config = json.loads(checks.read_bytes())
        config['max_changed'] = 1
        config['assertions'][0]['must_route'] = 'KEEP'
        checks.write_text(json.dumps(config))
        view = self.generate(1)
        self.assertEqual((view['reviewed'], view['paired'], view['missing']), (0, 0, 2))
        self.assertEqual(len(view['failures']), 2)
        self.assertTrue(any('empty' in gap for gap in view['gaps']))
        self.assertIn('Protection 1: violation.', view['rows'][0]['alerts'])

    def test_hostile_columns_and_aliases_never_reach_embedded_data(self):
        data = self.folder / 'hubspot.csv'
        mapping = self.folder / 'hubspot-map.json'
        canary = b'</script><script>privateCanary()</script>'
        for path in (data, mapping):
            path.write_bytes(path.read_bytes().replace(b'Number of employees', canary))
        data.write_bytes(data.read_bytes().replace(b'ES,199', b'ES,'))
        digest = hashlib.sha256(data.read_bytes()).hexdigest().encode()
        for kind in ('observed', 'expected'):
            labels = self.folder / (kind + '.csv')
            old = labels.read_bytes().splitlines()[1].split(b',')[-1]
            labels.write_bytes(labels.read_bytes().replace(old, digest).replace(b'SMB', b'privateTeam'))
        current = self.folder / 'current.json'
        current.write_bytes(current.read_bytes().replace(b'SMB', b'privateTeam'))
        policy = self.folder / 'proposed.json'
        policy.write_bytes(policy.read_bytes().replace(b'size', b'privateRule').replace(b'SMB', b'privateTeam'))
        view = self.generate(3, '--explain', '3')
        self.assertEqual((view['unknown'], view['paired'], view['reviewed']), (1, 7, 8))
        self.assertEqual(view['rows'][0]['state'], 'unknown')
        html = self.output.read_bytes()
        for private in (b'privateCanary', b'privateRule', b'privateTeam', b'00004200003', b'pt_stays_local',
                        b'Country/Region code', b'ENTERPRISE', b'company_v5', b'first_assignment',
                        b'fictional trial', digest):
            self.assertNotIn(private, html)

    def test_invalid_input_and_write_errors_cannot_replace_any_file(self):
        self.output.write_bytes(b'prior report')
        link = self.folder / 'linked.html'
        link.symlink_to(self.plan)
        for target in (self.output, self.plan, link, self.folder / 'hubspot.csv', self.folder / 'proposed.json'):
            original = target.read_bytes()
            code, out, err = self.invoke('--html', target)
            self.assertEqual((code, out), (2, ''))
            self.assertIn('already exists', err)
            self.assertNotIn(str(target), err)
            self.assertEqual(target.read_bytes(), original)
        self.assertTrue(link.is_symlink())
        code, out, err = self.invoke('--html', self.folder / 'missing' / 'file.html')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('cannot write HTML', err)
        self.plan.write_bytes(b'not valid JSON')
        dest = self.folder / 'invalid.html'
        self.assertEqual(self.invoke('--html', dest)[:2], (2, ''))
        self.assertFalse(dest.exists())
