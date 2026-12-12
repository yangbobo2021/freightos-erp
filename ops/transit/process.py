# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Authority decisions, custody and guarantee release are distinct facts."""

from datetime import datetime

from django.db.models import F
from django.utils import timezone

from ..access import LEADS, require, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import amount_text, ensure
from ..controls.registers import independent
from ..models import Stage
from ..money import require_amount
from .coverage import FILES, MOVES, applicable, post
from .models import TransitEvent
from .preparation import check, details, linked

EVENTS = {
    "file": "递交|Lodged",
    "ack": "技术接收|Technical acknowledgement",
    "accept": "受理编号|Reference assigned",
    "authorize": "启运许可|Release for transit",
    "verify": "核实许可|Verify permission",
    "depart": "实际启运|Depart",
    "cross": "经停关区|Transit office",
    "divert": "核准改线|Approved diversion",
    "arrive": "抵达报到|Arrival notification",
    "unload": "卸货许可|Unloading permission",
    "tally": "卸货核对|Unloading remarks",
    "release": "目的地放行|Goods release",
    "discharge": "转关核销|Discharge",
    "hold": "暂停或查验|Hold or inspection",
    "incident": "途中事件|Incident",
    "respond": "补交资料|Supplement",
    "resume": "解除暂停|Resolve hold",
    "deny": "未准予转关|Refused",
    "adjust": "核定额度调整|Update exposure",
    "cancel": "撤回或作废|Invalidated",
    "settle": "核实担保结算|Verify settlement",
    "restore": "恢复追偿占额|Restore called limit",
}
FLOW = {
    "approved": {"file": "filed"},
    "filed": {"accept": "registered", "ack": "filed", "deny": "denied"},
    "registered": {"authorize": "permit", "deny": "denied"},
    "permit": {"verify": "authorized"},
    "authorized": {"depart": "moving"},
    "moving": {"cross": "moving", "divert": "moving", "arrive": "arrived"},
    "arrived": {"unload": "unloading"},
    "unloading": {"tally": "tallied"},
    "tallied": {"release": "permission"},
    "permission": {"verify": "released"},
    "released": {"discharge": "discharged"},
}
FINAL = ("void", "rejected", "closed")


def available(r, wire=False):
    if r.blocked:
        return ["respond", "resume"]
    if r.state in FINAL or r.state in ("draft", "denied", "discharged"):
        return []
    options = [k for k in FLOW[r.state] if k not in ("tally", "verify")]
    from ..ncts.bridge import DIRECT, enforced

    if not wire and enforced(r):
        options = [k for k in options if k not in DIRECT]
    return [*options, "hold", "incident"]


def task(board, r):
    path = route(FILES, r.pk)
    resolve_action(board.req, path, "transit", MOVES[r.state].split("|")[0])
    if r.state not in FINAL:
        text = "暂停核查" if r.blocked else MOVES[r.state].split("|")[0]
        request_action(
            board.req,
            path,
            "transit",
            r.number + " · 转关" + text,
            r.reference + " · " + r.origin + " → " + r.destination + " · " + r.issue,
            due=timezone.localdate(r.arrival_due),
            urgent=r.blocked or r.state == "denied" or r.arrival_due <= timezone.now(),
        )


def end(r):
    r.loads.update(active=False, updated_at=timezone.now(), version=F("version") + 1)


def review(board, r, d):
    independent(board, r)
    if d["decision"] == "accept":
        check(r)
        applicable(r.guarantee, details(r))
        post(board, r, "hold", r.amount, 0, d["evidence"])
        status = "approved"
    else:
        status = "rejected"
        end(r)
    revise(r, state=status, reviewer=board.req.member, decision=d["evidence"])
    task(board, r)


def validate(r, d):
    ensure(
        (not r.last_at or d["at"] >= r.last_at) and d["at"] <= timezone.now(),
        "请核实时序，实际时间须不早于上一事件且不晚于当前。",
    )
    ensure(not r.events.filter(identifier=d["identifier"]).exists(), "该消息已登记。")


def record(board, r, d, detail=None):
    board.add(
        TransitEvent,
        movement=r,
        actor=board.req.member,
        kind=d["kind"],
        at=d["at"],
        identifier=d["identifier"],
        office=d.get("office", ""),
        reference=d.get("reference", ""),
        evidence=d["evidence"],
        detail=detail or {},
    )
    revise(r, last_at=d["at"])
    task(board, r)


