import unittest

from compare import regressions
from replay import POLICIES, decide, read_inputs, replay


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.data, self.labels = read_inputs()
        self.events = self.data["deliveries"]
        self.accounts = self.data["accounts"]

    def test_outcome_accounting(self):
        for policy in POLICIES:
            result = replay(self.data, self.labels, policy)
            s = result["summary"]
            self.assertEqual(s["correct_auto"] + s["wrong_auto"] + s["reviews"], s["unique_events"])
            self.assertEqual(s["unique_events"] + s["duplicates_skipped"], len(self.events))
            self.assertEqual(s["credits"], sum(r["credits"] for r in result["rows"]))

    def test_replay_is_repeatable(self):
        self.assertEqual(replay(self.data, self.labels, "guarded"),
                         replay(self.data, self.labels, "guarded"))

    def test_expectations_do_not_drive_routes(self):
        def routes(labels):
            result = replay(self.data, labels, "guarded")
            return [r["route"] for r in result["rows"]]
        self.assertEqual(routes(self.labels), routes(dict.fromkeys(self.labels, "OTHER")))

    def test_decision_deadline_is_inclusive(self):
        self.events[1]["lookup"]["delay_s"] = 59
        self.assertFalse(replay(self.data, self.labels, "guarded")["rows"][1]["late"])
        self.events[1]["lookup"]["delay_s"] = 60
        self.assertTrue(replay(self.data, self.labels, "guarded")["rows"][1]["late"])

    def test_suppression_precedes_lookup_and_ownership(self):
        for policy in POLICIES:
            for event in self.events:
                route, _, cost, _ = decide(dict(event, suppressed=True), self.accounts, policy)
                self.assertEqual((route, cost), ("SUPPRESS", 0))

    def test_duplicate_costs_nothing(self):
        for policy in POLICIES:
            rows = replay(self.data, self.labels, policy)["rows"]
            self.assertEqual((rows[5]["status"], rows[5]["credits"]), ("duplicate", 0))

    def test_conflicting_redelivery_fails(self):
        self.events[5]["score"] = 12
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            replay(self.data, self.labels, "guarded")

    def test_out_of_order_fails(self):
        self.events[2]["at_s"] = 3
        with self.assertRaisesRegex(ValueError, "time order"):
            replay(self.data, self.labels, "guarded")

    def test_guardrails_and_regression(self):
        rows = replay(self.data, self.labels, "guarded")["rows"]
        self.assertEqual(rows[0]["route"], "AE-1")
        self.assertEqual(rows[1]["route"], "AM-3")
        self.assertEqual(rows[2]["route"], "REVIEW")
        self.assertEqual(rows[3]["route"], "REVIEW")
        self.assertEqual(rows[7]["status"], "wrong_auto")

    def test_open_deal_change_alone(self):
        old = replay(self.data, self.labels, "baseline")
        new = replay(self.data, self.labels, "open_deal")
        self.assertEqual(regressions(old, new), [])
        self.assertEqual(new["summary"]["correct_on_time"], 7)
        self.assertEqual(new["summary"]["credits"], old["summary"]["credits"])
        self.assertEqual(new["rows"][1:], old["rows"][1:])

    def test_combined_change_is_blocked(self):
        old = replay(self.data, self.labels, "baseline")
        new = replay(self.data, self.labels, "guarded")
        failures = regressions(old, new)
        self.assertEqual(len(failures), 2)
        self.assertIn("E07", failures[0])
        self.assertIn("fewer correct", failures[1])

    def test_shared_domain_lookup_has_a_cost(self):
        result = replay(self.data, self.labels, "shared")["summary"]
        self.assertEqual((result["credits"], result["reviews"], result["late"]), (19, 1, 1))

    def test_score_boundaries(self):
        e = dict(self.events[4], score=70, score_age_h=24)
        self.assertEqual(decide(e, self.accounts, "guarded")[0], "BDR")
        self.assertEqual(decide(dict(e, score_age_h=25), self.accounts, "guarded")[0], "REVIEW")
        self.assertEqual(decide(dict(e, score=69), self.accounts, "guarded")[0], "NURTURE")


if __name__ == "__main__":
    unittest.main()
