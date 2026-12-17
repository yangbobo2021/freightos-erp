# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Cross-check React route ownership, permission scopes and public view discovery.

Uses metadata only. The product suite exercises the HTTP API and browser journeys.
"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]

# Dedicated station desks and the client portal do not expose the staff planner.
# Classify a new mounting surface here instead of letting it bypass the directory.
MOUNTS = {
    "workspace.tsx": (
        "/people",
        "*",
        "/work/:slug/:id?",
        "*",
        "pattern",
        '"/"+kind',
        '"/"+kind+"/:id"',
        "*",
    ),
    "client/index.tsx": (
        "/client/home",
        '"/client/"+to',
        '"/client/"+to+"/:id"',
        "/client/access",
        "*",
    ),
}
ID = re.compile(r"^[a-zA-Z0-9_.-]{1,120}$")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def compare(name, actual, expected):
    left, right = Counter(actual), Counter(expected)
    require(left == right, f"{name}: missing {right - left}, unexpected {left - right}")


def client(source, panels, rail, collections, roles):
    compare(
        "React routes",
        map(tuple, source["routes"]),
        ((file, v) for file, paths in MOUNTS.items() for v in paths),
    )
    compare("renderers", source["panels"], panels)
    compare("sidebar", source["rail"], rail)
    compare("collection routes", source["collections"], collections)
    compare("access roles", source["roles"], roles)
    portal = source["portal"]
    compare("portal pages", (v["path"] for v in portal), {v["path"] for v in portal})
    require(
        all(ID.fullmatch(v["path"]) and v["permission"] for v in portal), "Unscoped client page"
    )


def variants(product):
    for size in range(len(product.OPTIONS) + 1):
        for subset in combinations(product.OPTIONS, size):
            try:
                yield product.validate(subset)
            except ValueError:
                continue


def verify_name(index, view, english):
    """The displayed menu name, with its natural suffix, must resolve or offer a real choice."""
    from ops.intelligence import targets
    from ops.intelligence.agent.destinations import decide

    def plan(label):
        question = f"Open the {label} page." if english else f"打开{label}视图。"
        row = dict(parts=[1], subject=question, limits=[])
        key, reason = decide(index, dict(keys=["view." + view.key]), row)
        return key, reason, row

    label = targets.name(view, english)
    key, reason, row = plan(label)
    if reason == "choice":
        require(
            view.key in row.get("candidates", ()) and not view.requires,
            f"{view.key}: the named entry {label} is not an available choice",
        )
        label = targets.qualified(view, english)
        key, reason, row = plan(label)
    require(
        key == view.key and not reason and row.get("binding") == "label",
        f"{view.key}: {label} is shadowed, ambiguous or unverified",
    )


