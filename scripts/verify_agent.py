# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile saved live runs locally. Never call a provider or create a business record."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.check_agent import (  # noqa: E402
    COST,
    DEFAULT_JOURNEYS,
    MODEL,
    PROVIDER,
    CheckFailed,
    evidence_digests,
)

QUESTIONS = {
    "enquiry": ("dual", "draft"),
    "comparison": ("bids",),
    "finance": ("impact",),
    "language": ("new-words",),
    "freight": ("freight",),
    "work": ("work",),
    "ownership": ("source-duty", "assigned-duty"),
    "navigation": ("nav-rfq", "nav-dwell", "nav-inbox", "nav-air"),
}
VIEWS = {
    "enquiry": ("rates", "suppliers", "contact", "draft-contents", "resumed"),
    "comparison": ("tradeoff",),
    "finance": ("impact-detail",),
    "freight": ("feature-0", "feature-1", "feature-2"),
    "work": ("work-data",),
    "ownership": ("duty-proof", "duty-step", "duty-mobile"),
    "navigation": ("nav-desk", "nav-analysis", "nav-restored", "nav-inbox-page", "nav-air-page"),
}
PRODUCT = [
    "ops",
    ":(exclude)ops/tests",
    "portfold",
    "web/src",
    "web/scripts/check-agent.mjs",
    "scripts/agent_sample.py",
    "scripts/check_agent.py",
    "scripts/check_glm.py",
    "web/package-lock.json",
    "uv.lock",
]


def require(valid, check):
    if not valid:
        raise CheckFailed(check)


def verify_bids(row):
    """Bind display evidence to each bid in the new, empty, independently seeded database."""
    start = date.fromisoformat(row["today"]) + timedelta(days=1)
    deadline = start + timedelta(days=4)
    require(
        f"备货日 {start}" in row["answer"]
        and f"要求交付日 {deadline}" in row["answer"]
        and "蓝帆样品航运 成本最低" in row["answer"]
        and "蒲公英航空 预计早 2 天到达，多 USD 65.10" in row["answer"],
        "Reversed carrier roles, wrong deadline or wrong price premium.",
    )
    # One synthetic RFQ and its two offers, inserted in that order by agent_sample.
    rows = {r["label"]: r for r in row["rows"]}
    require(len(rows) == len(row["rows"]) == 2, "Expected one row per supplier.")
    for name, cost, days, tag, other, reference in [
        ("蓝帆样品航运", "USD 562.50", 4, "同组最低", "同组最快", "/rfqs/1#bid-1"),
        ("蒲公英航空", "USD 627.60", 2, "同组最快", "同组最低", "/rfqs/1#bid-2"),
    ]:
        item = rows[name + " · 机场到机场"]
        eta = start + timedelta(days=days)
        require(
            item["value"] == cost
            and item["to"] == reference
            and tag in item["note"]
            and other not in item["note"]
            and f"预计到达 {eta}" in item["note"]
            and "预计满足交期" in item["note"],
            "Price, arrival or source reference does not belong to " + name,
        )


NAVIGATION = {
    "nav-rfq": ("rfqs", "/rfqs", False),
    "nav-dwell": ("ownership.analysis", "/responsibilities?tab=analysis", False),
    "nav-inbox": ("inbox", "/inbox", True),
    "nav-air": ("work.air-files", "/work/air-files", True),
}


def verify_navigation(row):
    expected, url, phone = NAVIGATION[row["id"]]
    view = row["interaction"]["view"]
    choices = [g for g in row["goals"] if g["kind"] == "open"]
    require(len(choices) == 1, "A single page was requested.")
    goal = choices[0]
    require(
        row["interaction"] == dict(level=1, operations=[dict(op="open", view=expected)], view=view)
        and view["destination"] == goal["proposed_view"] == expected
        and goal["binding"] in ("label", "semantic")
        and goal["navigation"] == view
        and goal["reads"][0]["tool"] == "open_view"
        and row["visited"] == goal["reads"][0]["to"] == url
        and row["sameThread"]
        and row["phone"] is phone,
        "The model, stored selection and browser did not agree.",
    )
    if row["id"] == "nav-rfq":
        require(
            row["question"] == "打开客户询价视图。" and row["start"] == "shipments",
            "The reported question and original shipment context were not exercised.",
        )
    if phone:
        heading = {"inbox": "委托收件箱", "work.air-files": "航空档案"}[expected]
        require(heading in row["heading"], "The new phone screen had not rendered.")
    if row["id"] == "nav-dwell":
        require(
            goal["binding"] == "semantic"
            and goal["subject"] == row["question"]
            and goal["evidence"] == "passage",
            "The paraphrase was not bound directly to the cited request.",
        )
    if row["id"] == "nav-air":
        require(
            any(r["tool"] == "get_business_calendar" for g in row["goals"] for r in g["reads"]),
            "The mixed question lost its calendar read.",
        )


