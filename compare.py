"""Compare a local CRM snapshot or run a built-in replay regression check."""

from replay import POLICIES, read_inputs, replay
from route_replay.cli import Parser, run_snapshot, snapshot_commands


def regressions(before, after):
    """Report new incorrect automatic decisions and lost on-time coverage."""
    failures = []
    if not before["rows"] or len(before["rows"]) != len(after["rows"]):
        raise ValueError("Both runs require the same nonempty delivery stream")
    for old, new in zip(before["rows"], after["rows"]):
        for field in ("event_id", "at_s", "expected"):
            if old[field] != new[field]:
                raise ValueError(f"Incompatible runs at {field}")
        if new["status"] == "wrong_auto" and old["status"] != "wrong_auto":
            failures.append(f'{new["event_id"]} now routes to {new["route"]}, expected {new["expected"]}')
    delta = after["summary"]["correct_on_time"] - before["summary"]["correct_on_time"]
    if delta < 0:
        failures.append(f'{-delta} fewer correct automatic decisions on time')
    return failures


def check_replay(candidate):
    events, labels = read_inputs()
    old = replay(events, labels, "baseline")
    new = replay(events, labels, candidate)
    for result in (old, new):
        print(result["label"], result["summary"])
    issues = regressions(old, new)
    for issue in issues:
        print("FAIL", issue)
    if not issues:
        print("PASS on this fixture set only. Inspect unresolved cases and costs separately.")
    return int(bool(issues))


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    commands = snapshot_commands(parser)
    for name, label in POLICIES.items():
        if name != "baseline":
            commands.add_parser(name, help="built-in replay: " + label)
    args = parser.parse_args()
    if args.command in POLICIES:
        return check_replay(args.command)
    return run_snapshot(args)


if __name__ == "__main__":
    raise SystemExit(main())
