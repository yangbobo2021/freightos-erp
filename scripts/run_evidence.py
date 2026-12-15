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


def supported(counts):
    return any(n for _, n in counts) and all(v == n for v, n in counts)


def by_track(table):
    from scripts.reference_scope import CORE, TRACKS

    groups = defaultdict(list)
    for goal, counts in table:
        if goal["track"] not in CORE:
            raise ValueError("Expected only forwarding goals")
        groups[goal["track"]].append(counts)
    yield "| 基本能力 | 目标数 | 现有引用均成功 | 未全部成功 | 缺浏览器引用 |"
    yield "|---|---:|---:|---:|---:|"
    browser = SURFACES.index("browser")
    for track in CORE:
        rows = groups[track]
        passed = sum(supported(counts) for counts in rows)
        absent = sum(not counts[browser][1] for counts in rows)
        yield f"| {TRACKS[track]} | {len(rows)} | {passed} | {len(rows) - passed} | {absent} |"


def next_steps(rev):
    repo = "https://github.com/yangbobo2021/freightos-erp"
    source = f"{repo}/blob/{rev}"
    return [
        "",
        "## 待接通与独立核实",
        "",
        f"- [智能作业]({source}/docs/intelligence.md)中的外部模型调用使用模拟响应。启用真实模型前须确认处理范围、授权与实测质量。",
        f"- 承运人、海关、银行等真实连接和各地资格须由对应机构核实。查看[对标范围与独立验收条件]({source}/docs/benchmark.md)。",
        f"- 生产环境须另行验证[部署与切换]({source}/docs/deployment.md)，并在隔离环境使用受控备份进行[恢复演练]({source}/docs/recovery.md)。",
        "",
        "## 复现步骤",
        "",
        f"以下命令适用于已发布的提交。准备 Git、Python 3.12、uv、Node.js 22.12 以上版本、PostgreSQL 服务端与客户端及 Chrome。参阅[验证指南]({source}/docs/verification.md)和[持续集成设置]({source}/.github/workflows/ci.yml)。",
        "",
        "```sh",
        "(",
        "set -eu",
        "workdir=$(mktemp -d)",
        f'git clone {repo}.git "$workdir/portfold"',
        'cd "$workdir/portfold"',
        f"git checkout --detach {rev}",
        "uv sync --frozen",
        "npm --prefix web ci --no-fund --no-audit",
        "export PORTFOLD_CHECK_RUN=recheck-$(.venv/bin/python -m uuid)",
        "PORTFOLD_BROWSER=chrome ./scripts/verify.sh --postgres base",
        '.venv/bin/python scripts/check_suites.py --complete --observed "$PORTFOLD_CHECK_RUN"',
        'echo "$workdir/portfold/.local/checks/$PORTFOLD_CHECK_RUN/"',
        ")",
        "```",
        "",
        "最后一行给出新报告目录。请对照 `summary.md` 和 `scenarios.csv`。若校验提前退出，请先查看失败任务的日志。",
    ]


def write_report(folder, name, rev, goals, evidence, results, issues, native=None):
    table = list(matrix(goals, evidence, results))
    if not table or any(not any(total for _, total in counts) for _, counts in table):
        issues.append("Unrepresented forwarding goal")
    complete = sum(supported(counts) for _, counts in table)
    overview = [
        "# 货代基本能力执行记录",
        "",
        f"提交 `{rev}` · 运行 `{name}`",
        "",
        "## 实测结果",
        "",
        "只统计基本版场景。见同批 `scenarios.csv` 的逐条例证，无目标引用的通用测试也计入环境总数。",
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
        *by_track(table),
        "",
        "每项目标只在一个类别下计数。缺浏览器引用可与其他列重叠。下表的数字为成功数 / 对应场景数，横线表示该项目在该环境没有基本版引用。",
        "",
        "### 逐项核对",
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
    if native:
        items, refs = native
        states = list(matrix(items, refs, results))
        passed = sum(supported(counts) for _, counts in states)
        if passed != len(items):
            issues.append("Incomplete IR-003 results")
        overview += [
            "",
            "## 第二阶段交付项",
            "",
            f"同次基本版场景覆盖 {len(items)} 项，其中现有引用均成功 {passed} 项。分层检查独立于浏览器。交叉引用不重复计入运行总数。",
            "",
            f"参阅[十四项核对与外部条件](https://github.com/yangbobo2021/freightos-erp/blob/{rev}/docs/native-acceptance.md)。逐用例记录见 `scenarios.csv` 的 N 编号。",
            "",
            "| 项目 | 验证范围 | SQLite | PostgreSQL | 浏览器 |",
            "|---|---|---:|---:|---:|",
        ]
        for item, counts in states:
            columns = " | ".join(f"{p}/{n}" if n else "—" for p, n in counts)
            overview.append(f"| {item['id']} | {item['goal']} | {columns} |")
        goals = [*goals, *items]
        evidence = [*evidence, *refs]
    overview.extend(next_steps(rev))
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


def verify(name, goals, evidence, backend, browser, native):
    folder = location(name)
    rev = revision()
    results, issues = read_results(
        folder, name, rev, dict(sqlite=backend, postgres=backend, browser=browser)
    )
    write_report(folder, name, rev, goals, evidence, results, issues, native)
    print("Forwarding test evidence:", folder.relative_to(ROOT) / "summary.md")
    if issues:
        raise SystemExit("; ".join(issues))


if __name__ == "__main__":
    location(os.environ["PORTFOLD_CHECK_RUN"])
    print(revision())
