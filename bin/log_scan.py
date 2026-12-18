#!/usr/bin/env python3
"""log_scan.py — find errors in system logs and group repeated messages.

Reads log files (or stdin with "-"), detects problem lines by severity,
normalises variable parts (timestamps, PIDs, IPs, numbers) so repeats are
grouped together, and prints a summary of the most frequent issues.

Exit codes: 0 = nothing found, 1 = errors found, 2 = critical issues found.
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict

# Checked top to bottom: the first matching level wins.
LEVELS = [
    ("CRITICAL", re.compile(
        r"kernel panic|out of memory|oom-kill|segfault|\bcritical\b|\bcrit\b|\bemerg\b|\balert\b|\bfatal\b",
        re.IGNORECASE)),
    ("ERROR", re.compile(
        r"\berror\b|\berr\b|\bfailed\b|\bfailure\b|authentication failure|I/O error|connection refused",
        re.IGNORECASE)),
    ("WARNING", re.compile(r"\bwarn(ing)?\b|\btimed? ?out\b|\bdeprecated\b", re.IGNORECASE)),
]
RANK = {"WARNING": 1, "ERROR": 2, "CRITICAL": 3}

# syslog prefix: "Dec 18 09:12:01 host process[123]: message"
SYSLOG_PREFIX = re.compile(
    r"^(?:[A-Z][a-z]{2}\s+\d{1,2}\s[\d:]{8}|\d{4}-\d{2}-\d{2}[T ][\d:.]+(?:[+-]\d{2}:?\d{2}|Z)?)\s+\S+\s+")
NORMALISERS = [
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<ip>"),
    (re.compile(r"\b0x[0-9a-f]+\b", re.IGNORECASE), "<hex>"),
    (re.compile(r"\[\d+\]"), "[<pid>]"),
    (re.compile(r"\b\d+\b"), "<n>"),
]


def classify(line):
    for level, pattern in LEVELS:
        if pattern.search(line):
            return level
    return None


def normalise(line):
    message = SYSLOG_PREFIX.sub("", line.strip())
    for pattern, placeholder in NORMALISERS:
        message = pattern.sub(placeholder, message)
    return message


def scan(lines, min_level="WARNING"):
    counts = Counter()
    groups = defaultdict(lambda: {"count": 0, "level": None, "first_line": None, "example": None})
    for number, line in enumerate(lines, start=1):
        level = classify(line)
        if level is None or RANK[level] < RANK[min_level]:
            continue
        counts[level] += 1
        key = (level, normalise(line))
        group = groups[key]
        group["count"] += 1
        if group["first_line"] is None:
            group.update(level=level, first_line=number, example=line.strip())
    issues = sorted(
        ({"message": msg, **data} for (_, msg), data in groups.items()),
        key=lambda g: (-RANK[g["level"]], -g["count"], g["first_line"]),
    )
    return {"totals": {lvl: counts.get(lvl, 0) for lvl in ("CRITICAL", "ERROR", "WARNING")},
            "issues": issues}


def print_report(result, top, source):
    totals = result["totals"]
    print(f"Scanned {source}")
    print("  ".join(f"{lvl}: {n}" for lvl, n in totals.items()))
    if not result["issues"]:
        print("No problems found.")
        return
    print(f"\nTop {min(top, len(result['issues']))} issues:")
    for issue in result["issues"][:top]:
        print(f"  [{issue['level']:<8}] x{issue['count']:<4} line {issue['first_line']:<6} {issue['message']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scan system logs for errors and group repeats.")
    parser.add_argument("files", nargs="*", default=["-"], help="log files to scan (default: stdin)")
    parser.add_argument("--top", type=int, default=10, help="how many grouped issues to show (default: 10)")
    parser.add_argument("--min-level", choices=["WARNING", "ERROR", "CRITICAL"], default="WARNING",
                        help="ignore anything below this level (default: WARNING)")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    lines = []
    for name in args.files:
        if name == "-":
            lines.extend(sys.stdin)
        else:
            try:
                with open(name, encoding="utf-8", errors="replace") as handle:
                    lines.extend(handle)
            except OSError as exc:
                parser.exit(3, f"error: {exc}\n")

    result = scan(lines, args.min_level)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        source = ", ".join("stdin" if f == "-" else f for f in args.files)
        print_report(result, args.top, f"{len(lines)} lines from {source}")

    if result["totals"]["CRITICAL"]:
        return 2
    if result["totals"]["ERROR"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
