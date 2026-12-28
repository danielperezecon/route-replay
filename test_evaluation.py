"""Independent evaluation contract: frozen workflow history is not business intent."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from evaluation import evaluate
from snapshot import compare
from snapshot_io import Invalid


# Fictional support escalation: retain continuity cases and escalate after eleven hours.
TICKETS = """Ticket,Contract,Hours,Note
00Az,Continuity,35,private@fiction.invalid
00AZ,Standard,9,
Az,Standard,10,
00Q4,Standard,11,
00Q5,Standard,12,
00Q6,Standard,24,
"""
HISTORY = [("00Q6", "QUEUE:ONCALL"), ("Az", "QUEUE:DESK"), ("00Q4", "QUEUE:DESK"),
           ("00AZ", "QUEUE:DESK"), ("00Az", "KEEP"), ("00Q5", "QUEUE:DESK")]
INTENT = [("00Q4", "QUEUE:ONCALL"), ("00Q5", "QUEUE:ONCALL"), ("00Az", "KEEP"),
          ("00AZ", "QUEUE:DESK"), ("00Q6", "QUEUE:ONCALL"), ("Az", "QUEUE:DESK")]


class Evaluation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.plan = self.folder / "evaluation.json"
        self.data = self.folder / "tickets.csv"
        self.data.write_bytes(TICKETS.encode())
        self.save("run.json", as_of="2026-12-01T00:00:00Z", data="tickets.csv", mapping="map.json",
                  baseline="old.json", candidate="new.json", checks="checks.json")
        self.fields = dict(locked=dict(column="Contract", type="boolean", values={"Continuity": True,
                                                                                 "Standard": False}),
                           hours=dict(column="Hours", type="integer"))
        self.mapping()
        self.lock = dict(id="continuity", when=[["locked", "eq", True]], route="KEEP")
        self.late = dict(id="escalate", when=[["hours", "gte", 10]], route="QUEUE:ONCALL")
        self.save("old.json", rules=[self.lock, dict(self.late, when=[["hours", "gte", 14]])], default="QUEUE:DESK")
        self.save("new.json", rules=[self.lock, self.late], default="QUEUE:DESK")
        self.save("checks.json", max_changed=4, assertions=[dict(id="retain", when=[["locked", "eq", True]],
                                                               must_route="KEEP")])
        self.rules = dict(require_baseline_agreement=True, require_changed_labels=True,
                          max_new_regressions=0, max_candidate_errors=None, min_evaluated=1)
        self.configure()
        self.labels()

    def save(self, name, **values):
        (self.folder / name).write_text(json.dumps(dict(v=1, **values)), encoding="utf-8")

    def mapping(self):
        self.save("map.json", source="generic.snapshot", delimiter="comma", id="Ticket", fields=self.fields)

    def configure(self, observed="history.csv", expected="review.csv"):
        self.save(self.plan, run="run.json", workflow_revision="desk_v3", business_revision="contract_v4",
                  entry_context="first_response", observed=observed, expected=expected, requirements=self.rules)

    def labels(self, history=HISTORY, intent=INTENT, id_column="Ticket"):
        digest = hashlib.sha256(self.data.read_bytes()).hexdigest()
        for name, kind, origin, revision, version, rows in (
                ("history.csv", "observed", "simulated_history", "workflow_revision", "desk_v3", history),
                ("review.csv", "expected", "simulated_review", "business_revision", "contract_v4", intent)):
            header = f"{id_column},{kind},provenance,source,as_of,entry_context,{revision},snapshot_sha256\n"
            context = f"{origin},generic.snapshot,2026-12-01T00:00:00Z,first_response,{version},{digest}"
            (self.folder / name).write_text(header + "".join(f"{k},{v},{context}\n" for k, v in rows),
                                            encoding="utf-8")

    def test_shuffled_opaque_ids_expose_regression_despite_improvement(self):
        result, code = evaluate(self.plan, explain=3)
        self.assertEqual((code, result["declared_status"], result["violations"]),
                         (1, "PASS_DECLARED_CHECKS", ["max_new_regressions"]))
        self.assertEqual(result["baseline_agreement"], dict(count=6, total=6, rate=1))
        self.assertEqual(result["baseline_correctness"]["count"], 4)
        self.assertEqual(result["candidate_correctness"]["count"], 5)
        self.assertEqual(result["outcomes"], dict(still_correct=3, corrected=2, regressed=1, still_incorrect=0))
        self.assertEqual(result["explain"]["business_outcome"], "regressed")

    def test_equal_totals_do_not_cancel_a_regression(self):
        self.save("old.json", rules=[self.lock, dict(self.late, when=[["hours", "gte", 12]])], default="QUEUE:DESK")
        self.rules["require_baseline_agreement"] = False
        self.configure()
        result, code = evaluate(self.plan)
        self.assertEqual((code, result["outcomes"]["regressed"], result["outcomes"]["corrected"]), (1, 1, 1))
        self.assertEqual(result["candidate_correctness"], result["baseline_correctness"])

    def test_same_mistake_requires_total_error_cap(self):
        self.save("new.json", rules=[self.lock, dict(self.late, when=[["hours", "gte", 12]])], default="QUEUE:DESK")
        result, code = evaluate(self.plan)
        self.assertEqual((code, result["outcomes"]["still_incorrect"]), (0, 1))
        self.rules["max_candidate_errors"] = 0
        self.configure()
        strict, code = evaluate(self.plan)
        self.assertEqual((code, strict["violations"]), (1, ["max_candidate_errors"]))

    def test_changed_label_and_minimum_population_are_separate(self):
        self.labels(intent=INTENT[:-1])
        result, code = evaluate(self.plan)
        self.assertEqual((code, result["insufficient"], result["changed_without_label"]), (3, ["changed_labels"], 1))
        self.assertEqual(result["candidate_correctness"], dict(count=5, total=5, rate=1))
        self.assertEqual(result["baseline_correctness"]["total"], 5)
        self.assertEqual(result["expected_coverage"], dict(count=5, total=6, rate=5/6))
        self.rules.update(require_changed_labels=False, min_evaluated=6)
        self.configure()
        self.assertEqual(evaluate(self.plan)[0]["insufficient"], ["min_evaluated"])

    def test_unavailable_evidence_never_becomes_a_perfect_score(self):
        self.labels(history=[], intent=[])
        for data in (TICKETS, TICKETS.splitlines()[0] + "\n"):
            self.data.write_bytes(data.encode())
            result, code = evaluate(self.plan)
            self.assertEqual(code, 3)
            for key in ("baseline_agreement", "baseline_correctness", "candidate_correctness"):
                self.assertEqual(result[key], dict(count=0, total=0, rate=None))
            self.assertEqual(result["observed_coverage"]["rate"], 0 if data == TICKETS else None)
        (self.folder / "review.csv").write_bytes(b"")
        with self.assertRaises(Invalid):
            evaluate(self.plan)

    def test_independent_sources_and_partial_native_disagreement(self):
        self.rules.update(max_new_regressions=None, require_changed_labels=False, min_evaluated=0)
        self.configure(expected=None)
        result, code = evaluate(self.plan)
        self.assertEqual((code, result["candidate_correctness"]["rate"]), (0, None))
        self.labels(history=[("00Az", "REVIEW"), ("Az", "QUEUE:DESK")])
        result, code = evaluate(self.plan)
        self.assertEqual((code, result["violations"], result["insufficient"]),
                         (1, ["baseline_disagreement"], ["baseline_agreement"]))
        self.assertEqual(result["baseline_agreement"], dict(count=1, total=2, rate=0.5))
        self.rules.update(require_baseline_agreement=False, max_new_regressions=1)
        self.configure(observed=None)
        result, code = evaluate(self.plan)
        self.assertEqual((code, result["baseline_agreement"]["rate"]), (0, None))

    def test_declared_violation_survives_absent_evidence(self):
        self.save("new.json", rules=[self.late, self.lock], default="QUEUE:DESK")
        self.configure(observed=None, expected=None)
        result, code = evaluate(self.plan)
        self.assertEqual((code, result["incomplete"], result["violations"]), (1, True, ["declared_checks"]))
        self.assertEqual(result["assertions"]["retain"]["new_violations"], 1)

    def test_review_is_a_decision_unknown_is_not(self):
        self.data.write_bytes(TICKETS.replace("Standard,10", "Standard,").encode())
        self.labels()
        review = dict(id="missing", when=[["hours", "missing"]], route="REVIEW")
        self.save("new.json", rules=[self.lock, review, self.late], default="QUEUE:DESK")
        result, code = evaluate(self.plan, explain=3)
        self.assertEqual((code, result["paired"], result["labeled_indeterminate"]), (3, 5, 1))
        self.assertEqual(result["explain"]["candidate"], ["missing", "REVIEW"])
        self.assertIsNone(result["explain"]["business_outcome"])
        self.rules["max_candidate_errors"] = 0
        self.configure()
        self.assertEqual(evaluate(self.plan)[1], 1)
        self.save("old.json", rules=[self.lock, review, self.late], default="QUEUE:DESK")
        self.labels(intent=INTENT[:-1] + [("Az", "REVIEW")])
        result, _ = evaluate(self.plan, explain=3)
        self.assertEqual((result["paired"], result["explain"]["business_outcome"]), (6, "still_correct"))

    def test_changing_either_source_cannot_change_predictions(self):
        for n in range(1, 7):
            reference, _ = compare(self.folder / "run.json", check=True, explain=n)
            for history, intent in ((HISTORY, INTENT), ([("Az", "SUPPRESS")], INTENT),
                                    (HISTORY, [("Az", "NURTURE")])):
                self.labels(history, intent)
                result, _ = evaluate(self.plan, explain=n)
                for key in ("baseline", "candidate"):
                    self.assertEqual(result["explain"][key], reference["explain"][key])
                self.assertEqual(result["assertions"], reference["assertions"])

    def test_duplicates_conflicts_orphans_and_malformed_actions_are_invalid(self):
        for row in (INTENT[0], ("00Q4", "KEEP"), ("00az", "KEEP"), ("Q4", "REVIEW"),
                    ("Az", "INDETERMINATE"), ("Az", "TEAM:"), ("Az", "")):
            with self.subTest(row=row), self.assertRaises(Invalid):
                self.labels(intent=INTENT[:-1] + [row])
                evaluate(self.plan)

    def test_context_and_provenance_must_match_each_evidence_row(self):
        for file, value in (("history.csv", "desk_v3"), ("review.csv", "contract_v4"),
                            ("history.csv", "first_response"), ("history.csv", "simulated_history"),
                            ("review.csv", "generic.snapshot"), ("review.csv", "2026-12-01")):
            self.labels()
            path = self.folder / file
            path.write_bytes(path.read_bytes().replace(value.encode(), b"unrelated", 1))
            with self.subTest(value=value), self.assertRaises(Invalid):
                evaluate(self.plan)
        self.labels()
        self.data.write_bytes(TICKETS.replace("Standard,11", "Standard,13").encode())
        with self.assertRaises(Invalid):
            evaluate(self.plan)

    def test_reject_label_features_and_mistyped_requirements(self):
        self.data.write_bytes(TICKETS.replace("Hours", "Expected outcome").encode())
        self.fields["hours"]["column"] = "Expected outcome"
        self.mapping()
        self.labels()
        with self.assertRaises(Invalid):
            evaluate(self.plan)
        self.data.write_bytes(TICKETS.encode())
        self.fields["hours"]["column"] = "Hours"
        self.mapping()
        self.labels()
        self.rules["max_new_regressions"] = False
        self.configure()
        with self.assertRaises(Invalid):
            evaluate(self.plan)

    def test_evidence_binds_the_selected_key_not_just_the_file(self):
        rows = TICKETS.splitlines()
        keys = [row.split(",")[0] for row in rows[1:]]
        linked = [f"{row},{other}" for row, other in zip(rows[1:], reversed(keys))]
        self.data.write_bytes((rows[0] + ",Related ID\n" + "\n".join(linked) + "\n").encode())
        self.labels()
        self.assertEqual(evaluate(self.plan)[0]["baseline_agreement"]["count"], 6)
        self.save("map.json", source="generic.snapshot", delimiter="comma", id="Related ID", fields=self.fields)
        with self.assertRaises(Invalid):
            evaluate(self.plan)

    def test_nonopaque_join_keys_are_not_identifiers(self):
        for name in ("E-mail address", "Display Name", "Row_Number", "Line #", "Position", "Row ordinal"):
            self.data.write_bytes(TICKETS.replace("Ticket", name).encode())
            self.save("map.json", source="generic.snapshot", delimiter="comma", id=name, fields=self.fields)
            self.labels(id_column=name)
            with self.subTest(key=name), self.assertRaises(Invalid):
                evaluate(self.plan)

        self.mapping()
        self.data.write_bytes(TICKETS.replace("00Az", "desk@fiction.invalid").encode())
        self.labels(history=[("desk@fiction.invalid", "KEEP")], intent=[])
        with self.assertRaises(Invalid):
            evaluate(self.plan)

    def test_evaluation_results_cannot_be_mapped_back_as_features(self):
        for alias, column in (("baseline_agrees", "Prior Audit"), ("business_outcome", "Prior Audit"),
                              ("audit", "Business Outcome"), ("audit", "Baseline-agrees")):
            self.data.write_bytes(TICKETS.replace("Note", column).replace("private@fiction.invalid", "Yes").encode())
            audit = dict(column=column, type="boolean", values={"Yes": True, "No": False})
            self.save("map.json", source="generic.snapshot", delimiter="comma", id="Ticket",
                      fields={**self.fields, alias: audit})
            self.labels()
            with self.subTest(alias=alias, column=column), self.assertRaises(Invalid):
                evaluate(self.plan)

    def test_cli_redacts_private_inputs_on_success_and_error(self):
        cli = Path(__file__).resolve().with_name("compare.py")
        for intent, code in ((INTENT[:-1] + [("Az", "QUEUE:ONCALL")], 0), ([("private@fiction.invalid", "KEEP")], 2)):
            self.labels(intent=intent)
            proc = subprocess.run([sys.executable, "-B", cli, "evaluate", self.plan, "--explain", "1"],
                                  cwd=self.folder, capture_output=True, timeout=5, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            for private in ("00Az", "private@fiction.invalid", "Continuity", "desk_v3", str(self.folder), "Traceback"):
                self.assertNotIn(private, proc.stdout + proc.stderr)
            if code == 0:
                self.assertEqual(json.loads(proc.stdout)["explain"]["candidate"], ["continuity", "KEEP"])
            else:
                self.assertEqual(proc.stdout, "")
                self.assertTrue(proc.stderr)
