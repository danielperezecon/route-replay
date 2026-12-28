import copy
import json
import unittest

from compare import regressions
from handoff import HERE, results, simulate, violations
from replay import read_inputs, replay


class TimedCases(unittest.TestCase):
    def setUp(self):
        cases = json.loads((HERE / "handoffs.json").read_text(encoding="utf-8"))
        self.events = {c["name"]: c["events"] for c in cases}

    def test_manual_claim_prevents_overwrite_during_lookup(self):
        rows = simulate(self.events["human_claim"])
        self.assertEqual([r["at_s"] for r in rows], [0, 2, 20, 60, 73])
        self.assertEqual(rows[1]["state"], "pending")
        self.assertEqual(rows[1]["reason"], "duplicate_intake")
        self.assertEqual(rows[-1]["lookups"], 1)
        self.assertEqual(rows[-1]["owner"], "AE-7")
        self.assertEqual(rows[-1]["actions"], 0)
        self.assertEqual(rows[-1]["reason"], "ignore_after_manual")

    def test_negative_control_is_detected(self):
        failures = {(r["case"], r["policy"]): r["violations"] for r in results()}
        self.assertEqual(failures[("human_claim", "blind")],
                         ["manual_owner_overwritten", "automatic_action_after_deadline"])
        self.assertIn("outreach_after_suppression", failures[("opt_out", "blind")])
        self.assertEqual(failures[("late_only", "blind")], ["automatic_action_after_deadline"])
        self.assertFalse(any(f for (_, p), f in failures.items() if p == "protected"))

    def test_protected_suppression_and_late_review_are_distinct(self):
        for name, state in [("opt_out", "suppressed"), ("late_only", "review")]:
            row = simulate(self.events[name])[-1]
            self.assertEqual((row["state"], row["actions"], row["owner"]), (state, 0, None))

    def test_ownership_and_suppression_independent_of_deadline(self):
        for name, why in [("claim_before", "manual_owner_overwritten"),
                          ("opt_out_before", "outreach_after_suppression")]:
            events = self.events[name]
            self.assertEqual(violations(simulate(events, policy="blind")), [why])
            self.assertEqual(simulate(events)[-1]["actions"], 0)

    def test_multiple_claims_require_versioned_input(self):
        events = self.events["human_claim"]
        events.append(dict(kind="claim", occurred_s=10, observed_s=23, owner="AE-4"))
        with self.assertRaises(ValueError):
            simulate(events)

    def test_late_suppression_preserves_previous_effect(self):
        events = self.events["on_time"]
        events.append(dict(kind="suppress", occurred_s=5, observed_s=24))
        rows = simulate(events)
        self.assertEqual(rows[-1]["state"], "suppressed")
        self.assertEqual(rows[-1]["actions"], 1)
        self.assertFalse(violations(rows))

    def test_protected_terminal_outcomes(self):
        target = {
            "human_claim": ("manual", "AE-7", 0),
            "opt_out": ("suppressed", None, 0),
            "late_only": ("review", None, 0),
            "exact_boundary": ("automatic", "AM-3", 1),
            "on_time": ("automatic", "AM-3", 1),
            "claim_before": ("manual", "AE-7", 0),
            "opt_out_before": ("suppressed", None, 0),
        }
        self.assertEqual(len(target), len(self.events))
        for name, outcome in target.items():
            r = simulate(self.events[name])[-1]
            self.assertEqual((r["state"], r["owner"], r["actions"]), outcome)
            self.assertEqual(r["lookups"], 1)

    def test_accounting_faults_are_detected(self):
        rows = simulate(self.events["on_time"])
        rows[-1]["lookups"] = 2
        self.assertIn("lookup_count", violations(rows))
        rows[2]["actions"] = 2
        self.assertIn("duplicate_action", violations(rows))

    def test_duplicate_provider_conflict(self):
        events = self.events["on_time"]
        events.append(dict(events[-1], owner="AM-9", observed_s=18))
        with self.assertRaises(ValueError):
            simulate(events)

    def test_deadline_is_inclusive(self):
        events = self.events["exact_boundary"]
        self.assertEqual(simulate(events, 60)[-1]["actions"], 1)
        self.assertEqual(simulate(events, 59)[-1]["actions"], 0)
        self.assertEqual(simulate(events, 61)[-1]["actions"], 1)

    def test_same_tick_human_changes_win(self):
        events = self.events["exact_boundary"]
        events += [dict(kind="claim", occurred_s=60, observed_s=60, owner="AE-7"),
                   dict(kind="suppress", occurred_s=60, observed_s=60)]
        rows = simulate(events)
        self.assertEqual(rows, simulate(events[::-1]))
        self.assertEqual((rows[-1]["owner"], rows[-1]["state"], rows[-1]["actions"]),
                         ("AE-7", "suppressed", 0))

    def test_future_changes_do_not_leak_into_earlier_trace(self):
        original = self.events["late_only"]
        changed = copy.deepcopy(original)
        changed[-1].update(owner="AM-9", occurred_s=1)
        for policy in ("blind", "protected"):
            self.assertEqual(simulate(original, policy=policy)[:-1],
                             simulate(changed, policy=policy)[:-1])

    def test_late_visibility_of_human_change_does_not_rewrite_action(self):
        events = self.events["on_time"]
        events.append(dict(kind="claim", occurred_s=4, observed_s=12, owner="AE-7"))
        rows = simulate(events)
        self.assertEqual(rows[2]["owner"], "AM-3")
        self.assertEqual((rows[-1]["owner"], rows[-1]["actions"]), ("AE-7", 1))

    def test_repeated_reply_does_not_enqueue_twice(self):
        events = self.events["on_time"]
        events.append(dict(events[-1], observed_s=10))
        rows = simulate(events)
        self.assertEqual(rows[-1]["actions"], 1)
        self.assertEqual(next(r for r in rows if r["at_s"] == 10)["reason"], "duplicate_reply")
        self.assertEqual(violations(rows), [])

    def test_conflicting_redelivery_rejected(self):
        events = self.events["on_time"]
        events[1]["domain"] = "elsewhere.example"
        with self.assertRaises(ValueError):
            simulate(events)

    def test_reject_unknown_fields_and_impossible_times(self):
        for patch in ({"expected": "AE-7"}, {"observed_s": -1}, {"occurred_s": 100},
                      {"observed_s": True}, {"kind": "other"}, {"request": "unknown"}):
            events = copy.deepcopy(self.events["on_time"])
            events[-1].update(patch)
            with self.assertRaises(ValueError):
                simulate(events)

    def test_static_check_rejects_missing_or_misaligned_rows(self):
        data, labels = read_inputs()
        before = replay(data, labels, "baseline")
        for broken in (before["rows"][:-1], before["rows"][::-1]):
            with self.assertRaises(ValueError):
                regressions(before, dict(before, rows=broken))


if __name__ == "__main__":
    unittest.main()
