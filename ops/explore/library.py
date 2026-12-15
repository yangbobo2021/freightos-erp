# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Re-authorize a private, team or office view each time it is discovered and opened."""

import gzip
import json
import unicodedata
from collections import defaultdict

from django.db.models import Exists, F, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers as s
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from ..access import (
    LEADS,
    STAFF,
    Conflict,
    check_version,
    positive_id,
    record_event,
    require,
    revise,
)
from ..actions.definition import check_keys
from ..application.history import permitted
from ..facts.history import validate, versions
from ..facts.models import Original
from ..facts.originals import read_bytes, retain
from ..foundation.fingerprints import native
from ..metrics.query import chunks
from ..teamwork.models import DeskSeat, DeskTeam
from .models import BusinessView, ViewPin, ViewSnapshot
from .service import Query, canonical

HIDDEN = (PermissionDenied, ValidationError, NotFound, Http404)
UNITS = ("private", "team", "office")


def teams(req):
    qs = DeskTeam.objects.filter(workspace=req.workspace, active=True)
    if req.member.role not in LEADS:
        qs = qs.filter(seats__workspace=req.workspace, seats__member=req.member, seats__active=True)
    return qs.order_by("name", "pk")


def visible(req):
    member = req.member
    pins = ViewPin.objects.filter(
        definition_id=OuterRef("pk"),
        workspace=req.workspace,
        member=member,
        grant=member.version,
        active=True,
    )
    authorized = DeskSeat.objects.filter(
        workspace=req.workspace,
        member_id=OuterRef("owner_id"),
        team_id=OuterRef("team_id"),
        active=True,
    )
    return (
        BusinessView.objects.filter(
            workspace=req.workspace,
            archived=False,
            owner__workspace=req.workspace,
            owner__active=True,
            owner__user__is_active=True,
            owner__role=F("owner_role"),
            owner__version=F("grant"),
        )
        .filter(
            Q(owner=member)
            | Q(audience="office", owner_role__in=LEADS)
            | Q(audience="team", team__in=teams(req))
            & (Q(owner_role__in=LEADS) | Exists(authorized))
        )
        .annotate(pinned=Exists(pins))
        .select_related("team", "owner__user")
        .order_by("-pinned", "title", "pk")
    )


def describe(req, item):
    return dict(
        uid=str(item.uid),
        version=item.version,
        title=item.title,
        owner=item.owner.user.get_full_name() or item.owner.user.username,
        mine=item.owner_id == req.member.pk,
        pinned=item.pinned,
        audience=item.audience,
        kind=item.parameters["kind"],
        team=item.team_id,
        team_name=item.team.name if item.team else None,
        updated_at=item.updated_at,
    )


def resolve(req, uid):
    obj = get_object_or_404(visible(req), uid=uid)
    try:
        Query(req, obj.parameters)
    except HIDDEN as e:
        raise NotFound() from e
    return obj


def directory(req, pinned=False):
    records = []
    for obj in visible(req):
        if pinned and not obj.pinned:
            continue
        try:
            Query(req, obj.parameters)
        except HIDDEN:
            continue
        records.append(describe(req, obj))
    return dict(
        results=records,
        teams=list(teams(req).values("id", "number", "name"))
        if not pinned and req.member.role in STAFF
        else [],
        office=req.member.role in LEADS,
    )


def pin(req, item, flag):
    if type(flag) is not bool:
        raise ValidationError("请确认是否固定到工作台。")
    scope = dict(
        definition=item, member=req.member, grant=req.member.version, workspace=req.workspace
    )
    saved = ViewPin.objects.filter(**scope).first()
    if saved:
        if saved.active == flag:
            return
        revise(saved, active=flag)
    elif flag:
        saved = ViewPin.objects.create(**scope)
    else:
        return
    record_event(req, saved, "view_pin", active=flag, view=str(item.uid), version=item.version)


def snapshots(req, item):
    qs = item.snapshots.filter(workspace=req.workspace)
    if item.owner_id != req.member.pk:
        qs = qs.filter(audience=item.audience, team_id=item.team_id)
    return qs.order_by("-revision")


def detail(req, item):
    history = []
    for shot in snapshots(req, item):
        try:
            Query(req, shot.parameters)
        except HIDDEN:
            continue
        history.append(dict(version=shot.revision, at=shot.created_at, digest=shot.result_hash))
    return dict(
        **describe(req, item), view=item.parameters, snapshots=history, digest=item.result_hash
    )


def capture(req, item, query):
    snap = ViewSnapshot.objects.create(
        workspace=req.workspace,
        definition=item,
        revision=item.version,
        parameters=item.parameters,
        audience=item.audience,
        team=item.team,
        result_hash=item.result_hash,
    )
    frame = dict(
        **query.result,
        matched=[query.pack(row) for row in query.buckets[True]],
        missing=[query.pack(row) for row in query.buckets[None]],
    )
    raw = gzip.compress(canonical(frame).encode(), compresslevel=6, mtime=0)
    snap.filename = f"view-{item.uid}-{item.version}.json.gz"
    snap.mime = "application/gzip"
    snap.document = retain(snap, snap._meta.get_field("document"), req.user, raw)
    snap.save(update_fields=["document"])


