"""Generate the offline comparison or print the same versioned experiment as JSON."""
import argparse
import json

import ownership
import scores
from compare import regressions
from replay import HERE, POLICIES, SLA_S, read_inputs, replay


def export():
    data, labels = read_inputs()
    evidence = json.loads((HERE / "aliases.json").read_text(encoding="utf-8"))
    if evidence["schema_version"] != 1 or evidence["synthetic"] is not True:
        raise ValueError("Expected version 1 fictional alias evidence")
    originals = {name: replay(data, labels, name) for name in POLICIES}
    scenarios = []
    for scenario in evidence["scenarios"]:
        records = scenario["records"]
        comparisons = []
        for name in ("guarded", "baseline", "open_deal"):
            before = originals[name]
            after = replay(data, labels, name, aliases=records)
            comparisons.append({
                "policy": name, "with_aliases": after,
                "changed_events": [a["event_id"] for a, b in zip(before["rows"], after["rows"]) if a != b],
                "regressions": regressions(before, after),
            })
        # The retrospective display can show a late attestation. Never attach it to a decision.
        inputs = [{"domain": e["domain"], "score": e["score"],
                   "records": [r for r in records if r["domain"] == e["domain"]]}
                  for e in data["deliveries"]]
        scenarios.append({"id": scenario["id"], "label": scenario["label"],
                          "inputs": inputs, "comparisons": comparisons})
    return {"schema_version": 1, "synthetic": True, "deadline": SLA_S,
            "policies": list(originals.values()), "scenarios": scenarios,
            "ownership": ownership.compare(*ownership.read_inputs()),
            "scores": scores.compare(*scores.read_inputs())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print all comparisons instead of writing HTML")
    result = export()
    if parser.parse_args().json:
        print(json.dumps(result, indent=2))
        return
    encoded = json.dumps(result, ensure_ascii=True).replace("<", r"\u003c")
    html = (HERE / "viewer.template.html").read_text(encoding="utf-8")
    score_view = (HERE / "scores.template.html").read_text(encoding="utf-8")
    html = html.replace("__SCORE_VIEW__", score_view).replace("__RESULTS__", encoded)
    (HERE / "Route-Replay.html").write_text(html, encoding="utf-8")
    print("Wrote Route-Replay.html beside render.py")


if __name__ == "__main__":
    main()
