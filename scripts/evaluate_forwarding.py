# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run labelled synthetic forwarding cases on a new local test database."""

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def provider(sheet):
    from ops.assistant import ProviderError
    from ops.quality.usage import observe
    from ops.reading.provider import request_review
    from ops.tests.benchmark import SOURCES, evaluate_reading, keys

    for name, (text, _) in SOURCES.items():
        try:
            with observe() as cost:
                fields, checks = request_review(text, keys(name))
        except ProviderError:
            sheet.calls.append(dict(case=name, status="unavailable", **cost))
            continue
        # A correctly formatted annotation still needs source evidence.
        flagged = any(a["status"] not in ("agrees", "located") for a in checks.values())
        errors = evaluate_reading(sheet, name, fields, "provider", unsupported=flagged)
        sheet.calls.append(dict(case=name, status="mismatch" if errors else "matched", **cost))


def initialize(model):
    if os.environ.get("PORTFOLD_ENV") == "production":
        raise ValueError("Run evaluation in an isolated development environment.")
    keep = (
        {"PORTFOLD_MODEL_TARIFFS", "PORTFOLD_OPENAI_API_KEY", "PORTFOLD_OPENAI_API_KEY_FILE"}
        if model
        else set()
    )
    for k in list(os.environ):
        if k.startswith("PORTFOLD_") and k not in keep:
            del os.environ[k]
    os.environ.update(
        DJANGO_SETTINGS_MODULE="portfold.test_settings",
        PORTFOLD_ENV="test",
        PORTFOLD_MODEL=model or "offline",
        PORTFOLD_DATABASE_URL="sqlite:///:memory:",
    )
    sys.path.insert(0, str(ROOT))
    import django

    django.setup()
    from django.conf import settings

    if model and not settings.OPENAI_API_KEY:
        raise ValueError("Live mode requires a separately authorized model and API key.")


def git(*args):
    run = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return run.stdout.strip() if not run.returncode else None


def validate_previous(report, path):
    if not path:
        return
    from ops.tests.benchmark import compare

    try:
        prior = json.loads(path.read_text(encoding="utf-8"))
        return compare(report, prior)
    except (KeyError, AttributeError, TypeError, OSError, ValueError) as error:
        raise ValueError(
            "Expected a readable prior report for the same samples and scope."
        ) from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report",
        type=Path,
        required=True,
        help="New JSON path. Existing files are never overwritten.",
    )
    parser.add_argument(
        "--compare", type=Path, help="Earlier JSON report on identical cases and provider scope."
    )
    parser.add_argument(
        "--live-model",
        metavar="ID",
        help="Authorize billable transmission of the six synthetic reader texts only, to this model.",
    )
    args = parser.parse_args()
    if args.report.exists() or not args.report.parent.is_dir():
        parser.error("Select a new report filename in an existing directory.")
    if args.live_model is not None and not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,120}", args.live_model):
        parser.error("Invalid model ID.")
    try:
        initialize(args.live_model)
    except ValueError as error:
        parser.error(str(error))

    from django.test import override_settings

    from ops.tests.benchmark import SHEET, Sheet
    from portfold.verification import ProductRunner

    sheet = Sheet(bool(args.live_model))
    try:
        validate_previous(sheet.report(), args.compare)
    except ValueError as error:
        parser.error(str(error))
    start = datetime.now(UTC).isoformat()
    revision = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain")
    token = SHEET.set(sheet)
    try:
        with override_settings(OPENAI_API_KEY=""):
            failures = ProductRunner(product="base", interactive=False, verbosity=0).run_tests(
                ["ops.tests.test_ai_evaluation"]
            )
    finally:
        SHEET.reset(token)
    if args.live_model and not failures:
        provider(sheet)
    report = sheet.report()
    success = not failures and all(
        not r["failed"] and not r["missing"] for r in report["metrics"].values()
    )
    report.update(
        revision=revision,
        dirty=dirty != "" if dirty is not None else None,
        started=start,
        finished=datetime.now(UTC).isoformat(),
        product="base",
        database="isolated-sqlite",
        scenario_failures=failures,
        passed=success,
        requested_model=args.live_model,
        provider_scope="live-synthetic-reader" if args.live_model else "not-run",
        unverified=[
            "field outcomes",
            "staff time savings",
            "vendor invoices",
            "provider: business actions and answers",
        ]
        + (
            []
            if args.live_model
            and len(sheet.calls)
            and all(v["status"] != "unavailable" for v in sheet.calls)
            else ["provider: complete reader suite"]
        ),
    )
    if args.compare:
        report["comparison"] = validate_previous(report, args.compare)
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        out.write("\n")
    print(f"{report['edition']} · {report['provider_scope']} · {args.report}")
    for key, row in sorted(report["metrics"].items()):
        print(
            f"{key:32} {row['passed']}/{row['measured']} passed, {row['missing']} missing",
            row.get("confusion", ""),
        )
    if args.compare:
        stats = report["comparison"]
        print(f"{len(stats['changes'])} changes, {stats['regressions']} regressions")
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
