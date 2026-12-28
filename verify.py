"""Standard-library, offline verification. Generated files stay in a temporary directory."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from test_timed import EmbeddedData

ROOT = Path(__file__).resolve().parent


def run(folder, *args, expected=0):
    p = subprocess.run([sys.executable, "-B", *args], cwd=folder, capture_output=True,
                       text=True, timeout=30)
    if p.returncode != expected:
        raise SystemExit(f"Unexpected exit {p.returncode} from {args}\n{p.stdout}\n{p.stderr}")
    return p


def check(ok, name):
    if not ok:
        raise SystemExit(f"Failed check: {name}")


def viewer_data(path):
    parser = EmbeddedData()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return json.loads(parser.payload)


def check_walkthrough(dest, rows):
    data = json.loads(run(dest, "timed.py", "--json").stdout)
    run(dest, "timed.py")
    check(viewer_data(dest / "Route-Replay-Timed.html") == data, "timed HTML and JSON agree")
    check(data["schema_version"] == 1 and data["deadline_s"] == 60, "timed export contract")
    cases = {case["name"]: case["steps"] for case in data["cases"]}
    check(len(cases) == len(data["cases"]) == 7, "distinct timed cases")
    for run_result in rows:
        steps = cases[run_result["case"]]
        policy = run_result["policy"]
        trace = run_result["trace"]
        check(len(steps) == len(trace), "all observations included")
        for step, row in zip(steps, trace):
            decision = step[policy]
            check(all((step if k in ("at_s", "occurred_s", "kind", "proposed_owner") else decision)[k] == v
                      for k, v in row.items()),
                  f"{run_result['case']} {policy} at {row['at_s']}s")
            check("violations" in decision, "violation history present")
        check(steps[-1][policy]["violations"] == run_result["violations"], "final violations")
    print("Timed HTML and versioned JSON agree with all policy observations.")


def main():
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp)
        for mask in ("*.py", "*.json", "*.template.html"):
            for p in ROOT.glob(mask):
                if p.name != "report.json":
                    shutil.copyfile(p, dest / p.name)
        for name in ("pyproject.toml", "README.md"):
            shutil.copyfile(ROOT / name, dest / name)
        shutil.copytree(ROOT / "route_replay", dest / "route_replay", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "examples", dest / "examples")
        tests = run(dest, "-m", "unittest", "-q")
        print(tests.stderr.strip())
        run(dest, "compare.py", "open_deal")
        failed = run(dest, "compare.py", "guarded", expected=1)
        check("FAIL E07" in failed.stdout and "fewer correct" in failed.stdout, "guarded refusal")
        run(dest, "replay.py")
        run(dest, "render.py")
        report = json.loads((dest / "report.json").read_text(encoding="utf-8"))
        view = viewer_data(dest / "Route-Replay.html")
        check(view == json.loads(run(dest, "render.py", "--json").stdout), "comparison HTML and JSON agree")
        check(view["policies"] == report["policies"], "original comparisons agree with report.json")
        check(view["deadline"] == report["sla_s"] == 60, "static deadline")
        totals = {p["id"]: p["summary"]["correct_on_time"] for p in report["policies"]}
        check(totals == {"baseline": 6, "guarded": 5, "open_deal": 7,
                         "shared": 5, "expiry": 6, "skip_low": 5}, "static counts")
        print("Static comparisons, alias and ownership exports, expected refusal and viewer data passed.")
        a = run(dest, "handoff.py", "--json").stdout
        b = run(dest, "handoff.py", "--json").stdout
        check(a == b, "repeatability")
        rows = json.loads(a)
        check(len(rows) == 14, "seven cases with two policies each")
        check(sum(bool(r["violations"]) for r in rows if r["policy"] == "blind") == 5,
              "blind control flags")
        check(not any(r["violations"] for r in rows if r["policy"] == "protected"),
              "no protected policy violation")
        check_walkthrough(dest, rows)
        print("Timed trace replayed identically. Blind control flagged in 5/7 cases, protected in 0/7.")


if __name__ == "__main__":
    main()
