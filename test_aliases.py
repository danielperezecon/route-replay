"""Verified alias experiment: intake boundaries, ownership, retries and paired controls."""
import json
import unittest

from render import export
from replay import HERE, decision, read_inputs, replay


POLICIES = ("baseline", "open_deal", "guarded")


class AliasDecisions(unittest.TestCase):
    def setUp(self):
        data, _ = read_inputs()
        self.accounts = data["accounts"]
        self.event = next(e for e in data["deliveries"] if e["event_id"] == "E07")
        self.at = self.event["at_s"]
        scenarios = json.loads((HERE / "aliases.json").read_text(encoding="utf-8"))["scenarios"]
        records = {s["id"]: s["records"] for s in scenarios}
        self.alias, = records["known"]
        self.late, = records["late"]
        self.conflict = records["conflict"]

    def route(self, records, policy="guarded", **changes):
        return decision(dict(self.event, **changes), self.accounts, policy, records)

    def test_equal_knowledge_and_start_are_usable_at_intake(self):
        record = dict(self.alias, known_s=self.at, valid_from_s=self.at)
        for policy in POLICIES:
            row = self.route([record], policy)
            self.assertEqual((row["route"], row["credits"], row["elapsed_s"]), ("AM-5", 0, 1))
            self.assertEqual(row["identity"]["account_id"], "A5")

    def test_late_knowledge_cannot_save_a_lookup_already_started(self):
        self.assertEqual(self.late["known_s"], self.at + 1)
        for record in (self.late, dict(self.alias, valid_from_s=100, known_s=900)):
            for policy in POLICIES:
                with self.subTest(known=record["known_s"], policy=policy):
                    row = self.route([record], policy)
                    expected = ("NURTURE", 0, 1) if policy == "guarded" else ("AM-5", 3, 12)
                    self.assertEqual((row["route"], row["credits"], row["elapsed_s"]), expected)
                    self.assertNotIn("identity", row)

    def test_ineligible_evidence_neither_assigns_nor_creates_conflict(self):
        other = dict(self.alias, account_id="A4", evidence_id="V4")
        missing = other.copy()
        del missing["account_id"]
        for record in (dict(other, valid_to_s=self.at - 1), dict(other, valid_to_s=self.at),
                       dict(other, valid_from_s=self.at + 1), dict(other, verified=False),
                       dict(other, account_id="A999"), dict(other, account_id=None), missing):
            for policy in POLICIES:
                with self.subTest(record=record, policy=policy):
                    self.assertEqual(self.route([record], policy), self.route([], policy))
                    self.assertEqual(self.route([record, self.alias], policy)["route"], "AM-5")

    def test_conflicts_review_even_with_a_primary_owner_or_an_open_deal(self):
        direct = dict(self.alias, domain="one.example")
        for policy in POLICIES:
            for records, reason in ((self.conflict, "aliases"), ([direct], "primary")):
                with self.subTest(policy=policy, reason=reason):
                    row = self.route(records, policy, domain=records[0]["domain"])
                    self.assertEqual((row["route"], row["credits"], row["elapsed_s"]), ("REVIEW", 0, 1))
                    self.assertIsNone(row["identity"]["account_id"])
                    self.assertIn("conflict", row["reason"])
                    self.assertIn(reason, row["reason"])
        agreed = dict(self.alias, domain="four.example", account_id="A4")
        self.assertEqual(self.route([agreed], domain="four.example")["route"], "AM-4")

    def test_suppression_preempts_identity_and_review(self):
        for policy in POLICIES:
            for records in ([self.alias], self.conflict):
                row = self.route(records, policy, suppressed=True)
                self.assertEqual((row["route"], row["credits"], row["elapsed_s"]), ("SUPPRESS", 0, 1))
                self.assertNotIn("identity", row)

    def test_future_changes_do_not_leak_into_earlier_reasons_or_evidence(self):
        for policy in POLICIES:
            for earlier in ([], [self.alias]):
                before = self.route(earlier, policy)
                for target in ("A4", "A5"):
                    later = dict(self.late, account_id=target)
                    self.assertEqual(self.route([later, *earlier], policy), before)

    def test_duplicate_and_reordered_evidence_is_one_identity_or_a_stable_conflict(self):
        agreeing = [self.alias, self.alias, dict(self.alias, evidence_id="V5b")]
        for records in (agreeing, self.conflict):
            self.assertEqual(self.route(records), self.route(records[::-1]))
        row = self.route(agreeing)
        self.assertEqual(row["route"], "AM-5")
        self.assertEqual(row["identity"]["evidence_ids"], ["V5", "V5b"])

    def test_retry_after_discovery_does_not_upgrade_or_charge_again(self):
        data = {"accounts": self.accounts, "deliveries": [self.event, dict(self.event, at_s=self.at + 2)]}
        for policy in POLICIES:
            result = replay(data, {"E07": "AM-5"}, policy, [self.late])
            first, retry = result["rows"]
            self.assertEqual(first["route"], "NURTURE" if policy == "guarded" else "AM-5")
            self.assertEqual(result["summary"]["credits"], 0 if policy == "guarded" else 3)
            self.assertEqual((retry["route"], retry["elapsed_s"]), ("SKIP", 0))
            self.assertNotIn("identity", retry)

    def test_new_account_uses_policy_owner_not_label_provider_or_event_id(self):
        self.accounts["A6"] = {"domain": "six.example", "owner": "AM-6", "open_deal_owner": "AE-6"}
        event = dict(self.event, event_id="X6", case="Branch signup", domain="branch.example", at_s=690)
        record = dict(self.alias, domain="branch.example", account_id="A6", evidence_id="V6", known_s=680)
        for policy, owner in (("baseline", "AM-6"), ("open_deal", "AE-6"), ("guarded", "AE-6")):
            for target, label in ((None, "NURTURE"), ("A4", "AM-4")):
                event["lookup"] = dict(self.event["lookup"], account=target)
                data = {"accounts": self.accounts, "deliveries": [event]}
                row, = replay(data, {"X6": label}, policy, [record])["rows"]
                self.assertEqual((row["route"], row["status"], row["credits"]), (owner, "wrong_auto", 0))
                self.assertEqual(row["identity"]["account_id"], "A6")
                self.assertEqual(row["identity"]["domain"], "branch.example")
                self.assertEqual(event["domain"], "branch.example")


