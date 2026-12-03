"""Explicit CLI with stable JSON reports."""

import argparse
import json
import sys

from . import SyncError, apply_plan, plan_sync


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Copy only missing files between two owned directories"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "apply"):
        command = commands.add_parser(name)
        command.add_argument("source")
        command.add_argument("destination")
        if name == "apply":
            command.add_argument("--confirm-copy-missing", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "apply" and not args.confirm_copy_missing:
            raise SyncError(
                "confirmation_required", "Use --confirm-copy-missing to authorize copying"
            )
        plan = plan_sync(args.source, args.destination)
        if args.command == "plan":
            print(json.dumps(plan.to_dict(), sort_keys=True))
            return 0
        report = apply_plan(plan, confirm_copy_missing=True)
        print(json.dumps(report.to_dict(), sort_keys=True))
        return 0 if report.ok else 1
    except SyncError as error:
        print(
            json.dumps({"error": error.code, "message": str(error)}, sort_keys=True),
            file=sys.stderr,
        )
        return 2
    except OSError:
        print(
            json.dumps({"error": "filesystem_error", "message": "Filesystem operation failed"}),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
