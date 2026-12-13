# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Evaluate local extraction and incoming evidence without a server, account or model."""

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

import django

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "ops" / "tests" / "data" / "intake.jsonl"


def score(rows, details=False):
    from ops.checks import normalize
    from ops.correspondence import collect_fields
    from ops.extraction import MAIL_KEYS, extract

    counts = Counter()
    ids = set()
    for n, row in enumerate(rows, 1):
        text = row["text"]
        expect = row["expect"]
        disputes = row.get("conflicts", {})
        if (
            not isinstance(text, str)
            or not text.strip()
            or not isinstance(expect, dict)
            or not isinstance(disputes, dict)
            or set(expect) & set(disputes)
            or (set(expect) | set(disputes)) - set(MAIL_KEYS)
            or not isinstance(row["id"], str)
            or not row["id"]
            or row["id"] in ids
        ):
            raise ValueError(f"Invalid case #{n}")
        ids.add(row["id"])
        actual = extract(text, MAIL_KEYS)
        fields, choices = collect_fields("", text, [])
        issues = []

        def problem(key, reason):
            counts[reason] += 1
            issues.append(f"{key}/{reason}")

        for key in MAIL_KEYS:
            target = normalize(key, expect[key]) if key in expect else None
            observed = {normalize(key, option["value"]) for option in choices.get(key, [])}
            alternatives = disputes.get(key, [])
            if not isinstance(alternatives, list):
                raise ValueError(f"Invalid alternatives #{n}")
            required = {normalize(key, v) for v in alternatives}
            if key in disputes and len(required) < 2:
                raise ValueError(f"Invalid alternatives #{n}")
            if key in expect and not target:
                raise ValueError(f"Invalid expected value #{n}")
            if key in expect:
                if key not in actual:
                    problem(key, "missed")
                elif normalize(key, actual[key]) == target:
                    counts["matched"] += 1
                else:
                    problem(key, "wrong")
            elif key in actual:
                problem(key, "extra")
            if required:
                if observed == required and (
                    key not in fields or normalize(key, fields[key]) in required
                ):
                    counts["disputes_kept"] += 1
                else:
                    problem(key, "disputes_lost")
            elif len(observed) > 1:
                problem(key, "false_dispute")
            elif key in expect:
                if observed != {target} or normalize(key, fields.get(key, "")) != target:
                    problem(key, "inbox_difference")
            elif observed or key in fields:
                problem(key, "inbox_difference")
        counts["cases"] += 1
        if not issues:
            counts["exact"] += 1
        elif details:
            print(f"#{n}", *issues)
    if not counts["cases"]:
        raise ValueError("No cases")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portfold.test_settings")
    django.setup()
    try:
        with args.path.open(encoding="utf-8-sig") as source:
            c = score((json.loads(line) for line in source if line.strip()), args.details)
    except (KeyError, ValueError, OSError, TypeError):
        parser.error("Invalid input. Check the JSONL file and labels.")
    print(f"Exact {c['exact']}/{c['cases']} messages")
    print(
        f"Paste   matched {c['matched']}  missed {c['missed']}  wrong {c['wrong']}  extra {c['extra']}"
    )
    print(
        f"Inbox   disputes kept {c['disputes_kept']}  lost {c['disputes_lost']}  false {c['false_dispute']}  other field differences {c['inbox_difference']}"
    )
    return int(args.strict and c["exact"] != c["cases"])


if __name__ == "__main__":
    sys.exit(main())