def event(board, r, d, wire=False):
    from ..ncts.bridge import clear

    if not wire and d["kind"] not in ("hold", "incident", "respond", "resume"):
        clear(r)
    validate(r, d)
    k = d["kind"]
    ensure(k in available(r, wire), "事件不符合当前监管状态。")
    if k in ("resume", "divert"):
        require(board.req, LEADS)
    at = d["at"]
    office = d["office"]
    data = {}
    if k == "respond":
        pass
    elif k in ("hold", "incident"):
        r.blocked = True
        r.issue = d["evidence"]
    elif k == "resume":
        opening = r.events.filter(kind__in=["hold", "incident", "tally", "arrive"]).last()
        ensure(opening and opening.actor != board.req.member, "应由未登记本次异常的主管核实解除。")
        r.blocked = False
        data.update(issue=r.issue, opening=opening.identifier)
        r.issue = ""
    else:
        target = FLOW[r.state][k]
        if k != "deny":
            check(r)
        if k in ("file", "accept", "authorize", "deny", "discharge"):
            ensure(office == r.departure_office, "请核实启运关区。")
        if k in ("arrive", "unload", "release"):
            ensure(
                office == (r.arrival_office or r.destination_office),
                "请核对目的关区或先登记正式改线。",
            )
        if k == "depart":
            ensure(office == r.departure_office, "请核实实际启运关区。")
        if k == "accept":
            ref = d["reference"]
            from .models import TransitMovement

            ensure(
                ref and not TransitMovement.objects.filter(workspace=board.ws, mrn=ref).exists(),
                "登记号缺失或已存在。",
            )
            r.mrn = ref
        if k in ("authorize", "depart"):
            ensure(
                r.guarantee.state == "active"
                and r.guarantee.valid_from <= timezone.localdate(at) <= r.guarantee.valid_until,
                "请核查实际启运及担保有效期。",
            )
            ensure(at < r.arrival_due, "到达期限已过，请向关务核实。")
        if k == "depart":
            from ..advance.guards import guard as advance
            from ..controls.service import guard

            seen = set()
            for part in linked(r):
                j = part.shipment
                guard(j, day=timezone.localdate(at))
                if r.phase == "inland":
                    ensure(
                        j.milestones.filter(
                            stage=Stage.ARRIVED, occurred_on__lte=timezone.localdate(at)
                        ).exists(),
                        "进口到达后方可转关启运。",
                    )
                else:
                    ensure(j.stage != Stage.DRAFT, "请先确认单票订舱。")
                    ensure(
                        j.consol_id and j.consol.mbl and (j.hbl or j.direct),
                        "转关启运前请核实主单和分单资料。",
                    )
                    from ..entries.guards import guard as declaration_guard

                    declaration_guard(j, "export", at)
                    advance(j, "depart", at, seen)
            r.departed_at = at
        if k == "cross":
            passed = r.events.filter(kind="cross").count()
            ensure(
                passed < len(r.stops) and office == r.stops[passed]["office"],
                "请按计划核对经停关区。",
            )
            data["sequence"] = passed + 1
        if k == "divert":
            ensure(
                office and office != (r.arrival_office or r.destination_office) and d["reference"],
                "请核实新的目的关区和主管机关批准编号。",
            )
            ensure(
                d.get("destination") and d["destination"][:2] in r.guarantee.countries,
                "新目的地未在担保范围内。",
            )
            data.update(
                previous=r.arrival_office or r.destination_office, destination=d["destination"]
            )
            r.arrival_office = office
        if k == "arrive":
            passed = r.events.filter(kind="cross").count()
            ensure(passed == len(r.stops) or r.arrival_office, "请先核对全部途中关区。")
            r.arrived_at = at
            if at > r.arrival_due:
                r.blocked = True
                r.issue = "到达超期 · " + d["evidence"][:230]
                data["late"] = True
        if k == "discharge":
            r.discharged_at = at
        r.state = target
    record(board, r, d, data)


def verify(board, r, d):
    from ..ncts.bridge import clear

    clear(r)
    validate(r, d)
    check(r)
    start = r.state == "permit"
    cause = r.events.filter(kind="authorize" if start else "release").last()
    ensure(cause and cause.actor != board.req.member, "许可请由未登记该回执的主管核实。")
    if start:
        r.authorized_at = cause.at
    else:
        r.released_at = cause.at
    r.state = FLOW[r.state]["verify"]
    record(board, r, dict(d, kind="verify"), dict(event=cause.identifier))


