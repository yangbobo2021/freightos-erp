# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare the actual specialist directory to the forwarder's recorded responsibilities."""

from collections import defaultdict

from ops import product
from ops.boards.views import BOARDS, MODULES
from ops.models import Role

from .reference_scope import BASE, read_csv, selected

TARGET = BASE.parent / "responsibilities.md"


def partition(boards, decisions, outcomes):
    core = {row["id"] for row in selected(outcomes, "base")}
    entries = {}
    for row in decisions:
        slug = row.get("board")
        if slug in entries or slug not in boards or not (row.get("decision") or "").strip():
            raise ValueError(f"Missing or duplicate duty for {slug}")
        board = boards[slug]
        if product.option(board):
            raise ValueError(f"Independent operation in the basic directory: {slug}")
        owner = row.get("role")
        if (
            owner not in Role.values
            or owner in product.FIELD
            or owner not in board.read
            or not (
                owner in board.write
                or any(owner in (c.roles or ()) for c in board.commands.values())
            )
        ):
            raise ValueError(f"Unavailable operating role {owner} for {slug}")
        goals = (row.get("goals") or "").split()
        if not goals or len(goals) != len(set(goals)) or set(goals) - core:
            raise ValueError(f"Missing or inapplicable forwarding outcome for {slug}: {goals}")
        entries[slug] = row
    operators = defaultdict(list)
    for slug, board in boards.items():
        if board.slug != slug or board.module not in MODULES:
            raise ValueError(f"Unknown directory entry {slug}")
        if slug in entries:
            continue
        option = product.option(board)
        if not option:
            raise ValueError(f"Explain the forwarding duty for {slug} in docs/scope/boards.csv")
        if option not in product.OPTIONS:
            raise ValueError(f"Unclassified specialist board {slug}")
        operators[option].append(slug)
    if product.BASE != set(entries):
        raise ValueError(
            "Unknown forwarding boards: " + ", ".join(sorted(product.BASE - set(entries)))
        )
    if set(operators) != set(product.OPTIONS):
        raise ValueError("Unrepresented extension in directory")
    return entries, dict(operators)


def render(entries, operators):
    lines = [
        "<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->",
        "# 货代专业作业与独立经营的边界",
        "",
        f"在「业务目录」登记的 {len(BOARDS)} 项作业中，{len(entries)} 项属于货代基本职责，"
        f"{sum(map(len, operators.values()))} 项归入 {len(operators)} 类单独授权的经营扩展。"
        "每位员工看到的作业取决于所在机构和岗位。",
        "",
        "这里仅列专业作业。委托、单票、账单、运营分析和智能作业等主菜单能力另见[基本业务边界](scope.md)。"
        "代表岗位是可以参与办理的岗位之一。复核、单据状态和放行凭据按各环节要求执行。"
        "责任编号用于查找[业务目标和测试](capabilities.md)，实际覆盖以执行记录和独立核实为准。",
    ]
    for key, label in MODULES.items():
        slugs = [slug for slug in entries if BOARDS[slug].module == key]
        if not slugs:
            continue
        lines += [
            "",
            "## " + label.split("|")[0],
            "",
            "| 作业 | 代表岗位 | 需要办理的事 | 责任编号 |",
            "|---|---|---|---|",
        ]
        for slug in slugs:
            row = entries[slug]
            zh, en = BOARDS[slug].info()["title"]
            goals = "、".join(row["goals"].split())
            lines.append(
                f"| {zh} · {en} | {Role(row['role']).label} | {row['decision']} | {goals} |"
            )
    lines += [
        "",
        "## 独立经营范围",
        "",
        "下列作业在默认配置下关闭。仅当机构承担对应经营职责时才需要考虑开通。"
        "现有作业可按单独授权维护，扩展的新开发留待后续评估。"
        "专业报关、库存、设备、运输工具和场站等独立经营仍有各自的交付和外部条件。",
        "",
        "| 授权范围 | 依赖 | 项数 | 归属的作业 |",
        "|---|---|---:|---|",
    ]
    for key, title in product.OPTIONS.items():
        prerequisites = "、".join(product.REQUIRES.get(key, ())) or "无"
        items = "、".join(BOARDS[slug].info()["title"][0] for slug in sorted(operators[key]))
        lines.append(f"| {title} `{key}` | {prerequisites} | {len(operators[key])} | {items} |")
    lines += [
        "",
        "## 维护",
        "",
        "按[职责清单](scope/boards.csv)核查新增作业及对应岗位。"
        "运行 `.venv/bin/python scripts/check_suites.py --write-catalog` 重建目录。"
        "使用 `.venv/bin/python scripts/check_suites.py --complete` 比对现有文件、业务范围与可执行测试。",
    ]
    return "\n".join(lines) + "\n"


def check(write=False, target=TARGET):
    entries, operators = partition(
        BOARDS, read_csv(BASE / "boards.csv"), read_csv(BASE / "outcomes.csv")
    )
    content = render(entries, operators)
    if write:
        target.write_text(content, encoding="utf-8")
    if not target.exists() or target.read_text(encoding="utf-8") != content:
        raise ValueError(
            "Specialist directory changed. Run python scripts/check_suites.py --write-catalog"
        )
    print(f"Specialist boards: {len(entries)} forwarding, {len(BOARDS) - len(entries)} operator")
