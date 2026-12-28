"""The README first-use walkthrough runs directly on the bundled fictional cases."""
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_timed import EmbeddedData


ROOT = Path(__file__).resolve().parent


class ReadmeExample(unittest.TestCase):
    def commands(self, heading):
        section = (ROOT / 'README.md').read_text(encoding='utf-8').split(
            f'\n## {heading}\n', 1)[1].split('\n## ', 1)[0]
        return section.split('```sh\n', 1)[1].split('\n```', 1)[0].splitlines()

    def run_example(self, line, folder, code):
        executable, *args = shlex.split(line)
        self.assertEqual(executable, 'python3')
        result = subprocess.run([sys.executable, *args], cwd=folder,
                                timeout=5, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return json.loads(result.stdout)

    def test_readme_csv_to_report_example_shows_both_corrections(self):
        command, = self.commands('Save the report')
        with tempfile.TemporaryDirectory() as temp:
            checkout = Path(temp) / 'checkout'
            for name in ('route_replay', 'examples'):
                shutil.copytree(ROOT / name, checkout / name)
            self.run_example(command, checkout, 0)
            parser = EmbeddedData()
            parser.feed((Path(temp) / 'review.html').read_text(encoding='utf-8'))
            parser.close()
            rows = json.loads(parser.payload)['rows']
            corrected = [row['number'] for row in rows if row['state'] == 'corrected']
            self.assertCountEqual(corrected, [4, 5])

    def test_documented_inspection_commands_distinguish_new_and_existing_errors(self):
        expected = (
            (0, 'PASS_DECLARED_CHECKS', None),
            (1, 'FAIL', (3, 'regressed', 'TEAM:SMB', 'TEAM:ENTERPRISE', 7)),
            (0, 'PASS_REQUIREMENTS', (4, 'still_incorrect', 'TEAM:ENTERPRISE', 'TEAM:SMB', 7)),
            (0, 'PASS_REQUIREMENTS', (4, 'corrected', 'TEAM:ENTERPRISE', 'TEAM:ENTERPRISE', 8)),
        )
        commands = self.commands('Inspect the decision')
        self.assertEqual(len(commands), len(expected))
        for line, (code, status, decision) in zip(commands, expected):
            with self.subTest(command=line):
                report = self.run_example(line, ROOT, code)
                self.assertEqual(report['status'], status)
                if decision is not None:
                    case = report['explain']
                    self.assertEqual((case['record'], case['business_outcome'], case['expected'],
                                      case['candidate'][1], report['candidate_correctness']['count']),
                                     decision)
