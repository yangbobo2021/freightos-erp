# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile observed Django and Playwright discovery with the business acceptance index."""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def partition(label, every, base, operator):
    for subset, names in [("all", every), ("base", base), ("operator", operator)]:
        if not names or len(names) != len(set(names)):
            raise ValueError(f"{label} {subset} empty or duplicate scenarios")
    overlap = set(base) & set(operator)
    missing = set(every) ^ (set(base) | set(operator))
    if overlap or missing:
        raise ValueError(f"{label} incomplete partition: {sorted(overlap | missing)}")
    print(f"{label}: {len(base)} forwarding + {len(operator)} operator = {len(every)} scenarios")


def trace(goals, evidence, base, operator):
    refs = defaultdict(set)
    for row in evidence:
        key = row["id"]
        ref = row["test"]
        if ref not in base and ref not in operator:
            raise ValueError("Scenario is not discovered by either runner: " + ref)
        refs[key].add(ref)
    unrepresented = []
    outside = []
    for goal in goals:
        key = goal["id"]
        if not refs[key]:
            unrepresented.append(key)
        elif not refs[key] & base:
            outside.append(key)
    return sorted(outside), sorted(unrepresented)


def backend(profile):
    from django.test.utils import iter_test_cases

    from portfold.verification import ProductRunner
    from scripts.run_evidence import reference

    suite = ProductRunner(product=profile, verbosity=0, enable_faulthandler=False).build_suite(
        ["."]
    )
    for item in iter_test_cases(suite):
        yield reference(item)


def selections(suites):
    for root in suites:
        for scenario in root.get("specs", []):
            yield "web/tests/" + scenario["file"] + "::" + scenario["title"]
        yield from selections(root.get("suites", []))


def browser(profile):
    folder = ROOT / "web"
    run = subprocess.run(
        [str(folder / "node_modules/.bin/playwright"), "test", "--list", "--reporter=json"],
        env={**os.environ, "PORTFOLD_BROWSER_PROFILE": profile},
        cwd=folder,
        stdout=subprocess.PIPE,
        check=True,
    )
    data = json.loads(run.stdout)
    if data["errors"]:
        raise ValueError("Playwright collection failed.")
    return list(selections(data["suites"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--complete",
        action="store_true",
        help="Also fail for every basic outcome that has no references yet.",
    )
    parser.add_argument(
        "--observed",
        metavar="RUN",
        help="Reconcile actual test events for a clean checkout and run ID.",
    )
    parser.add_argument(
        "--write-catalog",
        action="store_true",
        help="Regenerate the report dictionary and forwarding directory, then stop.",
    )
    args = parser.parse_args()
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ.update(
        PORTFOLD_ENV="test",
        PORTFOLD_DATABASE_URL="sqlite:///:memory:",
        PORTFOLD_OPENAI_API_KEY="",
        DJANGO_SETTINGS_MODULE="portfold.settings",
    )
    import django

    django.setup()
    from scripts.measure_catalog import check as catalog_check
    from scripts.native_evidence import bindings
    from scripts.reference_scope import BASE, check_decisions, delivery_rules, read_csv, selected
    from scripts.responsibilities import check as board_check

    if args.write_catalog and (args.complete or args.observed):
        parser.error("Regenerate the catalog separately from execution checks.")
    targets = read_csv(BASE / "outcomes.csv")
    check_decisions(targets, delivery_rules(read_csv(BASE / "rules.csv")))
    board_check(write=args.write_catalog)
    catalog_check(write=args.write_catalog)
    if args.write_catalog:
        return

    a, b, c = [list(backend(profile)) for profile in ("all", "base", "operator")]
    partition("Django", a, b, c)
    names = json.loads((ROOT / "web/operator-suites.json").read_text())
    if len(names) != len(set(names)) or any(not re.fullmatch(r"[\w-]+", name) for name in names):
        raise ValueError("Operator file names must be unique and unambiguous.")
    w, x, y = [browser(profile) for profile in ("inventory", "base", "operator")]
    partition("Playwright", w, x, y)
    if {s.split("::")[0] for s in y} != {f"web/tests/{name}.spec.ts" for name in names}:
        raise ValueError("Playwright operator manifest contains missing or unexpected files.")
    goals = selected(targets, "base")
    evidence = read_csv(BASE / "evidence.csv")
    outside, unrepresented = trace(goals, evidence, set(b + x), set(c + y))
    print(
        f"Forwarding goals with at least one matching test: {len(goals) - len(outside) - len(unrepresented)}/{len(goals)}"
    )
    if unrepresented:
        print("Awaiting test evidence: " + ", ".join(unrepresented))
    if outside:
        raise SystemExit("Only covered by optional extensions: " + ", ".join(outside))
    if args.complete and unrepresented:
        raise SystemExit("Some forwarding goals lack any test references.")

    native = bindings(set(b), set(x))
    print(
        f"IR-003: {len(native[0])} items, {len({ref['test'] for ref in native[1]})} distinct basic scenarios"
    )
    if args.observed:
        from scripts.run_evidence import verify

        verify(args.observed, goals, evidence, set(b), set(x), native)


if __name__ == "__main__":
    main()
