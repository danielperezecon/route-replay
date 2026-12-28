"""Score freshness experiment: six worked cases and adversarial point-in-time controls."""
from copy import deepcopy
from itertools import permutations
import unittest

from render import export
from scores import compare, decision, read_inputs


POLICIES = ("receipt_age", "calculation_age", "newest")


class ScoreFreshness(unittest.TestCase):
    def setUp(self):
        self.data, self.labels = read_inputs()
        self.lead = {"lead_id": "Cedar", "decision_at": 21}
        self.low = dict(self.data["records"][0], lead_id="Cedar", evidence_id="visit",
                        score=69, computed_at=0, observed_at=0)
        self.high = dict(self.low, evidence_id="request", score=70, computed_at=5, observed_at=21)

    def routes(self, records, **changes):
        lead = dict(self.lead, **changes)
        return tuple(decision(lead, records, k)["route"] for k in POLICIES)

    def test_six_independent_cases_and_two_distinct_errors(self):
        report = export()["scores"]
        self.assertEqual([(a["id"], a["matches"]) for a in report["approaches"]],
                         [("receipt_age", 4), ("calculation_age", 5), ("newest", 6)])
        rows = report["rows"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({r["lead_id"] for r in rows}), 6)
        # In arrival order: (score, calculation, receipt). Only the first two cases split.
        cases = [
            (31, [(40, 20, 21), (95, 0, 30)], ("BDR", "BDR", "NURTURE")),
            (86402, [(95, 0, 86401)], ("BDR", "REVIEW", "REVIEW")),
            (86400, [(70, 0, 0)], ("BDR",) * 3),
            (86401, [(70, 0, 0)], ("REVIEW",) * 3),
            (20, [(95, 5, 21)], ("REVIEW",) * 3),
            (21, [(95, 5, 21)], ("BDR",) * 3),
        ]
        for row, (at, observations, routes) in zip(rows, cases):
            with self.subTest(lead=row["lead_id"]):
                self.assertEqual(row["decision_at"], at)
                self.assertEqual([(r["score"], r["computed_at"], r["observed_at"])
                                  for r in row["available"] + row["later"]], observations)
                self.assertEqual(tuple(row["decisions"][p]["route"] for p in POLICIES), routes)
                self.assertEqual(row["expected"], routes[2])
                self.assertEqual(tuple(row["matches"][p] for p in POLICIES),
                                 tuple(dest == routes[2] for dest in routes))
        for row, ages in zip(rows[:2], [[(95, 31, 1), (95, 31, 31), (40, 11, 11)],
                                       [(95, 86402, 1), (95, 86402, 86402), (95, 86402, 86402)]]):
            self.assertEqual([(r["score"], r["actual_age_s"], r["used_age_s"])
                              for r in (row["decisions"][p] for p in POLICIES)], ages)
        self.assertEqual(rows[4]["available"], [])
        self.assertEqual(rows[5]["later"], [])

    def test_labels_only_score_results_and_raw_retries_survive(self):
        self.data["records"].append(self.data["records"][0].copy())
        original = deepcopy(self.data)
        before = compare(self.data, self.labels)
        after = compare(self.data, dict.fromkeys(self.labels, "REVIEW"))
        self.assertEqual(self.data, original)
        self.assertCountEqual([r for row in before["rows"] for r in row["available"] + row["later"]],
                              original["records"])
        self.assertEqual([r["decisions"] for r in before["rows"]], [r["decisions"] for r in after["rows"]])
        self.assertEqual([a["matches"] for a in after["approaches"]], [2, 3, 3])

    def test_rank_before_expiry_no_fallback(self):
        stale = dict(self.high, score=95, computed_at=0, observed_at=86401)
        recent = dict(self.low, score=40, computed_at=86400, observed_at=86400)
        for order in permutations([stale, recent]):
            self.assertEqual(self.routes(order, decision_at=86402), ("BDR", "REVIEW", "NURTURE"))
            result = decision(dict(self.lead, decision_at=86402), order)
            self.assertEqual(result["selected_ids"], ["visit"])
            self.assertEqual(result["ignored"], {"request": "Computed earlier."})

    def test_entire_decision_uses_only_the_observed_prefix(self):
        history = [self.low, self.high, dict(self.high, evidence_id="return", score=30,
                                             computed_at=22, observed_at=26)]
        for at, route in [(0, "NURTURE"), (20, "NURTURE"), (21, "BDR"), (25, "BDR"), (26, "NURTURE")]:
            lead = dict(self.lead, decision_at=at)
            prefix = [r for r in history if r["observed_at"] <= at]
            expected = decision(lead, prefix)
            self.assertEqual(expected["route"], route)
            for order in permutations(history):
                self.assertEqual(decision(lead, order), expected)
            if at < 26:
                for future in (dict(self.high, score=100, observed_at=27),
                               dict(self.low, score=85, computed_at=28, observed_at=28)):
                    self.assertEqual(decision(lead, [future, *prefix]), expected)

    def test_threshold_delayed_qualification_expiry_and_suppression(self):
        records = [self.low, self.high]
        for at, route in [(20, "NURTURE"), (21, "BDR"), (86405, "BDR")]:
            self.assertEqual(self.routes(records, decision_at=at), (route,) * 3)
        self.assertEqual(self.routes(records, decision_at=86406), ("BDR", "REVIEW", "REVIEW"))
        self.assertEqual(self.routes(records, suppressed=True), ("SUPPRESS",) * 3)

    def test_duplicate_identity_is_not_an_extra_vote_or_an_overwrite(self):
        single = decision(self.lead, [self.high])
        self.assertEqual(single["selected_ids"], ["request"])
        self.assertEqual(decision(self.lead, [self.high, self.high.copy()]), single)
        another = dict(self.high, evidence_id="confirmation")
        self.assertEqual(decision(self.lead, [another, self.high])["selected_ids"], ["confirmation", "request"])
        conflict = dict(self.high, score=69, computed_at=3, observed_at=4)
        for order in permutations([self.high, conflict, another]):
            self.assertEqual(self.routes(order), ("REVIEW",) * 3)

    def test_disagreeing_ties_never_use_id_or_arrival_order_as_a_proxy(self):
        for left, right in [("Z", "A"), ("A", "Z")]:
            newer = dict(self.high, evidence_id=right, computed_at=2, observed_at=10)
            for computed, observed, routes in [(1, 10, ("REVIEW", "REVIEW", "BDR")),
                                                (2, 9, ("BDR", "BDR", "REVIEW")),
                                                (2, 10, ("REVIEW",) * 3)]:
                older = dict(self.low, evidence_id=left, computed_at=computed, observed_at=observed)
                for order in permutations([older, newer]):
                    self.assertEqual(self.routes(order, decision_at=10), routes)

    def test_only_the_named_prospect_feed_and_model_can_qualify(self):
        other = dict(self.high, lead_id="Juniper", evidence_id="signup", score=95)
        records = [self.low, other]
        self.assertEqual(self.routes(records, lead_id="Juniper"), ("BDR",) * 3)
        self.assertEqual(decision(self.lead, records), decision(self.lead, [self.low]))
        for change in ({"model": "Fit v2"}, {"source": "Partner feed"}):
            incompatible = dict(self.high, **change)
            self.assertEqual(self.routes([*records, incompatible]), ("NURTURE",) * 3)
            self.assertEqual(self.routes([incompatible]), ("REVIEW",) * 3)

    def test_missing_and_invalid_observations(self):
        missing = self.high.copy()
        del missing["score"]
        for records in ([], [missing], [self.low, dict(self.high, score=None)]):
            self.assertEqual(self.routes(records), ("REVIEW",) * 3)
        for value in (-1, 101, 69.5, True, "70"):
            with self.assertRaises(ValueError):
                decision(self.lead, [dict(self.high, score=value)])
        for value in (-1, 0.5, False, "1", None):
            with self.assertRaises(ValueError):
                decision(dict(self.lead, decision_at=value), [self.low])
            for field in ("computed_at", "observed_at"):
                with self.assertRaises(ValueError):
                    decision(self.lead, [dict(self.low, **{field: value})])
        with self.assertRaises(ValueError):
            decision(self.lead, [dict(self.high, computed_at=22)])
