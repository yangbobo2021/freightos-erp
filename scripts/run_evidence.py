# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Match actual test events to this revision's independent forwarding objectives."""

import csv
import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from unittest import TextTestResult

ROOT = Path(__file__).resolve().parents[1]
SURFACES = ("sqlite", "postgres", "browser")
NAMES = ("SQLite", "PostgreSQL", "Playwright")
STATES = ("passed", "failed", "skipped")
FIELDS = {"version", "run", "revision", "product", "surface", "ok", "tests"}


def location(run):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", run):
        raise ValueError("Use a distinct alphanumeric run ID with optional - or _")
    return ROOT / ".local" / "checks" / run


def revision():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Start verification from a clean checkout.")
    return git("rev-parse", "HEAD")


def reference(test):
    file, cls, fn = test.id().rsplit(".", 2)
    if not file.startswith("ops.tests."):
        raise ValueError("Unexpected test origin")
    return file.replace(".", "/") + ".py::" + cls + "." + fn


class Events(TextTestResult):
    """Only report success for a real success callback including successful cleanup."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.observed = []

    def startTest(self, test):
        self.observed.append([reference(test), "failed"])
        super().startTest(test)

    def addSuccess(self, test):
        if self.observed[-1][0] != reference(test):
            raise ValueError("Unexpected test event order")
        self.observed[-1][1] = "passed"
        super().addSuccess(test)

    def addSkip(self, test, reason):
        # setUpClass skips have no startTest event. The manifest still expects each case.
        if (
            self.observed
            and test.id().startswith("ops.tests.")
            and self.observed[-1][0] == reference(test)
        ):
            self.observed[-1][1] = "skipped"
        super().addSkip(test, reason)

    def save(self, engine):
        name = os.environ["PORTFOLD_CHECK_RUN"]
        rev = os.environ["PORTFOLD_CHECK_REVISION"]
        surface = {"sqlite": "sqlite", "postgresql": "postgres"}[engine]
        data = dict(
            version=1,
            run=name,
            revision=rev,
            product="base",
            surface=surface,
            ok=self.wasSuccessful() and self.testsRun == len(self.observed),
            tests=self.observed,
        )
        folder = location(name)
        folder.mkdir(exist_ok=True, parents=True)
        (folder / (surface + ".json")).write_text(
            json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8"
        )


def inspect(data, name, rev, surface, expected):
    """A test assertion, a skipped case and a never-started case have distinct meanings."""
    if (
        not isinstance(data, dict)
        or set(data) != FIELDS
        or type(data["version"]) is not int
        or data["version"] != 1
        or (data["run"], data["revision"], data["surface"], data["product"])
        != (name, rev, surface, "base")
        or type(data["ok"]) is not bool
        or not isinstance(data["tests"], list)
    ):
        raise ValueError(f"{surface}: mismatched run, revision, product or format")
    observed = {}
    for row in data["tests"]:
        if (
            not isinstance(row, list)
            or len(row) != 2
            or not isinstance(row[0], str)
            or row[0] in observed
            or row[0] not in expected
            or row[1] not in STATES
        ):
            raise ValueError(f"{surface}: invalid, duplicate or out-of-scope event")
        observed[row[0]] = row[1]
    return {ref: observed.get(ref, "missing") for ref in sorted(expected)}


def read_results(folder, name, rev, manifests):
    values = {}
    issues = []
    for surface in SURFACES:
        target = manifests[surface]
        source = folder / (surface + ".json")
        try:
            if not target:
                raise ValueError(f"{surface}: empty manifest")
            data = json.loads(source.read_text(encoding="utf-8"))
            values[surface] = inspect(data, name, rev, surface, target)
            if not data["ok"] or any(s != "passed" for s in values[surface].values()):
                issues.append(f"{surface}: incomplete or unsuccessful checks")
        except (OSError, ValueError, TypeError):
            values[surface] = dict.fromkeys(sorted(target), "missing")
            issues.append(f"{surface}: missing or invalid result file")
    return values, issues


def matrix(goals, evidence, results):
    refs = defaultdict(set)
    for item in evidence:
        refs[item["id"]].add(item["test"])
    for goal in goals:
        group = refs[goal["id"]]
        by_surface = []
        for surface in SURFACES:
            relevant = results[surface].keys() & group
            passed = sum(results[surface][r] == "passed" for r in relevant)
            by_surface.append((passed, len(relevant)))
        yield goal, by_surface


def write_report(folder, name, rev, goals, evidence, results, issues):
    table = list(matrix(goals, evidence, results))
    if not table or any(not any(total for _, total in counts) for _, counts in table):
        issues.append("Unrepresented forwarding goal")
    complete = sum(
        any(n for _, n in counts) and all(v == n for v, n in counts) for _, counts in table
    )
    overview = [
        "# 货代基本能力执行记录",
        "",
        f"提交 `{rev}` · 运行 `{name}`",
        "",
        "仅统计默认货代范围内实际执行的场景。各环境的数字为成功数 / 对应场景数。空栏表示该项尚无该环境的基本场景引用。扩展场景不计入。",
        "",
        "| 环境 | 成功 | 失败 | 跳过 | 缺失 |",
        "|---|---:|---:|---:|---:|",
    ]
    for surface, title in zip(SURFACES, NAMES, strict=True):
        counts = Counter(results[surface].values())
        overview.append(
            "| " + title + " | " + " | ".join(str(counts[k]) for k in (*STATES, "missing")) + " |"
        )
    overview += [
        "",
        f"{len(table)} 项中有 {complete} 项的现有基本场景引用均运行成功。这不能证明未覆盖的流程、独立验收、地区认证或外部服务已经完成。",
        "",
    ]
    overview.extend("- " + issue for issue in issues)
    overview += [
        "",
        "| 目标 | 工作结果 | SQLite | PostgreSQL | 浏览器 |",
        "|---|---|---:|---:|---:|",
    ]
    for g, counts in table:
        columns = [f"{p}/{n}" if n else "—" for p, n in counts]
        overview.append(
            "| "
            + g["id"]
            + " | "
            + g["goal"].replace("|", "\\|")
            + " | "
            + " | ".join(columns)
            + " |"
        )
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "summary.md").write_text("\n".join(overview) + "\n", encoding="utf-8")
    links = defaultdict(set)
    keys = {g["id"] for g in goals}
    for e in evidence:
        if e["id"] in keys:
            links[e["test"]].add(e["id"])
    with (folder / "scenarios.csv").open("w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["revision", "run", "surface", "status", "goals", "test"])
        for surface in SURFACES:
            for ref, status in results[surface].items():
                out.writerow([rev, name, surface, status, " ".join(sorted(links[ref])), ref])


def verify(name, goals, evidence, backend, browser):
    folder = location(name)
    rev = revision()
    results, issues = read_results(
        folder, name, rev, dict(sqlite=backend, postgres=backend, browser=browser)
    )
    write_report(folder, name, rev, goals, evidence, results, issues)
    print("Forwarding test evidence:", folder.relative_to(ROOT) / "summary.md")
    if issues:
        raise SystemExit("; ".join(issues))


if __name__ == "__main__":
    location(os.environ["PORTFOLD_CHECK_RUN"])
    print(revision())
