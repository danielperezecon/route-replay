"""Snapshot CLI contract: configurable assignments, protected checks and private diagnostics."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().with_name("compare.py")


class SnapshotCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)
        self.folder = self.cwd / "Private export"
        self.folder.mkdir()
        self.runfile = self.folder / "run.json"
        self.data = self.folder / "accounts-private.csv"
        self.csv = ("Account Ref;Region Name;Seats;Internal Note\n"
                    "AC-001;North;410;\"Renewal,\npriority\"\n"
                    "AC-002;South;215;=private@fiction.invalid\n"
                    "AC-003;South;42;\n")
        self.data.write_text(self.csv, encoding="utf-8-sig")
        self.save("run.json", as_of="2026-12-01T00:00:00Z", data=self.data.name,
                  mapping="map.json", baseline="before.json", candidate="after.json",
                  checks="guard.json")
        self.save("map.json", source="generic.snapshot", delimiter="semicolon", id="Account Ref",
                  fields={"area": {"column": "Region Name", "type": "enum",
                                   "values": {"North": "N", "South": "S"}},
                          "seats": {"column": "Seats", "type": "integer"}})
        self.reserve = dict(id="reserve", when=[["area", "eq", "N"]], route="TEAM:LOCAL")
        self.large = dict(id="large", when=[["seats", "gte", 200]], route="TEAM:LARGE")
        self.save("before.json", default="QUEUE:SMALL", rules=[
            self.reserve, dict(self.large, when=[["seats", "gte", 250]])])
        self.save("after.json", default="QUEUE:SMALL", rules=[self.reserve, self.large])
        self.guard = dict(id="retain", when=[["area", "eq", "N"]], must_route="TEAM:LOCAL")
        self.save("guard.json", max_changed=2, assertions=[self.guard])

    def save(self, name, **values):
        (self.folder / name).write_text(json.dumps(dict(v=1, **values)), encoding="utf-8")

    def call(self, *args, exit_code=0):
        proc = subprocess.run([sys.executable, "-B", CLI, *args], cwd=self.cwd,
                              capture_output=True, text=True, timeout=5)
        for private in (str(self.folder), self.data.name, "Account Ref", "Region Name", "North",
                        "AC-00", "Internal Note", "@fiction.invalid", "Renewal", "Traceback"):
            self.assertNotIn(private, proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, exit_code, (proc.stdout, proc.stderr))
        if exit_code == 2:
            self.assertEqual(proc.stdout, "")
            self.assertTrue(proc.stderr)
            return
        self.assertEqual(proc.stderr, "")
        return json.loads(proc.stdout)

    def test_inspection_is_positional_and_private(self):
        summary = self.call("inspect", self.data, "--sep", "semicolon")
        self.assertEqual(summary, {"rows": 3, "columns": 4, "blank_counts": [0, 0, 0, 1]})

    def test_custom_comparison_uses_record_ordinals_and_no_checks(self):
        (self.folder / "guard.json").unlink()
        out = self.call("compare", self.runfile, "--cases", "5")
        self.assertEqual(out["status"], "COMPARED")
        self.assertEqual(out["changed_or_unknown_sample"], [
            {"record": 2, "baseline": ["DEFAULT", "QUEUE:SMALL"],
             "candidate": ["large", "TEAM:LARGE"]}])

    def test_reorder_breaks_protection_inside_budget_until_corrected(self):
        self.save("reversed.json", default="QUEUE:SMALL", rules=[self.large, self.reserve])
        bad = self.call("check", self.runfile, "--candidate", "Private export/reversed.json", exit_code=1)
        self.assertEqual((bad["changed"], bad["assertions"]["retain"]["new_violations"]), (2, 1))
        fixed = self.call("check", self.runfile)
        self.assertEqual((fixed["status"], fixed["changed"]), ("PASS_DECLARED_CHECKS", 1))
        self.assertNotIn("changed_or_unknown_sample", fixed)
        self.assertNotIn("explain", fixed)

    def test_same_violation_on_both_sides_still_fails_with_incomplete_evidence(self):
        for name in ("before.json", "after.json"):
            self.save(name, default="QUEUE:SMALL", rules=[self.large, self.reserve])
        self.data.write_text(self.csv.replace(";42;", ";;"), encoding="utf-8")
        out = self.call("check", self.runfile, exit_code=1)
        self.assertEqual((out["status"], out["incomplete"], out["changed"]), ("FAIL", True, 0))
        self.assertEqual(out["assertions"]["retain"], dict(matched=1, baseline_violations=1,
                         candidate_violations=1, new_violations=0, unknown=0))

    def test_missing_earlier_evidence_blocks_a_lower_priority_assignment(self):
        self.data.write_text(self.csv.replace("South;215", ";215"), encoding="utf-8")
        out = self.call("check", self.runfile, "--explain", "2", exit_code=3)
        self.assertEqual(out["explain"]["candidate"], ["reserve", "INDETERMINATE"])
        self.assertEqual((out["comparable"], out["indeterminate"], out["changed"]), (2, 1, 0))

    def test_unexercised_assertion_does_not_pass_even_when_routes_are_known(self):
        self.data.write_text(self.csv.replace("North", "South"), encoding="utf-8")
        out = self.call("check", self.runfile, exit_code=3)
        self.assertEqual((out["status"], out["indeterminate"]), ("INSUFFICIENT", 0))

    def test_uncertain_protection_blocks_known_routes_unless_excluded_by_another_term(self):
        self.data.write_text(self.csv.replace("South;215", ";215"), encoding="utf-8")
        self.reserve["when"].append(["seats", "gte", 400])
        for name in ("before.json", "after.json"):
            self.save(name, default="QUEUE:SMALL", rules=[self.reserve, self.large])
        out = self.call("check", self.runfile, exit_code=3)
        self.assertEqual((out["indeterminate"], out["assertions"]["retain"]["unknown"]), (0, 1))
        self.guard["when"].append(["seats", "gte", 400])
        self.save("guard.json", max_changed=2, assertions=[self.guard])
        narrowed = self.call("check", self.runfile)
        self.assertEqual(narrowed["assertions"]["retain"]["unknown"], 0)

    def test_budget_alone_can_reject_an_otherwise_compliant_change(self):
        self.save("guard.json", max_changed=0, assertions=[self.guard])
        out = self.call("check", self.runfile, exit_code=1)
        self.assertEqual((out["changed"], out["assertions"]["retain"]["candidate_violations"]), (1, 0))

    def test_errors_never_echo_bad_arguments_paths_or_cells(self):
        self.call("inspect", self.data, "--sep", "Region Name", exit_code=2)
        self.call("compare", self.runfile, "--cases", self.data, exit_code=2)
        self.data.write_text(self.csv.replace(";42;", ";private@fiction.invalid;"), encoding="utf-8")
        self.call("check", self.runfile, exit_code=2)
        self.data.unlink()
        self.call("check", self.runfile, exit_code=2)

    def test_duplicate_keys_and_boolean_thresholds_cannot_redefine_a_rule(self):
        proposal = self.folder / "after.json"
        original = proposal.read_text(encoding="utf-8")
        for bad in (original.replace("200", "true"), '{"v":1,' + original[1:]):
            with self.subTest(proposal=bad):
                proposal.write_text(bad, encoding="utf-8")
                self.call("check", self.runfile, exit_code=2)
