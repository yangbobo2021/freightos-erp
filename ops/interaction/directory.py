# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Enumerate the same authorised destinations for navigation, search and planning."""

from dataclasses import replace

from rest_framework.exceptions import PermissionDenied

from ..boards.catalogue import MODULES, visible
from ..semantics.catalogue import INTERNAL, allowed
from ..semantics.rfq import STAGES
from .routes import (
    AIR_CENTER,
    ANALYTICS,
    BOARD_ALIASES,
    LEDGER,
    PAGES,
    PERFORMANCE,
    RFQ,
    WORK,
    pair,
)

ANALYSIS = next(v for v in PAGES if v.key == "explore")


def workflows(workspace, role):
    subjects = allowed(role)
    for board in visible(workspace, role):
        key = "work." + board.slug
        info = board.info()
        title = "|".join(info["title"])
        yield replace(
            WORK.variant(key, title, route="/work/" + board.slug),
            kind=board.slug if board.slug in subjects else "",
            aliases=BOARD_ALIASES.get(board.slug, ()),
            context=MODULES[board.module],
            purpose="|".join(info["subtitle"]),
            category="作业|Workflow",
            rail=WORK.rail if key == AIR_CENTER else "",
            section=AIR_CENTER if board.module == "air" else WORK.key,
        )


def pages(workspace, role):
    if role not in INTERNAL:
        return
    for page in PAGES:
        if role in page.roles:
            yield page
            if page is WORK:
                yield from workflows(workspace, role)


def mounts(items):
    panels = {}
    for v in items:
        if v.collection:
            continue
        name, pattern = v.component, v.template
        if panels.setdefault(name, pattern) != pattern:
            raise ValueError(f"Multiple route patterns for {name}")
        if v is ANALYTICS:
            # Old performance links can still be visited in a commercial role.
            panels["performance"] = PERFORMANCE.path
        if v.key == "remittances":
            panels["remittance-detail"] = v.path + "/:id"
    return panels


def record_map(items, role):
    """Publish handle types, never individual handles, for list and detail pages."""
    from ..application.history import EXTRAS

    kinds = set(allowed(role)) | {k for k, (_, roles, _) in EXTRAS.items() if role in roles}
    roots = {}
    for v in items:
        if v is ANALYSIS or v.query:
            continue
        source = v.key[5:] if v.key.startswith("work.") else v.collection
        kind = v.requires or v.kind or source
        if kind not in kinds:
            continue
        path = v.path.split("/:id")[0]
        if roots.setdefault(path, kind) != kind:
            raise ValueError(f"Ambiguous record context for {path}")
    return roots


def shell(workspace, role):
    """Small, record-free bootstrap. No report measures, names of saved views or data."""
    items = list(pages(workspace, role))
    panels = mounts(items)
    rail = []
    accounts = {}
    sections = {}
    for v in items:
        if v.rail:
            link = v.link()
            if v.key == AIR_CENTER:
                link["name"] = pair("空运中心|Air freight")
            rail.append(dict(**link, group=v.rail, count=v.count))
        if v.ledger:
            accounts[v.key] = dict(path=v.path, name=pair(v.ledger))
        if not v.query and ":" not in v.path:
            sections[v.path] = v.section or v.key
        elif v.requires:
            sections[v.path.split("/:")[0]] = v.section
    paths = {item["key"]: item["path"] for item in rail}
    return dict(
        rail=rail,
        ledger=[accounts[k] for k in LEDGER if k in accounts],
        panels=[dict(id=key, pattern=pattern) for key, pattern in panels.items()],
        collections=[v.collection for v in items if v.collection],
        records=record_map(items, role),
        subjects=list(allowed(role)) if role in INTERNAL else [],
        sections={path: paths[key] for path, key in sections.items() if key in paths},
    )


def standard(req):
    from ..metrics.views import visible as reports

    role = req.member.role
    if role not in INTERNAL:
        return
    yield from pages(req.workspace, role)
    if role in RFQ.roles:
        for stage, title in STAGES.items():
            zh, en = pair(title)
            yield RFQ.variant(
                "rfqs." + stage,
                f"客户询价 · {zh}|Enquiries · {en}",
                query=(("stage", stage),),
                aliases=(zh + "的客户询价", zh + "的询价", zh + "询价", en + " enquiries"),
            )
    for key, subject in allowed(role).items():
        zh, en = pair(subject.title)
        yield ANALYSIS.variant(
            "analysis." + key,
            f"{zh}分析视图|{en} analysis",
            query=(("kind", key),),
            aliases=(zh + "分析表", zh + "业务视图"),
        )
    home = ANALYTICS if req.commercial else PERFORMANCE
    for r in reports(req).values():
        query = (("report", r.key),)
        yield replace(
            home.variant("report." + r.key, r.title, query=query, purpose=r.note),
            category="报表|Report",
        )
        for measure in r.measures:
            yield replace(
                home.variant(
                    f"metric.{r.key}.{measure.key}",
                    measure.title,
                    query=(*query, ("metric", measure.key)),
                ),
                category="指标|Measure",
                context=r.title,
                purpose=measure.note,
            )


def saved(req):
    """Private titles are only available for local search, never model metadata."""
    from ..explore import library

    for item in library.directory(req)["results"]:
        uid = item["uid"]
        title = item["title"]
        # A user title is a single literal in both locales.
        yield replace(
            ANALYSIS.variant(f"saved.{uid}.{item['version']}", title, query=(("saved", uid),)),
            category="已保存视图|Saved view",
            kind=item["kind"],
        )


def catalogue(req):
    # Permission snapshot lives for one read only. No cross-role or cross-workspace cache.
    result = {}
    for page in standard(req):
        if page.key in result:
            raise ValueError(f"Duplicate view {page.key}")
        result[page.key] = page
    return result


def places(req):
    result = []
    for v in (*standard(req), *saved(req)):
        if v.requires:
            continue
        item = v.place()
        if v.key.startswith("work."):
            from ..boards.base import BOARDS

            board = BOARDS[v.key[5:]].info()
            item["terms"].extend([*board["noun"], *board["subtitle"]])
        result.append(item)
    return result


def by_key(req, key):
    if not isinstance(key, str) or not 1 <= len(key) <= 120:
        raise PermissionDenied()
    if key.startswith("saved."):
        entries = saved(req)
    else:
        entries = standard(req)
    for page in entries:
        if key == page.key:
            return page
    raise PermissionDenied("当前空间或岗位不可访问这个视图。")