class PairedExperiment(unittest.TestCase):
    def test_nine_event_control_and_only_e07_changes(self):
        report = export()
        originals = {p["id"]: p for p in report["policies"]}
        scenarios = {s["id"]: s for s in report["scenarios"]}
        expected = {
            "baseline": ((6, 3, 0, 0, 11), (6, 3, 0, 0, 8)),
            "open_deal": ((7, 2, 0, 0, 11), (7, 2, 0, 0, 8)),
            "guarded": ((5, 1, 2, 1, 11), (6, 0, 2, 1, 11)),
        }
        fields = ("correct_on_time", "wrong_auto", "reviews", "late", "credits")
        self.assertCountEqual(scenarios, ("known", "late", "conflict"))
        focus, = [e for e in scenarios["known"]["inputs"] if e["records"]]
        record, = focus["records"]
        arrival, = [r["at_s"] for r in originals["baseline"]["rows"] if r["event_id"] == "E07"]
        self.assertEqual((focus["domain"], record["account_id"]), ("alias.example", "A5"))
        self.assertLess(record["known_s"], arrival)
        self.assertTrue(record["source"])
        for name, scenario in scenarios.items():
            self.assertCountEqual([c["policy"] for c in scenario["comparisons"]], expected)
            for pair in scenario["comparisons"]:
                policy = pair["policy"]
                old, new = originals[policy], pair["with_aliases"]
                self.assertEqual(new["summary"]["unique_events"], 9)
                self.assertEqual(len(new["rows"]), len(old["rows"]))
                changed = [b for a, b in zip(old["rows"], new["rows"]) if a != b]
                ids = [] if name == "late" else ["E07"]
                self.assertEqual([r["event_id"] for r in changed], ids)
                self.assertEqual(pair["changed_events"], ids)
                if name == "known":
                    for run, totals in zip((old, new), expected[policy]):
                        self.assertEqual(tuple(run["summary"][k] for k in fields), totals)
                    self.assertEqual(pair["regressions"], [])
                    row, = changed
                    self.assertEqual((row["route"], row["elapsed_s"]), ("AM-5", 1))
                    self.assertEqual(row["identity"]["evidence_ids"], ["V5"])
                elif name == "conflict":
                    self.assertEqual(changed[0]["status"], "review")