def check_answer(row, duties=None):
    key = row["id"]
    goals = row["goals"]
    paths = [p["key"] for p in row["choices"]]
    cards = [c for g in goals for c in g["cards"]]
    reads = [r["tool"] for g in goals for r in g["reads"]]
    require(
        row["passed"]
        and row["protocol"] == 2
        and row["mode"] == PROVIDER
        and row["degraded"] is False
        and row["editableAction"] is False
        and row["pending"] == 0
        and goals
        and all(g["status"] == "grounded" for g in goals),
        "Incomplete coverage: " + key,
    )
    if key in NAVIGATION:
        verify_navigation(row)
    elif key in ("dual", "new-words"):
        expected = ["rfq.rates", "rfq.supplier"]
        if key == "new-words":
            expected.reverse()
        require(
            paths == expected
            and len(goals) == 2
            and all(
                g["cards"][0]["key"] == ref and g["kind"] == "how" and g["text"].strip()
                for g, ref in zip(goals, expected, strict=True)
            ),
            "The two separate actions do not match the order of the question.",
        )
        instruction = goals[expected.index("rfq.supplier")]["text"]
        require(
            "可编辑" in instruction and "不外发也不登记" in instruction,
            "An unbound contact procedure has no verified draft boundary.",
        )
        require(
            all(
                w in row["answer"]
                for w in ("可用运价", "复制草稿", "登记供应商询价", "回填", "不会发信")
            ),
            "The procedure lacks a verified effect.",
        )
    elif key == "draft":
        doc = next((c.get("document") for c in cards if c["key"] == "rfq.supplier"), "")
        require(
            doc
            and "CNPVG" in doc
            and "DEFRA" in doc
            and "星桥样品贸易" not in doc
            and "4.20" not in doc
            and all(g["kind"] == "prepare" and not g["text"] for g in goals)
            and "登记只记录已发生的联系，不会发信" in row["answer"]
            and row["sameThread"]
            and row["editRestored"],
            "Missing draft or handover.",
        )
    elif key == "bids":
        verify_bids(row)
        require(
            "compare_bids" in reads
            and row["comparison"] == "cost_speed_tradeoff"
            and any(g.get("reviewed") and g["text"] for g in goals)
            and all(w in row["answer"] for w in ("USD 65.10", "早 2 天", "附加费", "要求交付日")),
            "Bid evidence, deadlines, total purchase costs or verification missing.",
        )
    elif key in ("source-duty", "assigned-duty"):
        source = key == "source-duty"
        expected = duties["dispatch" if source else "handle"]
        claim = "负责分派" if source else "负责经办"
        require(
            expected["name"] in row["answer"]
            and expected["number"] in row["answer"]
            and claim in row["answer"]
            and "get_work_responsibility" in reads,
            "Current owner or duty is unsupported.",
        )
        proof = row["ownership"]
        require(
            proof["count"] == 1
            and proof["holders"]
            == [{k: expected[k] for k in ("number", "member", "span", "capacity")}],
            "Answer does not reconcile to the source duty.",
        )
        if source:
            require(
                proof["stage"] == "source"
                and proof["visible"] == 3
                and proof["scope"] == "desk"
                and any(g["kind"] == "how" for g in goals)
                and {"rfq.rates", "rfq.supplier"}.intersection(c["key"] for c in cards)
                and "分派期限" in row["answer"]
                and row["visited"] == f"/rfqs/{expected['id']}#suppliers",
                "No actionable procedure or wrong supplier destination.",
            )
        else:
            require(
                proof["scope"] == "inbox"
                and row["visited"] == f"/responsibilities/enquiry/{expected['id']}",
                "The selected enquiry did not open its own duty history.",
            )
    elif key == "impact":
        changes = [
            (r["before"], r["after"])
            for c in cards
            if c["key"] == "cash.reverse"
            for r in c.get("impact", [])
        ]
        require(
            changes == [("USD 50.00", "USD 85.08"), ("USD 0.00", "USD 70.01")]
            and "105.09" in row["answer"],
            "Incorrect reversal preview.",
        )
    elif key == "freight":
        require(
            paths == ["air.space", "ocean.confirm", "profit.report"],
            "Missing independent freight paths.",
        )
    elif key == "work":
        require(
            {"get_me", "get_business_calendar", "get_my_tasks"} <= set(reads)
            and row["agendaCount"] >= 1
            and "林航" in row["answer"],
            "Live employee, date or task evidence missing.",
        )
    return len(goals)


