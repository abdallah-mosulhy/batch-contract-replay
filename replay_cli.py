"""Check whether saved Batch outputs still satisfy a proposed JSON Schema."""

import argparse
import json
import sys
from pathlib import Path

from batch_decode import load_json
from batch_replay import replay


def read_contract(path):
    with path.open("rb") as fh:
        raw = fh.read(1048577)
    if len(raw) > 1048576:
        raise ValueError("Schema size exceeds 1 MiB.")
    return load_json(raw.decode("utf-8-sig"))


def summary(report):
    lines = [
        f"{report['compared']} of {report['records']} rows compared | {report['excluded']} excluded"
    ]
    lines.extend(f"{status}  {count}" for status, count in report["counts"].items())
    if report["review"]:
        lines.append("Review these physical lines to cover observed regressed rules")
        for pick in report["review"]:
            rules = ["R" + str(n) for n in pick["new_rules"]]
            lines.append(f"Line {pick['line']}  " + ", ".join(rules))
        for rule in report["after_rules"]:
            count = report["regression_counts"].get(str(rule["id"]))
            if count:
                lines.append(f"R{rule['id']}  {rule['keyword']}  {count} affected")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    outputs = parser.add_mutually_exclusive_group()
    outputs.add_argument("--json", action="store_true", help="Print machine-readable results.")
    outputs.add_argument(
        "--html", action="store_true", help="Print a standalone interactive report."
    )
    parser.add_argument(
        "--hide-paths", action="store_true", help="Omit schema field names and paths."
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail on excluded and still-invalid records too.",
    )
    args = parser.parse_args(argv)
    try:
        if not all(p.is_file() for p in (args.results, args.before, args.after)):
            raise ValueError("Expected three regular files.")
        before, after = read_contract(args.before), read_contract(args.after)
        with args.results.open("rb") as fh:
            report = replay(fh, before, after, hide_paths=args.hide_paths)
    except (OSError, UnicodeError, RecursionError, json.JSONDecodeError):
        print("Check input paths, encodings and schema files.", file=sys.stderr)
        return 2
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    if args.html:
        from batch_view import render

        sys.stdout.buffer.write(render(report).encode("utf-8"))
    elif args.json:
        print(json.dumps(report, separators=(",", ":")))
    else:
        print(summary(report))
    counts = report["counts"]
    return int(
        not report["compared"]
        or bool(counts.get("regressed"))
        or (args.strict and bool(report["excluded"] or counts.get("still_invalid")))
    )


if __name__ == "__main__":
    raise SystemExit(main())
