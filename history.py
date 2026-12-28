"""Audit, replay or evaluate historical routing locally. See HISTORY.md."""
from route_replay.cli import Parser, history_commands, run_history
from route_replay.history import compare, evaluate, inspect


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    history_commands(parser)
    return run_history(parser.parse_args())


if __name__ == '__main__':
    raise SystemExit(main())
