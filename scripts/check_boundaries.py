# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check Python dependency direction and ownership without importing the application."""

import argparse
import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

# Shared history up to the forwarding baseline predates per-module migration names.
BASELINE = 193
# Reviewed edges for legacy mixed entry points. Never expand this set to add new features.
LEGACY = {
    ("ops.agenda.operations", "ops.decisions.referrals"),
    ("ops.agenda.operations", "ops.decisions.visibility"),
    ("ops.billing.runs", "ops.decisions.visibility"),
    ("ops.contracts.options", "ops.decisions.scoring"),
    ("ops.dispatches.plans", "ops.decisions.scoring"),
    ("ops.documents", "ops.reading.confirmation"),
    ("ops.documents", "ops.reading.grid"),
    ("ops.documents", "ops.reading.intake"),
    ("ops.extraction", "ops.reading"),
    ("ops.extraction", "ops.reading.grid"),
    ("ops.extraction", "ops.reading.labels"),
    ("ops.extraction", "ops.reading.measures"),
    ("ops.extraction", "ops.reading.profile"),
    ("ops.extraction", "ops.reading.routes"),
    ("ops.finder", "ops.decisions.visibility"),
    ("ops.insights", "ops.reading.calls"),
    ("ops.metrics.branches", "ops.questions.context"),
    ("ops.metrics.modeluse", "ops.reading.calls"),
    ("ops.metrics.recommendations", "ops.decisions.prebill.outcome"),
    ("ops.metrics.recommendations", "ops.decisions.results"),
    ("ops.metrics.recommendations", "ops.decisions.billplans"),
    ("ops.metrics.views", "ops.questions.context"),
    ("ops.notices.podai", "ops.assistant"),
    ("ops.notices.podai", "ops.reading.calls"),
    ("ops.notices.podai", "ops.reading.commit"),
    ("ops.notices.podai", "ops.reading.provider"),
    ("ops.notices.views", "ops.reading.commit"),
    ("ops.notices.views", "ops.reading.intake"),
    ("ops.payables.reader", "ops.assistant"),
    ("ops.payables.reader", "ops.reading.calls"),
    ("ops.payables.views", "ops.reading.commit"),
    ("ops.payables.views", "ops.reading.intake"),
    ("ops.portal.inquiries", "ops.decisions.clarify"),
    ("ops.portal.inquiries", "ops.decisions.intake"),
    ("ops.portal.remit_mail", "ops.reading.intake"),
    ("ops.vision", "ops.reading"),
}


def layer(module):
    _, _, name = module.partition(".")
    first = name.split(".")[0]
    if not module.startswith("ops.") or first in {"apps", "urls", "management", "interfaces"}:
        return 7
    if first == "adapters":
        return 1
    if first in {"foundation", "facts", "localization", "regions"} or name == "continuity.gate":
        return 2
    if first in {"kernel", "money", "movement", "pricing", "models"} or name.endswith(".models"):
        return 3
    if first in {"semantics", "policies"}:
        return 4
    if first in {"assistant", "questions", "decisions", "reading", "intents", "intelligence"}:
        return 6
    return 5


def imports(tree, module, package, modules):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        if isinstance(node, ast.ImportFrom):
            target = node.module or ""
            if node.level:
                target = resolve_name(
                    "." * node.level + target, module if package else module.rpartition(".")[0]
                )
            for alias in node.names:
                direct = target + "." + alias.name
                yield node.lineno, direct if direct in modules else target
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            f = node.func
            if (isinstance(f, ast.Name) and f.id in {"__import__", "import_module"}) or (
                isinstance(f, ast.Attribute) and f.attr == "import_module"
            ):
                value = node.args[0].value
                if isinstance(value, str) and value and not value.startswith("."):
                    yield node.lineno, value


def owner(module):
    return "freight" if module == "ops.models" else module.split(".")[1]


def structure(path, owners):
    """A schema migration names one owning module. Shared graph ordering stays in Django."""
    name = path.stem
    version, _, suffix = name.partition("_")
    if not version.isdigit() or int(version) <= BASELINE:
        return
    domain = suffix.split("_")[0]
    if domain not in set(owners.values()):
        yield f"{name}: undeclared migration owner {domain}"
    tree = ast.parse(path.read_text())
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            continue
        attr = call.func.attr
        if attr in ("RunPython", "RunSQL", "SeparateDatabaseAndState"):
            continue
        kwargs = {k.arg: k.value for k in call.keywords}
        key = (
            "new_name"
            if attr == "RenameModel"
            else ("model_name" if "model_name" in kwargs else "name")
        )
        arg = kwargs.get(key)
        if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str):
            continue
        model = arg.value.lower()
        if (actual := owners.get(model)) and actual != domain:
            yield f"{name}:{call.lineno}: {model} belongs to {actual}, not {domain}"
        if attr == "CreateModel" and model not in owners:
            yield f"{name}:{call.lineno}: missing model owner for {model}"


def check(root):
    paths = {}
    for path in sorted((root / "ops").rglob("*.py")):
        parts = path.relative_to(root).with_suffix("").parts
        if len(parts) < 2 or parts[1] in {"migrations", "tests"}:
            continue
        paths[".".join(parts).removesuffix(".__init__")] = path
    edges = set()
    owners = {}
    errors = []
    for module, path in paths.items():
        tree = ast.parse(path.read_text(), filename=str(path))
        if module.endswith(".models"):
            for item in tree.body:
                if isinstance(item, ast.ClassDef):
                    owners[item.name.lower()] = owner(module)
        for line, target in imports(tree, module, path.stem == "__init__", paths):
            prefix = target.split(".")[0]
            if (
                module.startswith("ops.kernel")
                and prefix not in sys.stdlib_module_names
                and not target.startswith("ops.kernel")
            ):
                errors.append(f"{module}:{line}: value kernel must be standalone, imports {target}")
            if prefix not in {"ops", "portfold", "web"}:
                continue
            if target == "ops":
                continue
            if layer(module) < layer(target):
                edge = (module, target)
                edges.add(edge)
                if edge not in LEGACY:
                    errors.append(
                        f"{module}:{line}: L{layer(module)} imports {target} L{layer(target)}"
                    )
    if root.resolve() == Path(__file__).resolve().parents[1]:
        for module, target in sorted(LEGACY - edges):
            errors.append(f"Remove obsolete exception: {module} -> {target}")
    for path in sorted((root / "ops/migrations").glob("*.py")):
        errors.extend(structure(path, owners))
    print(
        f"Checked {len(paths)} modules, {len(owners)} model declarations for ownership and {len(edges)} legacy edges."
    )
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    issues = check(parser.parse_args().root)
    if issues:
        raise SystemExit("\n".join(dict.fromkeys(issues)))
