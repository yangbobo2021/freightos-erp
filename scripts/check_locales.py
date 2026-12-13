# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Guard staff and customer validation templates used by the forwarding product."""

import ast
import json
import re
from pathlib import Path
from string import Formatter

OPS = Path(__file__).resolve().parents[1] / "ops"
SKIP = frozenset(
    "tests migrations agency supply warehouse fulfilment bonded borders cds duty entries excise "
    "liner lowvalue ncts rail railnet river road tariff transit yard".split()
)
CJK = re.compile("[\u3400-\u9fff]")
MESSAGES = {
    "ensure": 1,
    "demand": 1,
    "RegexValidator": 1,
    "ValidationError": 0,
    "Conflict": 0,
    "PermissionDenied": 0,
    "NotFound": 0,
    "ParseError": 0,
    "ProviderError": 0,
    "localized": 0,
    "message": 0,
}


def literals(node):
    if isinstance(node, ast.Dict):
        for value in node.values:
            yield from literals(value)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for value in node.elts:
            yield from literals(value)
    elif isinstance(node, ast.IfExp):
        yield from literals(node.body)
        yield from literals(node.orelse)
    elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Dict):
        yield from literals(node.value)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str) and CJK.search(node.value):
        yield node.value
    elif isinstance(node, (ast.JoinedStr, ast.BinOp)) and CJK.search(ast.unparse(node)):
        raise ValueError(f"Use localized() with numbered placeholders on line {node.lineno}")


def messages(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            getattr(t, "id", None) == "default_detail" for t in node.targets
        ):
            yield from literals(node.value)
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        index = MESSAGES.get(name)
        if name == "Response" and any(
            k.arg == "status"
            and isinstance(k.value, ast.Constant)
            and isinstance(k.value.value, int)
            and k.value.value >= 400
            for k in node.keywords
        ):
            index = 0
        if index is not None:
            if len(node.args) > index:
                yield from literals(node.args[index])
            for k in node.keywords:
                if k.arg in ("detail", "message", "data"):
                    yield from literals(k.value)


def unique(pairs):
    found = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"Duplicate English entry for {key}")
        found[key] = value
    return found


def slots(template):
    result = []
    for _, name, spec, conversion in Formatter().parse(template):
        if name is None:
            continue
        if not name.isdecimal() or spec or conversion:
            raise ValueError(f"Invalid placeholder in {template}")
        result.append(name)
    return sorted(result)


def check(root=OPS):
    needed = {}
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if SKIP.intersection(relative.parts):
            continue
        try:
            for source in messages(ast.parse(path.read_text(encoding="utf-8"))):
                needed[source] = relative
        except ValueError as error:
            raise ValueError(f"{relative} {error}") from error
    data = json.loads(
        (root / "localization/en.json").read_text(encoding="utf-8"), object_pairs_hook=unique
    )
    problems = []
    for source, path in needed.items():
        target = data.get(source)
        if not isinstance(target, str) or not target.strip() or CJK.search(target):
            problems.append(f"{path} missing English for {source}")
        elif slots(source) != slots(target):
            problems.append(f"{path} changed placeholders for {source}")
    for source in data.keys() - needed.keys():
        problems.append(f"Unused English entry for {source}")
    if problems:
        raise ValueError("\n".join(problems))
    return len(needed)


if __name__ == "__main__":
    try:
        print(f"{check()} forwarding validation messages checked")
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
