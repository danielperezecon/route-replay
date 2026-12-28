"""Timed walkthrough requirements: observation order, first decision split and literal evidence."""
from html.parser import HTMLParser
import json
import unittest

from handoff import HERE, results, simulate
from timed import export, paired_steps, render


class EmbeddedData(HTMLParser):
    def __init__(self):
        super().__init__()
        self.reading = False
        self.payload = ''

    def handle_starttag(self, tag, attrs):
        self.reading = tag == 'script' and dict(attrs).get('id') == 'data'

    def handle_endtag(self, tag):
        self.reading = False

    def handle_data(self, data):
        if self.reading:
            self.payload += data


class Walkthrough(unittest.TestCase):
    def test_first_difference_tracks_effects_not_future_violations(self):
        cases = export(results())["cases"]
        expected = {"human_claim": 73, "opt_out": 73, "late_only": 60,
                    "claim_before": 45, "opt_out_before": 45,
                    "exact_boundary": None, "on_time": None}
        self.assertCountEqual([case["name"] for case in cases], expected)
        for case in cases:
            name, steps = case["name"], case["steps"]
            first = next((i for i, s in enumerate(steps) if s["at_s"] == expected[name]), None)
            reply = next(i for i, s in enumerate(steps) if s["kind"] == "reply")
            for i, step in enumerate(steps):
                with self.subTest(case=name, index=i):
                    self.assertEqual(step["first_difference"], first if first is not None and i >= first else None)
                    if i < reply:
                        self.assertEqual(step["blind"]["violations"], [])

    def test_changed_reply_stays_literal_and_only_appears_when_observed(self):
        cases = json.loads((HERE / "handoffs.json").read_text(encoding="utf-8"))
        events = next(c["events"] for c in cases if c["name"] == "human_claim")

        def steps():
            return paired_steps(simulate(events, policy="blind"), simulate(events, policy="protected"))

        original = steps()
        literal = '</script><b>AM-9</b>'
        next(e for e in events if e["kind"] == "reply").update(owner=literal, occurred_s=3)
        parser = EmbeddedData()
        parser.feed(render({"steps": steps()}))
        changed = json.loads(parser.payload)["steps"]
        self.assertEqual(changed[:-1], original[:-1])
        self.assertTrue(all(step["proposed_owner"] is None for step in changed[:-1]))
        self.assertEqual(changed[-1]["proposed_owner"], literal)
        self.assertEqual(changed[-1]["protected"]["owner"], "AE-7")
