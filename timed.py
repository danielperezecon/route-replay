"""Build the offline timed walkthrough or print its versioned data."""
import argparse
import json

from handoff import HERE, results, violations

DEADLINE_S = 60
DECISION_FIELDS = ("state", "owner", "suppressed", "lookups", "actions")


def paired_steps(blind, protected):
    if len(blind) != len(protected):
        raise ValueError("Policies must observe the same events")
    first_difference = None
    steps = []
    for i, (left, right) in enumerate(zip(blind, protected)):
        event = {k: left[k] for k in ("at_s", "occurred_s", "kind", "proposed_owner")}
        if any(right[k] != v for k, v in event.items()):
            raise ValueError("Mismatched policy observations")
        if first_difference is None and any(left[k] != right[k] for k in DECISION_FIELDS):
            first_difference = i
        # A final violation list would expose the outcome while scrubbing backwards.
        for name, trace in (("blind", blind), ("protected", protected)):
            event[name] = {k: trace[i][k] for k in (*DECISION_FIELDS, "reason")}
            event[name]["violations"] = violations(trace[:i + 1])
        steps.append(dict(event, first_difference=first_difference))
    return steps


def export(rows):
    cases = {}
    for row in rows:
        policies = cases.setdefault(row["case"], {})
        if row["policy"] in policies:
            raise ValueError("Duplicate case and policy")
        policies[row["policy"]] = row["trace"]
    walkthroughs = []
    for name, policies in cases.items():
        steps = paired_steps(**policies)
        if [s["at_s"] for s in steps if s["kind"] == "deadline"] != [DEADLINE_S]:
            raise ValueError("The timed walkthrough requires one 60-second deadline")
        walkthroughs.append({"name": name, "steps": steps})
    return {"schema_version": 1, "deadline_s": DEADLINE_S, "cases": walkthroughs}


def render(data):
    template = (HERE / "timed.template.html").read_text(encoding="utf-8")
    # The HTML parser recognizes a closing script tag even inside JSON strings.
    return template.replace("__TIMED__", json.dumps(data).replace("<", r"\u003c"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print the viewer data instead")
    data = export(results())
    if parser.parse_args().json:
        print(json.dumps(data, indent=2))
    else:
        (HERE / "Route-Replay-Timed.html").write_text(render(data), encoding="utf-8")
        print("Open Route-Replay-Timed.html in a browser. No server needed.")


if __name__ == "__main__":
    main()