def save(req):
    data = req.data
    action = data.get("action")
    item = None
    if action not in ("create", "update", "archive", "pin"):
        raise ValidationError("请指定保存视图的操作。")
    if action != "create":
        item = resolve(req, s.UUIDField().run_validation(data.get("uid")))
        check_version(req, item)
        if action == "pin":
            check_keys(data, ("action", "uid", "pinned"))
            pin(req, item, data.get("pinned"))
            return item
        if item.owner_id != req.member.pk:
            raise PermissionDenied()
    if data.get("confirm") is not True:
        raise ValidationError("请确认视图定义、归属和分享范围。")
    if action == "archive":
        check_keys(data, ("action", "uid", "confirm"))
        revise(item, archived=True)
    else:
        check_keys(
            data,
            (
                "title",
                "action",
                "view",
                "digest",
                "audience",
                "team",
                "confirm",
                "keep",
                "pinned",
                *(["uid"] if item else []),
            ),
        )
        name = s.CharField(max_length=100).run_validation(data.get("title"))
        key = unicodedata.normalize("NFKC", name).casefold()
        group = s.ChoiceField(choices=UNITS).run_validation(data.get("audience", "private"))
        team = None
        if group == "team":
            require(req, STAFF)
            team = get_object_or_404(teams(req), pk=positive_id(data.get("team")))
        elif data.get("team") is not None:
            raise ValidationError("仅团队共享可以指定业务团队。")
        if group == "office":
            require(req, LEADS)
        keep = data.get("keep", False)
        if not isinstance(keep, bool):
            raise ValidationError("请确认是否保留结果快照。")
        query = Query(req, data.get("view")).run()
        if not data.get("digest") or data["digest"] != query.result["digest"]:
            raise Conflict()
        fields = dict(
            title=name,
            key=key,
            audience=group,
            team=team,
            parameters=native(query.view),
            result_hash=data["digest"],
        )
        if item:
            revise(item, **fields)
        else:
            item = BusinessView.objects.create(
                workspace=req.workspace,
                owner=req.member,
                owner_role=req.member.role,
                grant=req.member.version,
                **fields,
            )
        if keep:
            capture(req, item, query)
        if "pinned" in data:
            pin(req, item, data["pinned"])
    record_event(
        req,
        item,
        "business_view_" + action,
        version=item.version,
        audience=item.audience,
        team=item.team_id,
        digest=item.result_hash,
        retained=data.get("keep", False),
    )
    return item


def recheck(req, data, query):
    # A past result is not an access grant. Include every related source, not just the requested page.
    keys = defaultdict(set)
    for row in data["matched"] + data["missing"]:
        for target in (row, *row["sources"]):
            keys[target["kind"]].add(target["id"])
    for kind, ids in keys.items():
        allowed = permitted(req, kind).qs
        if any(allowed.filter(pk__in=batch).count() != len(batch) for batch in chunks(ids)):
            raise PermissionDenied()
    for f in data["fields"]:
        query.root.field(f["key"])


def frozen(req, item, params):
    check_keys(params, ("snapshot", "page", "limit", "sample"))
    version = positive_id(params.get("snapshot"))
    shot = get_object_or_404(snapshots(req, item), revision=version)
    try:
        query = Query(req, shot.parameters)
    except HIDDEN as exc:
        raise NotFound() from exc
    chain = versions(req.workspace, shot._meta.model_name, shot.pk).first()
    if (
        not chain
        or not validate(chain)
        or chain.after["document"] != shot.document
        or chain.after["parameters"] != shot.parameters
        or chain.after["result_hash"] != shot.result_hash
    ):
        raise Conflict()
    file = get_object_or_404(
        Original.objects.filter(
            workspace=req.workspace, resource="viewsnapshot", target=shot.pk, slot="document"
        ),
        uid=shot.document["original"],
        sha256=shot.document["sha256"],
    )
    data = json.loads(gzip.decompress(read_bytes(file)))
    if data["digest"] != shot.result_hash:
        raise Conflict()
    recheck(req, data, query)
    sample = s.ChoiceField(choices=("matched", "missing")).run_validation(
        params.get("sample", "matched")
    )
    limit = s.IntegerField(min_value=1, max_value=100).run_validation(params.get("limit", 25))
    page = positive_id(params.get("page", 1))
    buckets = {k: data.pop(k) for k in ("matched", "missing")}
    start = (page - 1) * limit
    rows = buckets[sample][start : start + limit]
    query.run()
    live = {
        r.values["id"]: (k, query.pack(r))
        for k, matched in (("matched", True), ("missing", None))
        for r in query.buckets[matched]
    }
    previous = {r["id"]: (key, r) for key, items in buckets.items() for r in items}
    changed = {i for i in live.keys() & previous.keys() if live[i] != previous[i]}
    comparison = dict(
        counts=query.result["counts"],
        digest=query.result["digest"],
        added=len(live.keys() - previous.keys()),
        removed=len(previous.keys() - live.keys()),
        changed=len(changed),
    )
    for r in rows:
        key, now = live.get(r["id"], ("excluded", None))
        r["comparison"] = dict(
            status=key,
            changed=not now or r["id"] in changed,
            values={
                k: [old, now["values"].get(k)]
                for k, old in r["values"].items()
                if now and old != now["values"].get(k)
            },
        )
    return dict(
        **data,
        captured=dict(
            at=shot.created_at, version=version, sha256=file.sha256, comparison=comparison
        ),
        rows=rows,
        sample=sample,
        limit=limit,
        page=page,
    )


def guard(req, view, *, live=False):
    if not isinstance(view, dict) or "library" not in view:
        return
    from ..dialogue.schema import Bookmark, valid

    ref = valid(Bookmark(), view["library"])
    record = resolve(req, ref["uid"])
    if ref["version"] != record.version:
        raise Conflict()
    if live and "snapshot" in ref:
        raise ValidationError("请先切回实时视图，再调整条件。")
    if "snapshot" in ref and not snapshots(req, record).filter(revision=ref["snapshot"]).exists():
        raise NotFound()
    return record