def census():
    from django.urls import get_resolver

    get_resolver().url_patterns
    from ops import product
    from ops.access import STATION_BOARDS
    from ops.boards import catalogue
    from ops.boards.base import BOARDS
    from ops.foundation.roles import COMMERCIAL, Role
    from ops.intelligence.targets import Index
    from ops.interaction import directory
    from ops.interaction.opening import PREREQUISITES
    from ops.interaction.routes import GROUPS, LEDGER, PAGES, RFQ
    from ops.metrics.views import REPORTS
    from ops.models import Workspace
    from ops.semantics.catalogue import INTERNAL, allowed
    from ops.semantics.rfq import STAGES

    compare("roles", Role.values, (*INTERNAL, *STATION_BOARDS, Role.HR))
    ids = {v.key for v in PAGES}
    compare("page IDs", [v.key for v in PAGES], ids)
    compare("ledger", [v.key for v in PAGES if v.ledger], LEDGER)
    compare("record prerequisites", {v.requires for v in PAGES if v.requires}, PREREQUISITES.keys())
    require(all(v.module in catalogue.MODULES for v in BOARDS.values()), "Unclassified workflow")
    require(
        all(v.roles and set(v.roles) <= set(INTERNAL) for v in PAGES),
        "Page role outside the staff surface",
    )
    require(all(not v.rail or v.rail in GROUPS for v in PAGES), "Unknown menu group")
    for v in PAGES:
        require(
            (":" in v.path) == bool(v.requires), f"{v.key}: missing selection or unbound parameter"
        )
        require(v.path.startswith("/") and not v.path.startswith("//"), f"{v.key}: unsafe route")
    grants = list(variants(product))
    discovered = set()
    subjects = {}
    scopes = defaultdict(set)
    examples = []
    rail, panels, collections = set(), set(), set()
    checks = bindings = 0
    for grant in grants:
        workspace = Workspace(pk=1, extensions=grant)
        for role in product.roles(workspace):
            checks += 1
            expected = {
                k
                for k, b in BOARDS.items()
                if role in b.read
                and (not product.option(b) or product.option(b) in grant)
                and k in STATION_BOARDS.get(role, (k,))
            }
            visible = (
                {b.slug for b in catalogue.visible(workspace, role)} if role != Role.HR else set()
            )
            compare(
                f"workflow scopes {grant} {role}", visible, expected if role != Role.HR else set()
            )
            discovered.update(visible)
            # For all intermediate product combinations check the only generated
            # product-dependent views. Also cross-check every single grant with
            # prerequisites, the base product and the fully configured product.
            if (
                grant
                and len(grant) != len(product.OPTIONS)
                and not any(set(grant) == {key, *product.REQUIRES.get(key, ())} for key in grant)
            ):
                continue
            req = SimpleNamespace(
                member=SimpleNamespace(role=role),
                workspace=workspace,
                commercial=role in COMMERCIAL,
            )
            shell = directory.shell(workspace, role)
            index = Index(req)
            views = index.views
            if role not in INTERNAL:
                require(
                    not views and not any(shell.values()),
                    f"{role}: staff views on a dedicated desk",
                )
                continue
            compare(
                f"workflows for {role}", (k[5:] for k in views if k.startswith("work.")), expected
            )
            compare(
                f"pages for {role}",
                (k for k in views if k in ids),
                (v.key for v in PAGES if role in v.roles),
            )
            compare("client subjects", shell["subjects"], allowed(role).keys())
            for page in views.values():
                if page.requires and page.requires != "office":
                    root = page.path.split("/:id")[0]
                    require(
                        shell["records"].get(root) == page.requires,
                        f"{role}: unavailable record context on {page.key}",
                    )
            compare(
                "subject analyses",
                (k[9:] for k in views if k.startswith("analysis.")),
                allowed(role).keys(),
            )
            compare(
                "enquiry stages",
                (k[5:] for k in views if k.startswith("rfqs.")),
                STAGES.keys() if role in RFQ.roles else (),
            )
            observable = [r for r in REPORTS if r.available(role, req.commercial)]
            compare(
                "reports",
                (k[7:] for k in views if k.startswith("report.")),
                (r.key for r in observable),
            )
            compare(
                "measures",
                (k for k in views if k.startswith("metric.")),
                (f"metric.{r.key}.{m.key}" for r in observable for m in r.measures),
            )
            if grant and len(grant) != len(product.OPTIONS):
                continue
            for lang in (0, 1):
                projected = index.projection(lang)
                exposed = index.model_context(lang)
                compare(
                    "model-visible IDs",
                    [
                        *exposed["views"],
                        *(
                            f"view.metric.{report}.{metric}"
                            for report, measures in exposed["measures"].items()
                            for metric in measures
                        ),
                    ],
                    projected.keys(),
                )
                require(
                    exposed["view_context"].keys() <= exposed["views"].keys(),
                    "Page metadata outside the allowed projection",
                )
                compare("planner keys", projected.keys(), ("view." + k for k in views))
                for k, v in views.items():
                    verify_name(index, v, lang)
                    bindings += 1
                    require(
                        v.label[lang] and v.label[lang] in projected["view." + k],
                        f"{k}: missing public label",
                    )
            compare(
                "distinct destinations",
                [v.url for v in views.values()],
                {v.url for v in views.values()},
            )
            compare(
                "menu", [v["key"] for v in shell["rail"]], (v.key for v in views.values() if v.rail)
            )
            compare(
                "settlement tabs",
                [v["path"] for v in shell["ledger"]],
                (v.path for v in views.values() if v.ledger),
            )
            rail.update(v["key"] for v in shell["rail"])
            panels.update(v["id"] for v in shell["panels"])
            collections.update(shell["collections"])
            patterns = list(shell["panels"])
            samples = set()
            for k in shell["collections"]:
                patterns.extend((dict(id=k, pattern="/" + k), dict(id=k, pattern="/" + k + "/:id")))
                samples.add((f"/{k}/97", k))
            compare(
                "route patterns", (v["pattern"] for v in patterns), {v["pattern"] for v in patterns}
            )
            for v in views.values():
                require(ID.fullmatch(v.key), f"Invalid public view key {v.key}")
                scopes[v.key].add(str(role))
                subjects[v.key] = v
                path = v.path.split("/:id")[0] + "/97" if v.requires else v.path
                samples.add((path, v.component))
                if v.key.startswith("work."):
                    samples.add((path + "/97", v.component))
            for item in shell["panels"]:
                pattern = re.sub(r":\w+\??", "97", item["pattern"])
                samples.add((pattern, item["id"]))
            examples.append(dict(role=role, patterns=patterns, examples=sorted(samples)))
    compare("workflows visible in a staff or dedicated role", discovered, BOARDS.keys())
    compare("registered pages", ids.intersection(subjects), ids)
    source = json.loads(
        subprocess.run(
            ["node", "web/scripts/view-inventory.mjs"],
            cwd=ROOT,
            capture_output=False,
            stdout=subprocess.PIPE,
            input=json.dumps(examples),
            text=True,
            check=True,
        ).stdout
    )
    client(source, panels, rail, collections, Role.values)
    print(
        f"Checked {checks} role/product combinations ({len(grants)} profiles), "
        f"{bindings} localised name checks, {len(panels)} panels, {len(collections)} collections, {len(BOARDS)} boards, "
        f"{len(REPORTS)} reports, {len(source['portal'])} separately granted portal modules, "
        f"{len(subjects)} distinct staff destinations including {sum(bool(v.requires) for v in subjects.values())} with prerequisites."
    )
    separate = {
        (str(role), "/work/" + slug) for role, boards in STATION_BOARDS.items() for slug in boards
    }
    separate.add((str(Role.HR), "/people"))
    for key in ("home", "access", *(v["path"] for v in source["portal"])):
        separate.add(("client", "/client/" + key))
    return subjects, scopes, separate