def tally(board, r, d):
    from ..ncts.bridge import clear

    clear(r)
    validate(r, d)
    check(r)
    parts = {str(x.pk): x for x in linked(r)}
    seal = d["condition"]
    ensure((seal == "exempt") == bool(r.exemption), "请核实有无施封。")
    discrepancy = seal == "difference"
    history = []
    for x in d["items"]:
        c = parts.pop(x["load"], None)
        ensure(c, "每票只能核对一次。")
        ensure(bool(x["received"]) == bool(x["gross"]), "实到件数和重量应同时为零或同时为正。")
        if c.packages != x["received"] or c.weight != x["gross"]:
            ensure(x["difference"], "请说明货物差异。")
            discrepancy = True
        revise(c, received=x["received"], gross=x["gross"], difference=x["difference"])
        history.append(
            dict(
                shipment=c.shipment.number,
                received=c.received,
                gross=amount_text(c.gross),
                difference=c.difference,
            )
        )
    ensure(not parts, "请逐票核实到达情况。")
    r.state = "tallied"
    if discrepancy:
        r.blocked = True
        r.issue = "封识或实到差异 · " + d["evidence"][:230]
    record(
        board,
        r,
        dict(d, kind="tally"),
        dict(items=history, condition=seal, discrepancy=discrepancy),
    )


def amount_change(board, r, d):
    from ..ncts.bridge import clear

    clear(r)
    validate(r, d)
    amount = require_amount(d["amount"], r.guarantee.currency)
    diff = amount - r.balance
    ensure(diff and r.guarantee.state == "active", "请核对调整金额及担保状态。")
    before = r.balance
    post(board, r, "increase" if diff > 0 else "reduce", diff, 0, d["evidence"])
    record(
        board,
        r,
        dict(d, kind="adjust"),
        dict(before=amount_text(before), after=amount_text(amount)),
    )


def cancel(board, r, d):
    from ..ncts.bridge import clear

    clear(r)
    validate(r, d)
    ensure(board.req.member != r.author and not r.departed_at, "须由其他主管在启运前处理撤回。")
    if r.balance:
        post(board, r, "release", -r.balance, 0, d["evidence"])
    r.state = "void"
    r.reason = d["evidence"]
    end(r)
    record(board, r, dict(d, kind="cancel"))


def settle(board, r, d):
    from ..ncts.bridge import clear

    clear(r)
    validate(r, d)
    check(r)
    discharge = r.events.filter(kind="discharge").last()
    ensure(
        discharge and discharge.actor != board.req.member, "请由未登记核销通知的主管核实担保结算。"
    )
    call = require_amount(d["called"], r.guarantee.currency, positive=False)
    ensure(0 <= call <= r.balance, "追偿额不得超过未核销占用。")
    ensure(not call or d["claim"], "请补充追偿凭证。")
    returned = r.balance - call
    if call:
        post(board, r, "call", -call, call, d["claim"])
    if returned:
        post(board, r, "release", -returned, 0, d["evidence"])
    r.state = "closed"
    r.settlement = d["evidence"]
    r.settled_by = board.req.member
    r.waived_at = d["at"]
    end(r)
    record(
        board,
        r,
        dict(d, kind="settle"),
        dict(called=amount_text(call), released=amount_text(returned), claim=d["claim"]),
    )


def restore(board, r, d):
    validate(r, d)
    amount = require_amount(d["amount"], r.guarantee.currency)
    ensure(amount <= r.claimed, "恢复金额超过未恢复追偿。")
    post(board, r, "restore", 0, -amount, d["evidence"])
    record(board, r, dict(d, kind="restore"), dict(amount=amount_text(amount)))


def guard(job, step, at=None):
    for item in job.transit_loads.exclude(movement__state__in=("void", "rejected")).select_related(
        "movement__guarantee"
    ):
        r = item.movement
        from ..ncts.bridge import clear

        clear(r)
        if step == "close" and r.state == "closed":
            ensure(not at or timezone.localdate(r.waived_at) <= at, "结案早于担保结算。")
            continue
        ensure(step not in ("cancel", "close"), r.number + " · 请先完成转关核销或撤回。")
        if step in ("depart", "arrive") and r.phase == "inland":
            continue
        ensure(not r.blocked, "转关仍有未处理的异常。")
        when = {"depart": r.departed_at, "arrive": r.arrived_at, "release": r.released_at}[step]
        ensure(when, r.number + " · 尚缺对应转关许可或实绩。")
        if at:
            ensure(
                (when if isinstance(at, datetime) else timezone.localdate(when)) <= at,
                "业务交接早于相应转关实绩。",
            )
        check(r)


def guard_step(job, target, day=None):
    kinds = {
        Stage.CANCELLED: "cancel",
        Stage.CLOSED: "close",
        Stage.DEPARTED: "depart",
        Stage.ARRIVED: "arrive",
        Stage.RELEASED: "release",
        Stage.DELIVERED: "release",
    }
    if target == Stage.CLEARED and job.direction == "import":
        guard(job, "release", day)
    if target in kinds:
        guard(job, kinds[target], day)
