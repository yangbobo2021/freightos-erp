# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve a stable key to a typed view using the caller's current grants."""

from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import Conflict
from ..dialogue import references
from ..explore import library
from ..explore.service import Query
from .directory import by_key

PREREQUISITES = {
    "air-files": ("请先选中一份航空档案。", "Select one air file first."),
    "flights": ("请先选中一个航班。", "Select one flight first."),
    "customers": ("请先选中一个客户。", "Select one customer first."),
    "briefs": ("请先选中一份作业方案。", "Select one work plan first."),
    "ocean-bookings": (
        "请先选中一份可跟进的海运订舱。",
        "Select one ocean booking eligible for review first.",
    ),
    "office": (
        "请先在机构对比中核对范围，再选择目标机构。",
        "Check the scope and select an office in Branch comparison first.",
    ),
}


class NeedsRecord(ValidationError):
    def __init__(self, page):
        self.requirement = page.requires
        super().__init__(PREREQUISITES[page.requires][0])


def selected_path(req, page, source):
    required = page.requires
    records = references.normalize(source.get("selected", []))
    # Office reports use a comparison with a time range and an explicit workspace switch.
    # A guessed branch id or a default report cannot stand in for this choice.
    if required == "office" or len(records) != 1 or records[0]["kind"] != required:
        raise NeedsRecord(page)
    ref = records[0]
    row = references.grouped(req, records)[required, ref["id"]]
    if ref.get("version", row["observed"]) != row["observed"]:
        raise Conflict()
    if required == "ocean-bookings" and row["facts"].get("state") not in (
        "confirmed",
        "requested",
        "change",
        "cancelling",
    ):
        raise NeedsRecord(page)
    route = page.path.split("/:id")[0] + "/" + str(ref["id"])
    return dict(route=route, selected=[references.pointer(row)])


def resolve(req, key, source):
    page = by_key(req, key)
    result = dict(destination=key, route=page.path)
    if page.requires:
        result.update(selected_path(req, page, source))
    elif key.startswith("saved."):
        _, uid, version = key.split(".")
        ref = dict(uid=uid, version=int(version))
        record = library.guard(req, dict(library=ref), live=True)
        result.update(Query(req, record.parameters).view, library=ref)
    elif key.startswith("analysis."):
        result["kind"] = dict(page.query)["kind"]
    else:
        if page.kind:
            result["kind"] = page.kind
        if page.query:
            result["filters"] = dict(page.query)
    return result


def guard(req, view):
    """Re-check the destination when restoring history, including a changed role or product."""
    if not view or not (key := view.get("destination")):
        return
    page = by_key(req, key)
    path = page.path
    if page.requires:
        selected = references.normalize(view.get("selected", []))
        if len(selected) != 1 or selected[0]["kind"] != page.requires or page.requires == "office":
            raise PermissionDenied()
        references.grouped(req, selected)
        path = path.split("/:id")[0] + "/" + str(selected[0]["id"])
    if view.get("route") != path:
        raise PermissionDenied()
    if key.startswith("saved."):
        library.guard(req, view)
    elif key.startswith(("report.", "metric.")):
        if not all(view.get("filters", {}).get(k) == v for k, v in page.query):
            raise PermissionDenied()
