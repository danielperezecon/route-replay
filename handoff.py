"""One fictional lead per case. Simulate delayed evidence against a manual CRM change."""
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
# For ties, human changes and suppression are known before a provider response.
# A response exactly at the deadline is eligible. No comparison depends on file order.
PHASE = {"submit": 0, "claim": 1, "suppress": 2, "reply": 3, "deadline": 4}
FIELDS = {"submit": {"request", "domain"}, "claim": {"owner"}, "suppress": set(),
          "reply": {"request", "owner"}}
COMMON = {"kind", "occurred_s", "observed_s"}


def _seconds(value):
    return type(value) is int and value >= 0


def _schedule(events, deadline_s):
    if not _seconds(deadline_s) or deadline_s == 0:
        raise ValueError("Provide a positive deadline in integer seconds")
    if not isinstance(events, list) or not events:
        raise ValueError("Expected a non-empty event list")
    slots = set()
    for e in events:
        if not isinstance(e, dict) or type(e.get("kind")) is not str or e["kind"] not in FIELDS:
            raise ValueError("Unknown event kind")
        k = e["kind"]
        if set(e) != COMMON | FIELDS[k]:
            raise ValueError("Missing or unexpected field")
        if any(not isinstance(e[f], str) or not e[f].strip() for f in FIELDS[k]):
            raise ValueError("Identifiers must be non-empty strings")
        if not all(_seconds(e[v]) for v in ("observed_s", "occurred_s")) or e["occurred_s"] > e["observed_s"]:
            raise ValueError("Invalid event time")
        slot = (e["observed_s"], k)
        if slot in slots:
            raise ValueError("Ambiguous same-kind events at one tick")
        slots.add(slot)
    if (0, "submit") not in slots:
        raise ValueError("Start each case with a submission observed at zero")
    if sum(e["kind"] == "claim" for e in events) > 1:
        raise ValueError("This fixture format supports one human claim per case")
    items = events + [{"kind": "deadline", "observed_s": deadline_s}]
    return sorted(items, key=lambda e: (e["observed_s"], PHASE[e["kind"]]))


def simulate(events, deadline_s=60, policy="protected"):
    """Read each fact only on observation. The blind control is intentionally unsafe."""
    if policy not in ("blind", "protected"):
        raise ValueError("Unknown policy")
    owner, accepted, charged, suppressed, replied = None, None, 0, False, None
    state, writes, trace = "pending", 0, []
    for e in _schedule(events, deadline_s):
        kind, now = e["kind"], e["observed_s"]
        if kind == "submit":
            payload = (e["request"], e["domain"])
            if accepted is None:
                accepted = payload
                charged += 1
                reason = "lookup_started"
            elif payload == accepted:
                reason = "duplicate_intake"
            else:
                raise ValueError("Conflicting submission for this single-request case")
        elif kind == "claim":
            owner = e["owner"]
            state = "suppressed" if suppressed else "manual"
            reason = "human_claim"
        elif kind == "suppress":
            suppressed, state, reason = True, "suppressed", "outreach_blocked"
        elif kind == "deadline":
            if state == "pending" and policy == "protected":
                state, reason = "review", "deadline_review"
            else:
                reason = "deadline_snapshot"
        else:
            if e["request"] != accepted[0]:
                raise ValueError("Reply references an unknown request")
            if replied:
                if replied != e["owner"]:
                    raise ValueError("Conflicting provider reply")
                reason = "duplicate_reply"
            elif policy == "protected" and state != "pending":
                reason = "ignore_after_" + state
            else:
                owner, state, reason = e["owner"], "automatic", "assign_and_enqueue"
                writes += 1
            replied = e["owner"]
        trace.append({"at_s": now, "occurred_s": e.get("occurred_s", now), "kind": kind,
                      "proposed_owner": e["owner"] if kind == "reply" else None,
                      "reason": reason, "state": state, "owner": owner, "suppressed": suppressed,
                      "lookups": charged, "actions": writes})
    return trace


def violations(trace):
    """Observe effects from the trace, separately from the policy decision."""
    issues = []
    human, held, blocked, previous = None, False, False, 0
    for row in trace:
        if row["kind"] == "claim":
            human = row["owner"]
        held |= row["kind"] == "deadline"
        blocked |= row["kind"] == "suppress"
        if row["actions"] > previous:
            if human and human != row["owner"]:
                issues.append("manual_owner_overwritten")
            if blocked:
                issues.append("outreach_after_suppression")
            if held:
                issues.append("automatic_action_after_deadline")
            if row["actions"] > 1 and "duplicate_action" not in issues:
                issues.append("duplicate_action")
        previous = row["actions"]
    if any(row["lookups"] != 1 for row in trace):
        issues.append("lookup_count")
    return issues


def results():
    cases = json.loads((HERE / "handoffs.json").read_text(encoding="utf-8"))
    report = []
    for case in cases:
        for policy in ("blind", "protected"):
            trace = simulate(case["events"], case["deadline_s"], policy)
            report.append({"case": case["name"], "policy": policy, "trace": trace,
                           "violations": violations(trace)})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print all timed traces")
    args = parser.parse_args()
    report = results()
    if args.json:
        print(json.dumps(report, sort_keys=True, indent=2))
    else:
        for r in report:
            last = r["trace"][-1]
            print(f"{r['case']:16} {r['policy']:10} {last['state']:11} "
                  f"owner={last['owner'] or '-':9} lookups={last['lookups']} "
                  f"actions={last['actions']} {', '.join(r['violations']) or '-'}")
    return int(any(r["violations"] for r in report if r["policy"] == "protected"))


if __name__ == "__main__":
    raise SystemExit(main())