def check_rendered(folder, subjects, scopes, separate):
    """Require a working browser observation of every distinct staff key."""
    from urllib.parse import urlsplit

    files = list(folder.glob("*/views.jsonl"))
    require(files, "No browser coverage in the supplied directory")
    seen = []
    for path in sorted(files):
        for line in path.read_text().splitlines():
            record = json.loads(line)
            key = record["key"]
            role = record.get("role", "admin")
            require(key in subjects and role in scopes[key], f"{key}: unexpected role or view")
            view = subjects[key]
            method = "office-switch" if view.requires == "office" else "open"
            require(record.get("via") == method, f"{key}: missing evidence for {method}")
            actual = urlsplit(record["path"])
            require(
                not actual.scheme and not actual.netloc and not actual.fragment,
                f"{key}: invalid destination",
            )
            if view.requires:
                root = re.escape(view.path.split("/:id")[0])
                require(
                    re.fullmatch(root + r"/[1-9]\d*", actual.path),
                    f"{key}: unexpected record path",
                )
            else:
                require(record["path"] == view.url, f"{key}: expected {view.url}")
            require(
                not record["failures"]
                and record["heading"].strip()
                and "/api/overview/" in record["responses"],
                f"{key}: did not complete with the application and its data",
            )
            seen.append(key)
    compare("browser observations", seen, subjects.keys())
    print(f"Verified {len(seen)} distinct loaded staff destinations against the directory.")
    independent = []
    for path in folder.glob("*/restricted.jsonl"):
        for line in path.read_text().splitlines():
            record = json.loads(line)
            require(record["heading"].strip(), "Missing the separately granted page heading")
            independent.append((record["role"], record["path"]))
    compare("independently granted destinations", independent, separate)
    print(f"Verified {len(independent)} separate station, personnel and portal entries.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--rendered", type=Path, help="Playwright view audit output directory")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    os.environ.update(
        DJANGO_SETTINGS_MODULE="portfold.settings",
        PORTFOLD_ENV="test",
        PORTFOLD_DATABASE_URL="sqlite:///:memory:",
        PORTFOLD_SANDBOX="",
    )
    import django

    django.setup()
    subjects, scopes, separate = census()
    if args.rendered:
        check_rendered(args.rendered, subjects, scopes, separate)
    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8-sig") as stream:
            rows = csv.writer(stream)
            rows.writerow(("key", "zh", "en", "path", "component", "requires", "roles"))
            for key, v in sorted(subjects.items()):
                rows.writerow(
                    (key, *v.label, v.url, v.component, v.requires, " ".join(sorted(scopes[key])))
                )


if __name__ == "__main__":
    main()
