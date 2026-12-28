"""Test a routing change against local snapshots or historical attempts."""
import argparse
import csv
import json
from pathlib import Path
import sys

from . import evaluation, history, snapshot
from .snapshot_io import DELIMITERS, Invalid, inspect_csv
from .starters import demo, initialize, TEMPLATES


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse embeds rejected values and paths in its default diagnostics.
        super().error("invalid arguments; use --help for syntax")


def snapshot_commands(parser):
    commands = parser.add_subparsers(dest="command", required=True)
    view = commands.add_parser("inspect", allow_abbrev=False, help="count CSV records and blanks")
    view.add_argument("csv", type=Path)
    view.add_argument("--sep", choices=DELIMITERS, default="comma")
    view.add_argument("--headers", action="store_true", help="include private header names")
    for name, description in (("compare", "compare assignments without checking constraints"),
                              ("check", "check the proposal against the budget and protected routes"),
                              ("evaluate", "measure CRM agreement, business correctness and regressions")):
        cmd = commands.add_parser(name, allow_abbrev=False, help=description)
        guide = "evaluation JSON (see EVALUATION.md)" if name == "evaluate" else "snapshot manifest JSON (see SNAPSHOT.md)"
        cmd.add_argument("run", type=Path, help=guide)
        cmd.add_argument("--candidate", type=Path, help="replacement policy, relative to working directory")
        if name == "evaluate":
            cmd.add_argument("--html", type=Path, metavar="PATH", help="save a private offline report to a new file")
        else:
            cmd.add_argument("--cases", type=int, help="first N changed or unresolved records (1 to 100)")
        cmd.add_argument("--explain", type=int, help="explain one 1-based data record by rule and route")
    return commands


def run_snapshot(args):
    try:
        if args.command == "inspect":
            report, status = inspect_csv(args.csv, args.sep, args.headers)
        elif args.command == "evaluate":
            traces = [] if args.html is not None else None
            report, status = evaluation.evaluate(args.run, override=args.candidate, explain=args.explain,
                                                 traces=traces)
            if args.html is not None:
                from .report import write_report
                write_report(args.html, report, status, traces)
        else:
            report, status = snapshot.compare(args.run, check=args.command == "check",
                                              override=args.candidate, cases=args.cases,
                                              explain=args.explain)
    except Invalid as error:
        print("Invalid:", error, file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, OverflowError, csv.Error):
        print("Invalid: check file access, UTF-8 encoding, CSV quoting and JSON limits", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return status


def history_commands(parser):
    commands = parser.add_subparsers(dest='command', required=True)
    view = commands.add_parser('inspect', allow_abbrev=False, help='count CSV records and columns')
    view.add_argument('csv', type=Path)
    view.add_argument('--sep', choices=DELIMITERS, default='comma')
    view.add_argument('--headers', action='store_true', help='include private 1-based header positions')
    for name, help_text in [('audit', 'check coverage without emitting routes'), ('replay', 'compare decisions')]:
        command = commands.add_parser(name, allow_abbrev=False, help=help_text)
        command.add_argument('manifest', type=Path)
        command.add_argument('--require-captured', action='store_true', help='require capture, revision and total')
        command.set_defaults(cases=0, explain=None)
        if name == 'replay':
            command.add_argument('--html', type=Path, metavar='PATH', help='save a private offline report to a new file')
            command.add_argument('--cases', type=int, help='first N changes or unresolved attempts (up to 100)')
            command.add_argument('--explain', type=int, help='one 1-based data record by alias and evidence state')
    score = commands.add_parser('evaluate', allow_abbrev=False, help='score captured attempts against evidence')
    score.add_argument('manifest', type=Path, help='historical evaluation JSON (see HISTORY.md)')
    score.add_argument('--html', type=Path, metavar='PATH', help='save a private offline report to a new file')
    score.add_argument('--candidate', type=Path, help='replacement policy relative to working directory')
    score.add_argument('--explain', type=int, help='one 1-based data record and its evidence')


def run_history(args):
    traces = [] if getattr(args, 'html', None) is not None else None
    try:
        if args.command == 'inspect':
            report, status = history.inspect(args.csv, args.sep, args.headers)
        elif args.command == 'evaluate':
            report, status = history.evaluate(args.manifest, override=args.candidate, explain=args.explain,
                                               traces=traces)
        else:
            report, status = history.compare(args.manifest, audit=args.command == 'audit', cases=args.cases,
                                             explain=args.explain, require_captured=args.require_captured,
                                             traces=traces)
        if traces is not None:
            from .history_report import write_history
            write_history(args.html, report, status, traces)
    except Invalid as error:
        print('Invalid:', error, file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError, OverflowError, csv.Error):
        print('Invalid: check paths, CSV layout, source clocks and typed JSON mappings', file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return status


def main(prog='route-replay'):
    parser = Parser(prog=prog, description=__doc__, allow_abbrev=False)
    groups = parser.add_subparsers(dest='group', required=True)
    tour = groups.add_parser('demo', help='see a higher score hide a new routing mistake', allow_abbrev=False)
    tour.add_argument('example', nargs='?', choices=('snapshot', 'history'), default='snapshot')
    start = groups.add_parser('init', help='start with HubSpot, Salesforce, custom CSV or history',
                              allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter)
    start.add_argument('directory', type=Path, help='new directory inside an existing folder')
    start.epilog = f'Stay in the same shell:\ntrial="Routing trial"\n{prog} init "$trial"'
    start.add_argument('--template', choices=TEMPLATES, default='hubspot', help='default: hubspot')
    snapshot_commands(groups.add_parser('snapshot', help='inspect, compare, check or evaluate a CSV snapshot',
                                        allow_abbrev=False))
    history_commands(groups.add_parser('history', help='inspect, audit, replay or evaluate historical attempts',
                                       allow_abbrev=False))
    args = parser.parse_args()
    if args.group == 'snapshot':
        return run_snapshot(args)
    if args.group == 'history':
        return run_history(args)
    try:
        if args.group == 'init':
            initialize(args.directory, args.template, prog)
        else:
            demo(args.example, prog)
    except Invalid as error:
        print('Invalid:', error, file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, csv.Error):
        print('Invalid: check bundled examples and directory permissions', file=sys.stderr)
        return 2
    return 0