def reconcile(folder):
    report = json.loads((folder / "report.json").read_text())
    require(
        report["mode"] == "live"
        and report["training"] is True
        and not report["extensions"]
        and report["model"] == MODEL
        and report["passed"] is True
        and not report["dirty"],
        "Require a passed live run from a clean synthetic training checkout.",
    )
    revision = report["commit"]
    require(re.fullmatch(r"[a-f0-9]{40}", revision), "No application revision.")
    require(
        subprocess.run(["git", "diff", "--quiet", revision, "--", *PRODUCT], cwd=ROOT).returncode
        == 0,
        "Runtime changed since the observation. Run live checks on this revision.",
    )
    journeys = report["journeys"]
    require(
        bool(journeys)
        and set(journeys) <= QUESTIONS.keys()
        and len(set(journeys)) == len(journeys),
        "Journeys are missing or repeated.",
    )
    expected = [q for j in journeys for q in QUESTIONS[j]]
    files = evidence_digests(folder)
    pictures = [*expected, *(v for j in journeys for v in VIEWS.get(j, ()))]
    require(
        report["files"] == files and all(f"{p}.png" in files for p in pictures),
        "Missing or changed browser evidence.",
    )
    require(
        not report["changed_tables"]
        and report["before"] == report["after"]
        and len(report["after"]) >= 25,
        "Business records have changed.",
    )
    for table, count in {
        "ops_supplierbid": 2,
        "ops_quote": 0,
        "ops_payment": 2,
        "ops_remittance": 1,
    }.items():
        require(
            report["after"][table]["rows"] == count,
            "Unexpected synthetic finance or sales population.",
        )
    if "ownership" in journeys:
        require(
            report["after"]["ops_enquiry"]["rows"] == 3
            and report["after"]["ops_dutyspan"]["rows"] >= 3
            and report["after"]["ops_dutyroster"]["rows"] == 1
            and report["after"]["ops_dutyoffer"]["rows"] == 0,
            "Missing independent ownership evidence.",
        )
    answers = json.loads((folder / "browser.json").read_text())
    require(
        len(answers) == report["answered"] and [a["id"] for a in answers] == expected,
        "Missing answers.",
    )
    if "navigation" in journeys:
        require(
            report["navigation"]
            == {
                str(a["calls"][0]["id"]): NAVIGATION[a["id"]][0]
                for a in answers
                if a["id"] in NAVIGATION
            },
            "Persisted destinations and model receipts differ.",
        )
    receipts = report["calls"]
    require(
        [i["id"] for a in answers for i in a["calls"]] == [c["id"] for c in receipts]
        and len(set(c["id"] for c in receipts))
        == len(receipts)
        == report["budget"]
        == sum(COST[j] for j in journeys),
        "Model attempts or receipts do not match.",
    )
    calls = {c["id"]: c for c in receipts}
    total = 0
    for answer in answers:
        total += check_answer(answer, report.get("duties"))
        scopes = ["context", "tool_results"] if answer["id"] == "bids" else ["context"]
        require([r["scope"] for r in answer["calls"]] == scopes, "Incorrect sharing scope.")
        for r in answer["calls"]:
            require(
                r["status"] == "returned"
                and r["model"] == r["served_model"] == MODEL
                and r["provider"] == PROVIDER
                and r["usage"]["input"] > 0
                and r["usage"]["output"] > 0
                and all(
                    calls[r["id"]][k] == r[k]
                    for k in ("scope", "status", "provider", "served_model", "usage", "elapsed_ms")
                ),
                "Provider audit differs from what the user saw.",
            )
    return dict(
        mode="recheck_saved_live_evidence",
        run=folder.name,
        commit=revision,
        assets=report["assets"],
        journeys=journeys,
        questions=len(answers),
        goals=total,
        actual_calls=len(receipts),
        new_calls=0,
        input_tokens=sum(c["usage"]["input"] for c in receipts),
        output_tokens=sum(c["usage"]["output"] for c in receipts),
        unchanged_tables=len(report["after"]),
        screenshots=len(pictures),
    )


