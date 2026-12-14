# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Pair a deliberate field selection with a reproducible impact review."""

import hashlib
import json
from copy import deepcopy
from hmac import compare_digest

from django.core.signing import Signer
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from ..access import Conflict, record_event, revise
from ..airports import airports
from ..dispatches.common import STAFF as CAN_NOTIFY
from ..models import Task
from ..sea import sailing
from . import impact, intake, matching, reading, timing
from .models import CarrierDecision

ALGORITHM = "carrier-1"


class Choice(serializers.Serializer):
    method = serializers.ChoiceField(choices=("keep", "source", "manual"))
    index = serializers.IntegerField(required=False, min_value=0, max_value=300)
    value = serializers.CharField(required=False, max_length=120)

    def validate(self, d):
        mandatory = {
            "keep": {"method"},
            "source": {"method", "index"},
            "manual": {"method", "value"},
        }
        if set(d) != mandatory[d["method"]]:
            raise ValidationError("请逐项选择保留、采用原文或人工核对值。")
        return d


class Instruction(matching.Search):
    target = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    revision = serializers.IntegerField(min_value=1)
    operation = serializers.ChoiceField(choices=("reschedule", "cancel"))
    evidence = serializers.CharField(max_length=300)
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=300)
    choices = serializers.DictField(child=Choice())
    more = serializers.BooleanField(default=False)


def compress(v):
    return json.loads(JSONRenderer().render(v))


