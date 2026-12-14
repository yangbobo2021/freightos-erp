# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Audit the public product inventory without redistributing vendor page content."""

import argparse
import ast
import csv
import hashlib
import re
import sys
import unicodedata
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "docs" / "scope"
SOURCES = {
    "forward": "https://www.cargowise.com/cargowise-value-pack/features-and-modules-freight-forwarding/",
    "customs": "https://www.cargowise.com/cargowise-value-pack/features-and-modules-customs-clearance-pack/",
    "warehouse": "https://www.cargowise.com/cargowise-value-pack/features-and-modules-contract-warehouse-pack/",
    "land": "https://www.cargowise.com/cargowise-value-pack/features-and-modules-land-transport-pack/",
}


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).strip().lower().split())


def digest(value):
    return hashlib.sha256(normalized(value).encode()).hexdigest()


class Inventory(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.table = 0
        self.group = 0
        self.in_row = False
        self.skip = None
        self.icon_count = 0
        self.cell = 0

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        if tag == "table" and "cvp-table" in classes:
            self.group += 1
            self.table = self.group
        if tag == "tr":
            self.cell = 0
            self.in_row = True
            self.title = ""
            self.lines = []
            self.audiences = []
        if tag == "td" and self.in_row:
            self.cell += 1
        if "info-icon" in classes:
            self.icon_count += 1
            if not self.in_row or not self.table or self.cell != 1:
                raise ValueError("Feature marker outside expected table")
            self.title = attr.get("title", "")
        if (tag == "sup" or "badge" in classes) and self.in_row:
            self.skip = tag
        if tag == "img" and self.cell > 1 and self.in_row:
            self.audiences.append(attr.get("alt", ""))

    def handle_data(self, data):
        if self.in_row and self.cell == 1 and not self.skip:
            self.lines.append(data)
        if self.in_row and self.cell > 1 and data.strip() and not self.skip:
            self.audiences.append(data.strip())

    def handle_endtag(self, tag):
        if self.skip == tag:
            self.skip = None
        if tag == "table":
            self.table = 0
        if tag == "tr" and self.in_row:
            name = " ".join("".join(self.lines).strip().split())
            if self.table and self.cell and name:
                self.rows.append((self.table, name, self.title, " ".join(self.audiences)))
            self.cell = 0
            self.in_row = False


def parse(page):
    inv = Inventory()
    inv.feed(page)
    inv.close()
    if not inv.rows or inv.icon_count > len(inv.rows):
        raise ValueError("Incomplete feature tables. Check source layout.")
    return inv.rows


def fetch(offline):
    for source, url in SOURCES.items():
        if offline:
            body = (offline / (source + ".html")).read_text()
        else:
            request = Request(
                url,
                headers={
                    "User-Agent": "Portfold-Inventory/1.0 (+https://github.com/yangbobo2021/freightos-erp)",
                    "Accept": "text/html",
                },
            )
            with urlopen(request, timeout=25) as stream:
                data = stream.read(4_000_001)
                if len(data) > 4_000_000:
                    raise ValueError("Unexpected source size")
                body = data.decode("utf-8")
        for i, (group, name, tip, audience) in enumerate(parse(body), 1):
            yield (
                {
                    "source": source,
                    "row": str(i),
                    "table": str(group),
                    "label": digest(name),
                    "content": digest(name + "|" + tip + "|" + audience),
                },
                name,
                tip,
            )


TYPES = {"business": "业务", "network": "对接", "regional": "监管", "assurance": "独立验收"}
LABELS = {"forward": "货代", "customs": "关务", "warehouse": "合同仓", "land": "陆运"}
BASIS = {"forward": 229, "customs": 199, "warehouse": 195, "land": 198}
TRACKS = {
    "forwarding": "货代履约",
    "billing": "账单与结算",
    "analytics": "运营分析",
    "intelligence": "智能作业",
    "extension": "独立扩展",
    "external": "外部服务与核验",
}
CORE = ("forwarding", "billing", "analytics", "intelligence")


def delivery_rules(groups):
    """Review by business responsibility, independently of how the product is organised."""
    decisions = {}
    for row in groups:
        keys = (row.get("ids") or "").split()
        if (
            not keys
            or row.get("track") not in TRACKS
            or row.get("type") not in TYPES
            or not (row.get("reason") or "").strip()
        ):
            raise ValueError("Missing scope decision for " + " ".join(keys))
        for span in keys:
            m = re.fullmatch(r"([A-Z])([0-9]{3})(?:-([0-9]{3}))?", span)
            if not m:
                raise ValueError("Invalid scope range " + span)
            prefix, start, stop = m.groups()
            lo, hi = int(start), int(stop or start)
            if lo < 1 or lo > hi:
                raise ValueError("Invalid scope range " + span)
            for n in range(lo, hi + 1):
                key = f"{prefix}{n:03d}"
                if key in decisions:
                    raise ValueError("Duplicate scope decision for " + key)
                decisions[key] = row
    return decisions


def check_decisions(targets, decisions):
    seen = set()
    for row in targets:
        k = row["id"]
        expected = decisions.get(k)
        if (
            k in seen
            or not expected
            or row.get("track") != expected["track"]
            or row.get("type") != expected["type"]
        ):
            raise ValueError("Missing or inconsistent delivery scope " + k)
        seen.add(k)
    if extras := decisions.keys() - seen:
        raise ValueError("Unregistered outcome in scope decisions " + ", ".join(sorted(extras)))


def selected(targets, scope):
    if scope == "all":
        return targets
    if scope == "base":
        return [r for r in targets if r["track"] in CORE]
    return [r for r in targets if r["track"] == scope]


REQUIRED = {
    "G": 26,
    "Y": 16,
    "B": 13,
    "R": 20,
    "T": 25,
    "W": 19,
    "V": 12,
    "N": 18,
    "E": 8,
    "K": 7,
    "A": 17,
    "L": 7 + 1,
    "F": 233,
}
LINKS = {
    "Y": "https://www.cargowise.com/solutions/cargowise-forwarding/container-freight-station/",
    "B": "https://www.portbase.com/en/services/hinterland-container-notification-barge/",
    "R": "https://www.cit-rail.org/en/freight-traffic/cim-smgs/",
    "T": "https://www.cargowise.com/solutions/cargowise-transport/asset-based-transport-management/",
    "W": "https://www.cargowise.com/solutions/cargowise-warehouse/product-warehouse/",
    "V": "https://www.cargowise.com/solutions/cargowise-carrier/liner-and-agency/",
    "A": "https://www.cargowise.com/solutions/cargowise-forwarding/air/",
    "L": "https://www.cargowise.com/solutions/cargowise-transport/",
    "E": "https://www.cargowise.com/solutions/cargowise-parcel/",
    "K": "https://www.cargowise.com/solutions/cargowise-enterprise/",
}


def read_csv(file):
    with file.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def scenario_index(path):
    # Parse a shared file only once per inventory, even when it covers many outcomes.
    code = path.read_text()
    if path.suffix == ".py":
        return {
            cls.name + "." + test.name
            for cls in ast.parse(code).body
            if isinstance(cls, ast.ClassDef)
            for test in cls.body
            if isinstance(test, (ast.AsyncFunctionDef, ast.FunctionDef))
            and test.name.startswith("test_")
        }
    if path.name.endswith(".spec.ts"):
        return {item[1] for item in re.findall(r"""\btest\s*\(\s*(["'])(.*?)\1\s*,""", code)}
    return set()


def validate_test(ref, root, index):
    file, sign, selector = ref.partition("::")
    path = root / file
    if not (sign and selector and path.is_file() and path.resolve().is_relative_to(root.resolve())):
        raise ValueError("Unknown scenario: " + ref)
    if path not in index:
        index[path] = scenario_index(path)
    if selector not in index[path]:
        raise ValueError("Missing executable test: " + ref)


def check_inventory(rows, targets, evidence, root=ROOT):
    actual = Counter(r["source"] for r in rows)
    if actual != BASIS:
        raise ValueError("Unexpected source inventory " + str(actual))
    goals = {}
    for row in targets:
        k = row["id"]
        if (
            not re.fullmatch("[A-Z][0-9]{3}", k)
            or k in goals
            or row["type"] not in TYPES
            or not all(row.get(x, "").strip() for x in ("role", "domain", "goal"))
        ):
            raise ValueError("Incomplete/duplicate outcome " + k)
        goals[k] = row
    check_decisions(targets, delivery_rules(read_csv(BASE / "rules.csv")))
    if set(goals) != {f"{p}{i:03d}" for p, n in REQUIRED.items() for i in range(1, n + 1)}:
        raise ValueError("Missing independent scenario family")
    position = Counter()
    tables = Counter()
    fingerprints = {}
    for row in rows:
        key = row["source"]
        position[key] += 1
        if (
            str(position[key]) != row["row"]
            or row["table"] not in (str(tables[key]), str(tables[key] + 1))
            or row["table"] == "0"
            or not all(re.fullmatch("[a-f0-9]{64}", row[k]) for k in ("label", "content"))
        ):
            raise ValueError("Broken source index " + key + " " + row["row"])
        tables[key] = int(row["table"])
        if row["id"] not in goals or fingerprints.setdefault(row["label"], row["id"]) != row["id"]:
            raise ValueError("Unmapped source or inconsistent result " + key + " " + row["row"])
    if {k for k in goals if k.startswith("F")} != set(fingerprints.values()):
        raise ValueError("Unlinked source-based outcome")
    seen = set()
    index = {}
    for ref in evidence:
        if ref["id"] not in goals or (ref["id"], ref["test"]) in seen:
            raise ValueError("Duplicate evidence or missing outcome " + ref["id"])
        validate_test(ref["test"], root, index)
        seen.add((ref["id"], ref["test"]))


def differences(rows, latest):
    # Compare multisets first, so a late insertion does not mark every later row as changed.
    result = []
    for source in sorted({r["source"] for r in rows + latest} - SOURCES.keys()):
        result.append(f"{source}: unregistered source")
    for source in SOURCES:
        old = [(r["table"], r["label"], r["content"]) for r in rows if r["source"] == source]
        new = [(r["table"], r["label"], r["content"]) for r in latest if r["source"] == source]
        if old == new:
            continue
        result.append(
            f"{source}: +{sum((Counter(new) - Counter(old)).values())} / -{sum((Counter(old) - Counter(new)).values())}, order/content changed"
        )
        changed_at = next(
            (i for i, (a, b) in enumerate(zip(old, new), 1) if a != b), min(len(old), len(new)) + 1
        )
        result.append(f"  {source} row {changed_at} is the first differing position")
        budget = Counter(old)
        for i, entry in enumerate(new, 1):
            if budget[entry]:
                budget[entry] -= 1
            else:
                result.append(f"  {source} row {i}, fingerprint {entry[2][:12]} needs review")
        budget = Counter(new)
        for r in (row for row in rows if row["source"] == source):
            entry = (r["table"], r["label"], r["content"])
            if budget[entry]:
                budget[entry] -= 1
            else:
                result.append(f"  previous {source} row {r['row']} ({r['id']}) no exact match")
    return result


def release_checks(targets, evidence, confirmations, rev):
    checked = {r["id"] for r in evidence}
    counts = Counter(r["id"] for r in confirmations)
    signed = {r["id"]: r for r in confirmations}
    for row in targets:
        key = row["id"]
        if key not in checked and (row["type"] == "business" or row.get("track") in CORE):
            yield key + " lacks a scenario"
        if counts[key] > 1:
            yield key + " has multiple review decisions"
            continue
        ack = signed.get(key, {})
        if (
            not rev
            or ack.get("revision") != rev
            or ack.get("outcome") != "verified"
            or not (ack.get("reviewer") or "").strip()
            or not (ack.get("evidence") or "").strip()
        ):
            yield key + " pending " + row["type"] + " verification"


def summary(targets, evidence):
    known = {e["id"] for e in evidence}
    for key, label in TRACKS.items():
        targets_here = selected(targets, key)
        size = len(targets_here)
        count = sum(r["id"] in known for r in targets_here)
        yield f"| {'基本' if key in CORE else '另列'} | {label} | {size} | {count} | {size - count} |"


def report(targets, rows, evidence):
    out = [
        "<!-- SPDX-FileCopyrightText: 2026 yangbobo2021 -->",
        "# 交付核对表",
        "",
        "这份索引用于找遗漏。每行说明一个业务结果和主责方。测试数指登记在 [证据索引](scope/evidence.csv) 的场景引用，可能只覆盖其中一个环节。结果以相同提交的运行记录为准。联网、外部许可和完整场景另行核实。",
        "",
        "## 当前交付范围",
        "",
        "按[货代业务边界](scope.md)划分。基本能力合计 "
        + str(len(selected(targets, "base")))
        + " 项。扩展和外部条件保留在对照表中，单独核对。每列统计的是结果条数，不能据此计算完成率。",
        "",
        "| 范围 | 分类 | 结果 | 有测试引用 | 无引用 |",
        "|---|---|---:|---:|---:|",
        *summary(targets, evidence),
        "",
        "## 来源与边界",
        "",
    ]
    for source, url in SOURCES.items():
        out.append(f"- [{LABELS[source]}公开范围]({url}) 共 {BASIS[source]} 行")
    out += [
        "",
        f"2026-12-12 以公开页面的表格行建立 [指纹索引](scope/sources.csv)。共 {len(rows)} 行，包含不同套餐重复的功能、培训和托管服务。相同内容可以指向同一目标。行号以每个页面从上到下的数据行计，不含标题。该索引不代表厂商内部清单。",
        "",
        "另行核对"
        + "、".join(
            f"[{label}]({LINKS[key]})"
            for key, label in [
                ("V", "班轮船代"),
                ("W", "仓储作业"),
                ("T", "公路运输"),
                ("R", "铁路运输"),
                ("B", "内河运输"),
                ("Y", "场站与堆场"),
                ("A", "航空"),
                ("L", "陆运"),
                ("E", "包裹"),
                ("K", "企业"),
            ]
        )
        + "及本产品的智能作业场景。岗位为负责方，实际可读写范围由所属公司和操作权限决定。",
        "",
        "### 如何复查",
        "",
        "运行 §python scripts/reference_scope.py§ 检查清单、测试路径和本页是否同步。加 §--compare§ 从上面的四张公开表核对新增及变化项。加 §--render§ 重建本页。使用 §--release --confirmations review.csv§ 时，还需要同一提交通过独立验收的私有记录。格式见 [核查说明](benchmark.md)。",
        "",
        f"登记 {len(targets)} 项结果，其中 {len(set(e['id'] for e in evidence))} 项有关联场景。没有场景的条目保留为待核。",
        "",
    ]
    domains = {label: selected(targets, key) for key, label in TRACKS.items()}
    counts = Counter(e["id"] for e in evidence)
    rules = read_csv(BASE / "rules.csv")
    for domain, items in domains.items():
        out += [
            "## " + domain,
            "",
            "按[范围判定依据](scope/rules.csv)核查本组目标。范围和核验类型分别检查。",
            "",
            "| 类型 | 适用编号 | 划分理由 |",
            "|---|---|---|",
        ]
        for rule in rules:
            if TRACKS[rule["track"]] == domain:
                out.append(f"| {TYPES[rule['type']]} | {rule['ids']} | {rule['reason']} |")
        out += [
            "",
            "| 编号 | 业务域 | 业务结果 | 主责 | 类型 | 测试 |",
            "|---|---|---|---|---|---|",
        ]
        for r in items:
            key = r["id"]
            out.append(
                f"| {key} | {r['domain']} | {r['goal']} | {r['role']} | {TYPES[r['type']]} | {counts[key] or '待核'} |"
            )
        out += [""]
    return "\n".join(out).replace("§", chr(96))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="read the four public inventories")
    parser.add_argument("--from-dir", type=Path, help="compare local HTML exports")
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--release", action="store_true")
    parser.add_argument(
        "--scope",
        choices=("all", "base", *TRACKS),
        default="all",
        help="Limit the report on missing scenarios and the independent release check",
    )
    parser.add_argument(
        "--gaps",
        action="store_true",
        help="List outcomes lacking references to executable scenarios",
    )
    parser.add_argument("--confirmations", type=Path)
    args = parser.parse_args()
    if args.release:
        if __package__:
            from .run_evidence import revision
        else:
            from run_evidence import revision
        revision_at_start = revision()
    rows, targets, evidence = [
        read_csv(BASE / file) for file in ("sources.csv", "outcomes.csv", "evidence.csv")
    ]
    check_inventory(rows, targets, evidence)
    print(
        f"{len(rows)} source rows, {len(targets)} outcomes, {len(set(e['id'] for e in evidence))} with test references"
    )
    scoped = selected(targets, args.scope)
    if not scoped:
        raise ValueError("Empty delivery scope")
    if args.gaps or args.scope != "all":
        ids = {e["id"] for e in evidence}
        missing = [r for r in scoped if r["id"] not in ids]
        print(f"{args.scope}: {len(scoped)} outcomes, {len(missing)} without references")
        if args.gaps:
            for r in missing:
                print(r["id"], r["goal"])
    page = BASE.parent / "capabilities.md"
    expected = report(targets, rows, evidence)
    if args.render:
        page.write_text(expected)
    elif page.read_text() != expected:
        raise ValueError("Refresh docs/capabilities.md using --render")
    if args.compare or args.from_dir or args.release:
        changes = differences(rows, [r for r, _, _ in fetch(args.from_dir)])
        if changes:
            raise ValueError("\n".join(changes))
        print("All four inventories match the source snapshot")
    if args.release:
        rev = revision()
        if rev != revision_at_start:
            raise ValueError("The commit changed during the inventory check.")
        signed = read_csv(args.confirmations) if args.confirmations else []
        ids = {r["id"] for r in targets}
        if any(r.get("id") not in ids for r in signed):
            raise ValueError("Unknown outcome in independent review records.")
        gaps = list(release_checks(scoped, evidence, signed, rev))
        if gaps:
            raise ValueError(
                f"Open checks: {len(gaps)}\n" + "\n".join(gaps if args.gaps else gaps[:25])
            )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as exc:
        sys.exit(str(exc))