def verify_copy(rows):
    """Rebuild the plain copy with the product renderer, without live records or a provider."""
    import secrets

    require(
        "django" not in sys.modules and os.environ.get("PORTFOLD_ENV") != "production",
        "Recheck from a fresh development process.",
    )
    os.environ.update(
        DJANGO_SETTINGS_MODULE="portfold.test_settings",
        PORTFOLD_ENV="test",
        PORTFOLD_DATABASE_URL="sqlite:///:memory:",
        PORTFOLD_SANDBOX="",
        PORTFOLD_SECRET_KEY=secrets.token_urlsafe(64),
    )
    import django

    django.setup()
    from ops.intelligence.agent.orchestrator import plain

    for row in rows:
        require(
            row["answer"] == "\n\n".join(plain(g) for g in row["goals"]),
            "Copied answer differs from the verified steps and results.",
        )
    return len(rows)


def ui(output):
    """Exercise the regular offline GLM browser suite and reconcile the copyable text."""
    if os.environ.get("PORTFOLD_ENV") == "production":
        raise CheckFailed("This command requires a development checkout.")
    tags = ("dual-desk", "dual-phone", "blocked", "gap")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("PORTFOLD_")
        or k in {"PORTFOLD_BROWSER", "PORTFOLD_TEST_ASSETS", "PORTFOLD_BROWSER_QUICK"}
    }
    with tempfile.TemporaryDirectory(prefix="question-ui-") as scratch:
        folder = Path(scratch)
        env.update(PORTFOLD_AGENT_UI_EVIDENCE=scratch, PORTFOLD_BROWSER_PROVIDER="bigmodel")
        proc = subprocess.run(
            ["npm", "--prefix", "web", "run", "e2e", "--", "tests/capabilities.spec.ts"],
            cwd=ROOT,
            env=env,
        )
        if output:
            for p in folder.iterdir():
                if p.is_file() and p.suffix in (".png", ".json"):
                    shutil.copyfile(p, Path(output) / p.name)
        require(proc.returncode == 0, "Offline browser suite failed.")
        rows = [json.loads((folder / (name + ".json")).read_text()) for name in tags]
        return dict(mode="simulated_provider_browser", new_calls=0, copy_checks=verify_copy(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--offline-ui",
        action="store_true",
        help="Run local Playwright coverage with simulated transport only.",
    )
    parser.add_argument("run", nargs="*", help="Directory names from scripts/check_agent.py --live")
    parser.add_argument(
        "--require",
        choices=list(QUESTIONS),
        action="append",
        help="Require specific journeys. By default all six are required.",
    )
    args = parser.parse_args()
    if args.offline_ui:
        if args.run or args.require:
            parser.error("Do not combine offline tests with saved observations.")
        try:
            print(json.dumps(ui(os.environ.get("ACCEPTANCE_EVIDENCE_DIR")), indent=2))
        except (OSError, ValueError, CheckFailed) as exc:
            print(f"FAIL offline UI verification: {exc}", file=sys.stderr)
            return 1
        return 0
    if not args.run or any(not re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{6}", r) for r in args.run):
        parser.error("Expected one or more saved live run IDs")
    base = ROOT / ".local" / "agent-checks"
    try:
        require(len(args.run) <= len(QUESTIONS), "Too many runs.")
        folders = [base / run for run in args.run]
        summaries, answers, journeys = [], [], []
        for folder in folders:
            require(
                folder.is_dir()
                and not folder.is_symlink()
                and not any(p.is_symlink() for p in folder.iterdir()),
                "Not a saved run.",
            )
            run = reconcile(folder)
            summaries.append(run)
            answers.extend(json.loads((folder / "browser.json").read_text()))
            journeys.extend(run["journeys"])
        require(
            len({(s["commit"], s["assets"]) for s in summaries}) == 1,
            "Run revisions or frontend builds differ.",
        )
        require(
            set(args.require or DEFAULT_JOURNEYS) <= set(journeys)
            and len(journeys) == len(set(journeys)),
            "Required journeys are missing or repeated across runs.",
        )
        summary = dict(
            mode="recheck_saved_live_evidence",
            runs=summaries,
            journeys=journeys,
            **{
                k: sum(s[k] for s in summaries)
                for k in (
                    "questions",
                    "goals",
                    "actual_calls",
                    "new_calls",
                    "input_tokens",
                    "output_tokens",
                    "screenshots",
                )
            },
            copy_checks=verify_copy(answers),
        )
        dest = os.environ.get("ACCEPTANCE_EVIDENCE_DIR")
        if dest:
            for folder in folders:
                target = Path(dest) / folder.name
                target.mkdir(exist_ok=False)
                for name in ["report.json", *evidence_digests(folder)]:
                    shutil.copyfile(folder / name, target / name)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    except CheckFailed as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError):
        print("FAIL incomplete or unreadable saved evidence.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
