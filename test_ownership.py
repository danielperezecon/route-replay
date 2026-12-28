"""Ownership-history experiment: intake labels, adversarial evidence and retrospective controls."""
from copy import deepcopy
import unittest

from ownership import compare, decision, evaluate, read_inputs
from render import export


class HistoricalOwnership(unittest.TestCase):
    def setUp(self):
        self.data, self.labels = read_inputs()
        self.lead = self.data["deliveries"][0]
        self.records = self.data["records"]
        versions = {r["evidence_id"]: r for r in self.records}
        self.account = versions["A-01"]
        self.opening, self.transfer, self.closure = (versions[key] for key in ("O-01", "O-02", "O-03"))

    def at(self, second, **changes):
        return decision(dict(self.lead, at_s=second, **changes), self.data)

    def test_controlled_history_and_independent_scores(self):
        history = export()["ownership"]
        self.assertEqual({a["id"]: a["matches"] for a in history["approaches"]},
                         {"latest": 1, "effective": 2, "as_known": 4})
        rows = history["rows"]
        self.assertEqual([r["at_s"] for r in rows], [20, 25, 36, 40])
        self.assertEqual(len({r["event_id"] for r in rows}), 4)
        observed = [r["decisions"]["as_known"]["evidence"] for r in rows]
        for facts, change in zip(observed, [self.opening, self.transfer, self.transfer, self.closure]):
            self.assertCountEqual(facts, [self.account, change])
        self.assertEqual([(r["effective_s"], r["known_s"]) for r in (self.opening, self.transfer, self.closure)],
                         [(0, 0), (15, 25), (35, 40)])
        for row, effective, known, delay, future in zip(
                rows, ["AE-2", "AE-2", "AM-1", "AM-1"], ["AE-1", "AE-2", "AE-2", "AM-1"],
                [True, False, True, False], [True, True, False, False]):
            with self.subTest(at=row["at_s"]):
                routes = {k: v["route"] for k, v in row["decisions"].items()}
                self.assertEqual(routes, {"latest": "AM-1", "effective": effective, "as_known": known})
                self.assertEqual(row["expected"], known)
                verdict = row["evaluation"]
                self.assertFalse(verdict["logic_error"])
                self.assertEqual(verdict["hindsight_disagreement"], delay)
                self.assertEqual(verdict["future_state_disagreement"], future)
                self.assertEqual(verdict["snapshot_disagreement"], row["at_s"] != 40)

    def test_genuine_misroute_is_not_a_synchronization_delay(self):
        lead = self.data["deliveries"][1]
        self.assertEqual(lead["at_s"], 25)
        row = compare(self.data, self.labels)["rows"][1]
        decisions = row["decisions"]
        self.assertIn(self.transfer, decisions["as_known"]["evidence"])
        # A faulty router could ignore the known open deal and send the lead to the account owner.
        decisions["as_known"]["route"] = self.account["owner"]
        result = evaluate(decisions, row["expected"], lead["at_s"])
        self.assertTrue(result["logic_error"])
        self.assertFalse(result["hindsight_disagreement"])

    def test_observed_prefix_matches_the_whole_decision_without_future_ends(self):
        original = deepcopy(self.data)
        for lead in self.data["deliveries"]:
            cutoff = lead["at_s"]
            with self.subTest(at=cutoff):
                prefix = dict(self.data, records=[r for r in self.records if r["known_s"] <= cutoff])
                full = decision(lead, self.data)
                self.assertEqual(full, decision(lead, prefix))
                self.assertEqual(full["route"], self.labels[lead["event_id"]])
                self.assertTrue(all(r["known_s"] <= cutoff for r in full["evidence"]))
        self.assertEqual(self.data, original)
        for cutoff, record, end in [(24, self.opening, 15), (39, self.transfer, 35)]:
            expected = self.at(cutoff)
            self.assertIn(record, expected["evidence"])
            record["valid_to_s"] = end
            self.assertEqual(self.at(cutoff), expected)

    def test_known_future_change_and_late_stale_change(self):
        self.transfer["known_s"] = 5
        stale = dict(self.opening, evidence_id="O-backfill", owner="AE-8", effective_s=8, known_s=30)
        self.records.append(stale)
        self.assertEqual(self.at(14)["route"], "AE-1")
        self.assertEqual(self.at(15)["route"], "AE-2")
        self.assertIn(self.transfer, self.at(30)["evidence"])
        self.assertNotIn(stale, self.at(30)["evidence"])

    def test_concurrent_deals_need_consensus_not_a_tie_breaker(self):
        other = dict(self.opening, evidence_id="O-other", opportunity_id="D2")
        self.records.append(other)
        self.assertEqual(self.at(20)["route"], "AE-1")
        self.assertCountEqual(self.at(20)["evidence"], [self.account, self.opening, other])
        for first, second in [("Zed", "Ash"), ("Ash", "Zed")]:
            self.opening["owner"], other["owner"] = first, second
            conflict = self.at(20)
            self.assertEqual(conflict["route"], "REVIEW")
            self.assertIn("competing", conflict["reason"])
            self.assertCountEqual(conflict["evidence"], [self.account, self.opening, other])
            self.records.reverse()
            self.assertEqual(self.at(20), conflict)
        self.assertEqual(self.at(40)["route"], "Zed")

    def test_no_eligible_owner_and_explicit_account_fallback(self):
        self.opening["owner"] = None
        self.assertEqual(self.at(20)["route"], "AM-1")
        self.account["owner_eligible"] = False
        self.assertEqual(self.at(20)["route"], "REVIEW")
        self.assertIn("No eligible", self.at(20)["reason"])
        self.assertEqual(self.at(25)["route"], "AE-2")
        self.transfer["verified"] = False
        self.assertEqual(self.at(25)["route"], "REVIEW")
        self.records.clear()
        self.assertEqual(self.at(40)["route"], "REVIEW")

    def test_unresolved_authoritative_versions_and_repeated_evidence(self):
        for record, changes, at in [(self.opening, {"status": "closed"}, 20),
                                    (self.transfer, {"owner": "AE-3"}, 25),
                                    (self.account, {"owner": "AM-7"}, 40)]:
            with self.subTest(record=record):
                other = dict(record, evidence_id="Contested", **changes)
                lead = dict(self.lead, at_s=at)
                case = dict(self.data, records=[*self.records, other])
                conflict = decision(lead, case)
                self.assertEqual(conflict["route"], "REVIEW")
                self.assertIn("Conflicting", conflict["reason"])
                self.assertIn(record, conflict["evidence"])
                self.assertIn(other, conflict["evidence"])
                case["records"].extend([record.copy(), record.copy()])
                self.assertEqual(decision(lead, case), conflict)

    def test_shuffled_versions_retries_and_changed_labels_do_not_reroute(self):
        before = compare(self.data, self.labels)
        self.records[:] = [self.closure, self.transfer, self.account, self.opening, self.transfer.copy()]
        self.assertEqual(compare(self.data, self.labels), before)
        self.data["deliveries"].append(dict(self.lead, at_s=40))
        result = compare(self.data, self.labels)
        self.assertEqual(result["retries"], [{"event_id": self.lead["event_id"], "route": "SKIP", "at_s": 40}])
        self.assertEqual(result["rows"], before["rows"])
        self.assertEqual(result["approaches"], before["approaches"])
        relabeled = compare(self.data, dict.fromkeys(self.labels, "AM-1"))
        self.assertEqual([r["decisions"] for r in relabeled["rows"]], [r["decisions"] for r in before["rows"]])
        self.assertNotEqual(relabeled["approaches"], before["approaches"])

    def test_alias_window_conflicting_primary_and_suppression(self):
        alias = {"domain": "branch.example", "account_id": self.account["account_id"], "verified": True,
                 "valid_from_s": 0, "valid_to_s": 40, "known_s": 20,
                 "source": "Domain attestation", "evidence_id": "Branch"}
        self.data["aliases"].append(alias)
        domain = alias["domain"]
        for second, route in [(19, "REVIEW"), (20, "AE-1"), (25, "AE-2"), (40, "REVIEW")]:
            row = self.at(second, domain=domain)
            self.assertEqual(row["route"], route)
            if route != "REVIEW":
                self.assertEqual(row["identity"]["evidence_ids"], ["Branch"])
                self.assertEqual(row["account_id"], alias["account_id"])
        self.data["accounts"]["Separate"] = {"domain": domain}
        self.assertEqual(self.at(25, domain=domain)["route"], "REVIEW")
        suppressed = self.at(25, domain=domain, suppressed=True)
        self.assertEqual(suppressed["route"], "SUPPRESS")
        self.assertNotIn("identity", suppressed)
        self.assertNotIn("evidence", suppressed)

    def test_separate_account_and_independent_account_transfer(self):
        self.data["accounts"]["Vale"] = {"domain": "vale.example"}
        self.records.append(dict(self.account, evidence_id="Register-V", account_id="Vale", owner="River"))
        self.records.append(dict(self.account, evidence_id="Register-N", owner="AM-9", effective_s=22, known_s=28))
        self.assertEqual(self.at(25, domain="vale.example", event_id="DemoRequest")["route"], "River")
        for second, owner, destination in [(25, "AM-1", "AE-2"), (28, "AM-9", "AE-2"), (40, "AM-9", "AM-9")]:
            row = self.at(second)
            self.assertEqual(row["route"], destination)
            self.assertEqual([r["owner"] for r in row["evidence"] if r["opportunity_id"] is None], [owner])

    def test_explicit_correction_does_not_rewrite_earlier_knowledge(self):
        before = self.at(25)
        correction = dict(self.transfer, evidence_id="Revision", known_s=30, owner="AE-9")
        self.records.append(correction)
        self.assertEqual(self.at(30)["route"], "REVIEW")
        correction["corrects"] = self.transfer["evidence_id"]
        self.assertEqual(self.at(25), before)
        self.assertEqual(before["route"], "AE-2")
        self.assertEqual(self.at(30)["route"], "AE-9")
        self.assertCountEqual(self.at(30)["evidence"], [self.account, correction])
        self.assertIn(self.transfer, self.records)
