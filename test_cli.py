"""First-use contract: reproduce the documented routing decisions without editing Python."""
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class FirstUse(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / 'fictional accounts'

    def cli(self, *args, status=0):
        result = subprocess.run([sys.executable, '-BS', '-m', 'route_replay', *args], cwd=ROOT,
                                capture_output=True, text=True, timeout=5)
        for private in (str(self.folder), '00004200003', 'Country/Region code', 'private@fiction.invalid',
                        'Traceback'):
            self.assertNotIn(private, result.stdout + result.stderr)
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertEqual(result.stdout, '')
            self.assertTrue(result.stderr)
        else:
            self.assertEqual(result.stderr, '')
        return result.stdout

    def test_demo_distinguishes_a_net_gain_from_a_safe_proposal(self):
        story = self.cli('demo')
        for fact in ('6/8', '199: 7/8', '201: 7/8', 'record 3', 'record 4', 'existing mistake',
                     'FAIL', '8/8', 'PASS_REQUIREMENTS', 'exits 1', 'exits 0'):
            self.assertIn(fact, story)

    def test_source_next_steps_run_from_one_directory_with_a_spaced_trial(self):
        # Onboarding requires copyable commands, not a second set of paths inferred by the reader.
        text = self.cli('init', self.folder)
        commands = [shlex.split(line.replace('$trial', str(self.folder)))
                    for line in text.splitlines() if line.strip().startswith('python3 ')]
        results = []
        for command in commands:
            self.assertEqual(command[:4], ['python3', '-B', '-m', 'route_replay'])
            results.append(json.loads(self.cli(*command[4:])))
        self.assertEqual([r.get('status') for r in results], [None, 'COMPARED', 'PASS_REQUIREMENTS'])

    def test_editing_the_cutoff_passes_protections_but_breaks_reviewed_intent(self):
        self.cli('init', self.folder)
        candidate = self.folder / 'proposed.json'
        candidate.write_text(candidate.read_text().replace('200', '199'))
        check = json.loads(self.cli('snapshot', 'check', self.folder / 'hubspot.json'))
        self.assertEqual(check['status'], 'PASS_DECLARED_CHECKS')
        score = json.loads(self.cli('snapshot', 'evaluate', self.folder / 'evaluation.json',
                                    '--explain', '3', status=1))
        self.assertEqual(score['violations'], ['max_new_regressions'])
        self.assertEqual(score['explain']['business_outcome'], 'regressed')

    def test_starters_use_the_selected_mapping_and_keep_existing_work(self):
        for name, profile in [('salesforce', 'salesforce.lead'), ('custom', 'generic.snapshot')]:
            with self.subTest(template=name):
                dest = self.folder.with_name(name)
                self.cli('init', dest, '--template', name)
                run = dest / (name + '.json')
                result = json.loads(self.cli('snapshot', 'compare', run, '--cases', '2'))
                self.assertEqual(result['source'], profile)
                self.assertEqual([r['record'] for r in result['changed_or_unknown_sample']], [4, 5])
                run.write_text('private@fiction.invalid')
                self.cli('init', dest, '--template', name, status=2)
                self.assertEqual(run.read_text(), 'private@fiction.invalid')

    def test_history_separates_unresolved_estimates_from_captured_attempts(self):
        self.assertIn('INSUFFICIENT', self.cli('demo', 'history'))
        self.cli('init', self.folder, '--template', 'history')
        replay = json.loads(self.cli('history', 'replay', self.folder / 'hubspot.json',
                                     '--explain', '6', status=3))
        self.assertEqual((replay['indeterminate'], replay['explain']['candidate']), (2, 'INDETERMINATE'))
        score = json.loads(self.cli('history', 'evaluate', self.folder / 'evaluation.json'))
        self.assertEqual((score['paired'], score['outcomes']['corrected']), (6, 2))
        self.assertFalse(score['release_approval'])

    def test_default_inspection_and_errors_hide_paths_headers_and_cells(self):
        self.cli('init', self.folder)
        data = self.folder / 'hubspot.csv'
        data.write_bytes(data.read_bytes().replace(b'199', b'private@fiction.invalid'))
        self.assertEqual(json.loads(self.cli('snapshot', 'inspect', data))['rows'], 8)
        self.cli('snapshot', 'check', self.folder / 'hubspot.json', status=2)
        self.cli('history', 'audit', self.folder / 'missing.json', status=2)
        self.cli('private@fiction.invalid', status=2)
