"""Historical replay contract: fictional exports, independent clocks and descriptive coverage."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from history import compare
from snapshot_io import Invalid


ROOT = Path(__file__).resolve().parent


class HistoricalReplay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "trial"
        shutil.copytree(ROOT / "examples/history", self.folder)

    def replay(self, name, **options):
        return compare(self.folder / (name + ".json"), **options)

    def change(self, file, edit):
        path = self.folder / file
        with path.open(newline="", encoding="utf-8") as stream:
            rows = list(csv.reader(stream))
        edit(rows)
        with path.open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)

    def test_histories_preserve_reentry_and_explain_different_gaps(self):
        for name, reason in [("hubspot", "no_prior_evidence"), ("salesforce", "ambiguous_blank")]:
            with self.subTest(name=name):
                report, status = self.replay(name, cases=5, explain=4)
                self.assertEqual((status, report["events"], report["unique_entities"]), (3, 6, 5))
                self.assertEqual((report["changed"], report["unchanged"], report["indeterminate"]), (1, 3, 2))
                self.assertEqual([x["event_number"] for x in report["changed_or_unknown_sample"]], [1, 4, 6])
                self.assertEqual(report["blocking_reasons"], {reason: 1, "unordered_changes": 1})
                self.assertEqual(report["explain"]["blocked_fields"], ["employees"])
                self.assertFalse(report["release_approval"])

    def test_only_confirmed_clear_reaches_review(self):
        report, _ = self.replay("captured", explain=5)
        self.assertEqual(report["explain"]["candidate"], "REVIEW")

        def blank(rows):
            rows[5][-1] = ""

        self.change("captured.csv", blank)
        report, status = self.replay("captured", explain=5)
        self.assertEqual((status, report["explain"]["candidate"], report["explain"]["candidate_rule"]),
                         (3, "INDETERMINATE", "verified_empty"))

    def test_observed_audit_names_the_required_stream_kind(self):
        """Both first-use CRM trials repeated the manifest mode as the stream kind."""
        manifest = self.folder / "observed.json"
        run = json.loads(manifest.read_text())
        run["history"][0]["kind"] = run["mode"]
        manifest.write_text(json.dumps(run))
        proc = subprocess.run([sys.executable, "-B", "-m", "route_replay", "history", "audit", manifest],
                              cwd=ROOT, capture_output=True, text=True, timeout=5)
        self.assertEqual((proc.returncode, proc.stdout), (2, ""))
        self.assertEqual(proc.stderr, 'Invalid: mode "observed" requires one history stream with kind "observations"\n')

    def test_late_older_observation_cannot_win_or_rewrite_an_earlier_attempt(self):
        last, status = self.replay("observed", explain=3)
        self.assertEqual((status, last["changed"], last["explain"]["baseline"]), (0, 2, "TEAM:SMB"))
        first, _ = self.replay("observed", explain=1)
        self.assertEqual(first["explain"]["candidate"], "TEAM:SMB")

        def remove_later(rows):
            del rows[3:]

        self.change("observations.csv", remove_later)
        earlier, _ = self.replay("observed", explain=1)
        self.assertEqual(first["explain"], earlier["explain"])

    def test_known_future_change_waits_for_effective_time(self):
        def schedule(rows):
            rows[3][-2] = "2026-12-01T09:08:00Z"

        self.change("observations.csv", schedule)
        report, status = self.replay("observed", explain=2)
        self.assertEqual((status, report["explain"]["field_states"]["employees"]), (3, "cutoff_tie"))

    def test_broken_chain_does_not_invalidate_prior_branch(self):
        def break_chain(rows):
            rows[2][5] = "214"

        self.change("lead-history.csv", break_chain)
        first, _ = self.replay("salesforce", explain=1)
        later, _ = self.replay("salesforce", explain=2)
        self.assertEqual(first["explain"]["candidate"], "TEAM:ENTERPRISE")
        self.assertEqual(later["explain"]["field_states"]["employees"], "broken_chain")

    def test_equal_counts_do_not_hide_attempt_substitution(self):
        report, status = self.replay("captured", require_captured=True)
        self.assertEqual((status, report["cohort"]), (0, "matches_ids"))

        def substitute(rows):
            rows[1][0] = "TRY-7"

        self.change("captured.csv", substitute)
        report, status = self.replay("captured", require_captured=True)
        self.assertEqual((status, report["missing_attempts"], report["extra_attempts"]), (3, 1, 1))

    def test_ordinal_intake_never_satisfies_capture(self):
        report, status = self.replay("forms", require_captured=True, audit=True)
        self.assertEqual((status, report["key"], report["comparable"]), (3, "file_ordinal_only", 4))
        self.assertTrue(report["require_captured_unmet"])
        self.assertNotIn("moves", report)

    def test_distinct_attempt_and_change_ids(self):
        def duplicate(rows):
            rows[2][0] = rows[1][0]
        for file in ("sf-decisions.csv", "lead-history.csv"):
            with self.subTest(file=file):
                self.change(file, duplicate)
                with self.assertRaises(Invalid):
                    self.replay("salesforce")
                shutil.copyfile(ROOT / "examples/history" / file, self.folder / file)

    def test_unselected_result_is_inert_and_cannot_be_selected_as_opening_evidence(self):
        original = self.replay("salesforce", explain=1)

        def add_result(rows):
            rows[0].append("Recorded Action")
            for row in rows[1:]:
                row.append("Portugal")

        self.change("sf-opening.csv", add_result)
        self.assertEqual(self.replay("salesforce", explain=1), original)
        manifest = self.folder / "salesforce.json"
        run = json.loads(manifest.read_text())
        run["history"][0]["fields"]["market"] = "Recorded Action"
        manifest.write_text(json.dumps(run))
        with self.assertRaises(Invalid):
            self.replay("salesforce")

    def test_invalid_key_diagnostic_keeps_source_private(self):
        def email(rows):
            rows[1][0] = "dispatch@fiction.invalid"

        self.change("captured.csv", email)
        proc = subprocess.run([sys.executable, "-B", ROOT / "history.py", "replay", self.folder / "captured.json"],
                              capture_output=True, text=True, timeout=5)
        self.assertEqual((proc.returncode, proc.stdout), (2, ""))
        self.assertIn("Invalid", proc.stderr)
        for private in ("fiction.invalid", str(self.folder), "Traceback"):
            self.assertNotIn(private, proc.stderr)

    def test_deleted_change_breaks_continuity_until_the_next_anchor(self):
        def delete_first_change(rows):
            rows[1][-1] = "true"

        self.change("lead-history.csv", delete_first_change)
        earlier, _ = self.replay("salesforce", explain=1)
        later, _ = self.replay("salesforce", explain=2)
        self.assertEqual(earlier["explain"]["candidate"], "INDETERMINATE")
        self.assertEqual(earlier["explain"]["field_states"]["employees"], "deleted_change")
        self.assertEqual(later["explain"]["baseline"], "TEAM:ENTERPRISE")
        self.assertEqual(later["history_counts"]["excluded_deleted"], 1)
        self.assertNotIn("chain_discontinuities", later["history_counts"])

    def test_explicit_decision_outputs_are_not_typed_features(self):
        mapping = self.folder / "capture-map.json"
        spec = json.loads(mapping.read_bytes())
        for heading in ("Candidate Rule", "baseline_rule", "candidate-errors", "regressed", "Candidate_Rule__c"):
            with self.subTest(heading=heading):
                def rename(rows):
                    rows[0][-1] = heading

                self.change("captured.csv", rename)
                spec["fields"]["employees"]["column"] = heading
                mapping.write_text(json.dumps(spec))
                with self.assertRaises(Invalid):
                    self.replay("captured")

    def test_intake_attempt_key_cannot_reuse_an_ordinal_change_or_reserved_entity(self):
        manifest = self.folder / "forms.json"
        spec = json.loads(manifest.read_bytes())
        for heading in ("event_number", "HistoryId", "ChangeId", "Observation ID", "Record ID"):
            with self.subTest(heading=heading):
                def add_key(rows):
                    rows[0].append(heading)
                    for n, row in enumerate(rows[1:], 1):
                        row.append(str(n))

                self.change("submissions.csv", add_key)
                spec["events"]["event"] = heading
                manifest.write_text(json.dumps(spec))
                with self.assertRaises(Invalid):
                    self.replay("forms")

    def test_adjacent_clock_fields_must_not_invent_seconds(self):
        manifest = self.folder / "observed.json"
        spec = json.loads(manifest.read_bytes())
        spec["history"][0].update(format="%Y-%m-%d %H%M%S", zone="UTC")
        manifest.write_text(json.dumps(spec))

        def compact(rows):
            for row in rows[1:]:
                for i in (-2, -1):
                    row[i] = row[i].replace("T", " ").replace(":", "").rstrip("Z")

        self.change("observations.csv", compact)
        first, _ = self.replay("observed", explain=1)
        self.assertEqual(first["explain"]["candidate"], "TEAM:SMB")

        def truncate_receipt(rows):
            rows[3][-1] = "2026-12-01 0907"

        self.change("observations.csv", truncate_receipt)
        with self.assertRaises(ValueError):
            self.replay("observed")