def checksum(v):
    return hashlib.sha256(
        json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def signature(value):
    return Signer(salt="portfold.carrier.confirm").signature(value)


def selection(ws, item, search, pk):
    intake.ensure_source(item)
    facts = reading.inspect(item.sections, item.mode)
    options = matching.options(item, facts, search)
    candidate = next((r for r in options["results"] if r["id"] == pk), None)
    if not candidate or candidate["disabled"]:
        raise Conflict("请核对通知和当前候选，已处理或标识冲突的业务不能使用。")
    source = impact.target(ws, item.mode, pk)
    if not source or source.version != candidate["version"]:
        raise Conflict()
    warnings = set(facts["warnings"])
    if candidate["conflict"]:
        warnings.add("mismatch")
    if (
        options["multiple"]
        or options["limited"]
        or sum(not r["disabled"] for r in options["results"]) > 1
    ):
        warnings.add("multiple")
    if not set(candidate["match"]) - {"hint", "route"}:
        warnings.add("manual_match")
    fields = []
    for key in matching.fields(item.mode):
        values = [r for r in facts["fields"] if r["key"] == key]
        zone = ""
        if item.mode == "air":
            zone = airports()[timing.station(key, source)[-3:]]["time_zone"]
            values = [timing.as_air(r, source) for r in values]
        elif key in ("voyage", "vessel"):
            for r in values:
                try:
                    sailing.name(r["value"], key)
                except ValidationError:
                    r["problem"] = "invalid"
        readings = [f for f in values if not f["old"]]
        valid = {f["value"]: f for f in readings if not f["problem"]}
        ambiguous = len(valid) > 1 or any(f["problem"] for f in readings)
        if ambiguous:
            warnings.add("field")
        before = candidate["plan"][key]
        suggested = None
        if not ambiguous and len(valid) == 1 and before not in valid:
            suggested = next(iter(valid.values()))["index"]
        fields.append(
            dict(
                key=key,
                zone=zone,
                before=before,
                options=values,
                ambiguous=ambiguous,
                suggested=suggested,
            )
        )
    # With competing references or provisional content, show all readings
    # but leave the decision to the person checking the original.
    if warnings - {"quoted", "field"}:
        for f in fields:
            f["suggested"] = None
    return source, dict(
        target=candidate, fields=fields, warnings=sorted(warnings), alerts=facts["alerts"]
    )


def chosen(item, source, field, choice):
    key = field["key"]
    track = choice["method"]
    note = dict(key=key, method=track, before=field["before"])
    if track == "keep":
        return None, dict(note, after=field["before"])
    if track == "source":
        option = next((r for r in field["options"] if r["index"] == choice["index"]), None)
        if not option or option["old"] or option["problem"]:
            raise ValidationError("请从有效的新值中选择，或填写核实后的值。")
        note.update(source={k: option[k] for k in ("section", "line", "raw", "index")})
        text = option["value"]
    else:
        text = choice["value"]
        note["input"] = text
    if item.mode == "air":
        place = timing.station(key, source)
        value, issue = timing.manual(text, place)
        if issue == "fold":
            raise ValidationError("机场当地时间重复，请注明时区偏移。")
        if issue == "gap":
            raise ValidationError("机场当地不存在这一时刻，请重新核对。")
        if issue:
            raise ValidationError("请填写完整的机场当地日期和时刻，必要时注明时区偏移。")
        after = timing.station_time(value, place)
    elif key in ("vessel", "voyage"):
        value = after = sailing.name(text, key, manual=True)
    else:
        value = after = str(serializers.DateField().run_validation(text))
    return value, dict(note, after=after)


def prepare(req, item):
    data = Instruction(data=req.data)
    data.is_valid(raise_exception=True)
    d = data.validated_data
    search = {"hint": d["hint"], "service_on": d["service_on"]}
    source, info = selection(req.workspace, item, search, d["target"])
    if source.version != d["revision"]:
        raise Conflict()
    operation = d["operation"]
    if operation == "cancel":
        if item.mode != "air" or d["choices"]:
            raise ValidationError("仅能单独核对航班停航，不得同时更改日期。")
    elif d["choices"].keys() != set(matching.fields(item.mode)):
        raise ValidationError("请逐项选择保留、采用原文或人工核对值。")
    changes = {}
    rows = []
    flags = set(info["warnings"])
    if operation == "cancel":
        flags.add("cancel")
    else:
        for field in info["fields"]:
            key = field["key"]
            value, note = chosen(item, source, field, d["choices"][key])
            if note["method"] == "manual":
                flags.add("manual")
            if note["method"] == "keep" and any(
                not x["old"] and x.get("value") != field["before"] for x in field["options"]
            ):
                flags.add("ignored")
            rows.append(note)
            if value is not None:
                changes[key] = value
    if flags - {"quoted"} and not d["reason"]:
        raise ValidationError("请说明如何核实多项候选、变更内容或人工选择。")
    # Keep internal text, addresses and third-party thread content on the
    # restricted source only. Service timelines carry an internal reference.
    proof = f"{item.number} · {item.checksum[:16]}"
    calculate = impact.airborne if item.mode == "air" else impact.sailing
    result, inputs = calculate(req, source, changes, operation, proof)
    plan = compress(
        dict(
            algorithm=ALGORITHM,
            notice=item.number,
            version=item.version,
            checksum=item.checksum,
            source_digest=checksum(item.sections),
            mode=item.mode,
            search=search,
            target=info["target"],
            decisions=rows,
            warnings=sorted(flags),
            effect=result,
            operation=operation,
            evidence=d["evidence"],
            reason=d["reason"],
            more=d["more"],
        )
    )
    seal = checksum([req.workspace.pk, req.member.pk, req.member.version, req.member.role, plan])
    return source, inputs, plan, seal


def visible_plan(req, plan):
    # The digest must still cover notice changes even for a dispatcher who
    # cannot read the separate customer and agent correspondence.
    if req.member.role in CAN_NOTIFY:
        return plan
    shown = deepcopy(plan)
    for job in shown["effect"]["jobs"]:
        job["notices"] = []
    return shown


def preview(req, item):
    _, _, plan, seal = prepare(req, item)
    return dict(proposal=visible_plan(req, plan), signature=signature(seal))


def apply(req, item):
    source, inputs, plan, seal = prepare(req, item)
    token = req.data.get("signature")
    if (
        req.data.get("checked") is not True
        or not isinstance(token, str)
        or not token.isascii()
        or not compare_digest(token, signature(seal))
    ):
        raise Conflict("通知、选择或受影响的业务已变化，请重新核对。")
    if plan["operation"] == "cancel" and req.data.get("confirmed_cancellation") is not True:
        raise ValidationError("请单独确认已取得航班停航依据。")
    result = impact.publish(req, item.mode, source, inputs)
    record = CarrierDecision.objects.create(
        workspace=req.workspace,
        notice=item,
        actor=req.member,
        method=plan["operation"],
        evidence=plan["evidence"],
        proposal=plan,
        result=result,
        digest=seal,
        **{"flight" if item.mode == "air" else "consol": source},
    )
    revise(item, state="open" if plan["more"] else "posted", reason=plan["reason"])
    record_event(
        req,
        item,
        "apply",
        decision=record.pk,
        mode=item.mode,
        target=source.number,
        operation=record.method,
        digest=seal,
        tasks=len(result["tasks"]),
    )
    return dict(
        id=item.pk, version=item.version, state=item.state, decision=record.pk, result=result
    )


def actions(req, item):
    rows = list(item.actions.select_related("actor__user").order_by("-pk"))
    ids = {t["id"] for r in rows for t in r.result["tasks"]}
    tasks = Task.objects.filter(workspace_id=item.workspace_id).in_bulk(ids)

    def status(t):
        task = tasks.get(t["id"])
        return dict(
            **t,
            completed_at=task.completed_at if task else None,
            to=task.work_link or f"/tasks/{task.pk}" if task else "",
            missing=not task,
        )

    return [
        dict(
            id=r.pk,
            at=r.created_at,
            actor=r.actor.user.username,
            proposal=visible_plan(req, r.proposal),
            result={**r.result, "tasks": [status(t) for t in r.result["tasks"]]},
        )
        for r in rows
    ]
