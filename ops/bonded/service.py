# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Stock under supervision. Reservations live until independently discharged."""

from decimal import Decimal

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..controls.registers import independent
from ..controls.service import guard as trade_guard
from ..dossiers.common import cargo, chronological
from ..entries.guards import released
from ..freight import verify_cargo
from ..models import Stage
from ..money import distribute, require_amount
from ..supply.catalog import check_units
from ..totals import fixed_totals
from ..transit.process import guard as transit
from .models import BondLot, BondMove, BondPost

ZERO = Decimal("0")
OPEN = ("draft", "approved", "away")
PAIR = {"transfer", "temporary"}
SITE = "bond-sites"
LOTS = "bond-lots"
MOVES = "bond-moves"


def balances(site):
    pool = site.lots

    def total(q, k, f):
        return fixed_totals(q, k, f).get(site.pk, (ZERO,))[0]

    return (
        total(pool.filter(state="active"), "site_id", "exposure"),
        total(pool.filter(state="draft"), "site_id", "duty"),
        total(site.pending.filter(state__in=OPEN), "target_id", "duty"),
    )


def capacity(site, additional=0):
    ensure(
        sum(balances(site)) + additional <= site.limit,
        "场所递延限额不足，已包含待入区和调拨在途的金额。",
    )


def valid(site, day):
    ensure(
        site.state == "active" and site.valid_from <= day <= site.valid_until,
        "请核对场所授权期及状态。",
    )


def facts(line):
    j = line.shipment
    return dict(
        cargo=cargo(line),
        shipment=j.pk,
        owner=j.customer_id,
        origin=j.origin,
        destination=j.destination,
        mode=j.mode,
        direction=j.direction,
    )


def originals(job):
    return BondLot.objects.filter(cargo__shipment=job, parent=None).exclude(state="rejected")


def guard_job(job, attrs):
    keys = (
        "customer",
        "origin",
        "destination",
        "direction",
        "mode",
        "category",
        "goods",
        "weight",
        "volume",
        "packages",
    )
    if job and any(k in attrs and attrs[k] != getattr(job, k) for k in keys):
        ensure(not originals(job).exists(), "单票已有入区记录，请核实账册。")


def guard_step(job, target):
    if target == Stage.CANCELLED:
        ensure(not originals(job).exists(), "单票已有入区记录，不能直接取消。")
    if target in (Stage.DELIVERED, Stage.CLOSED):
        lots = BondLot.objects.filter(cargo__shipment=job).exclude(state="rejected")
        ensure(
            not lots.filter(state="draft").exists() and not lots.filter(hold=True).exists(),
            "保税入账或差异尚待核实。",
        )


def source(lot, at):
    j = lot.cargo.shipment
    ensure(
        not lot.cargo.void_reason and j.stage != Stage.CANCELLED and facts(lot.cargo) == lot.facts,
        "入区货物与单票原始依据不符。",
    )
    verify_cargo(j)
    trade_guard(j, day=timezone.localdate(at))
    transit(j, "release", at)


def admission(site, line, product, declared, quantity, duty, admitted, expiry, exclude=None):
    chronological(admitted)
    valid(site, timezone.localdate(admitted))
    ensure(
        timezone.localdate(admitted) <= expiry <= site.valid_until,
        "请核对入区时间、监管期限和授权期限。",
    )
    ensure(
        product.owner.active
        and product.state == "active"
        and product.owner_id == line.shipment.customer_id,
        "请选择单票货主的在用商品。",
    )
    ensure(
        (not line.sku or line.sku == product.sku) and line.country == product.country,
        "请核对 SKU 和原产地。",
    )
    check_units(product, declared)
    check_units(product, quantity)
    require_amount(duty, site.currency, positive=False)
    others = line.bond_lots.filter(parent=None).exclude(state="rejected").exclude(pk=exclude)
    ensure(
        not others.exclude(product=product, declared=declared).exists(),
        "同一货项的商品和申报总数量必须一致。",
    )
    used = fixed_totals(others, "cargo_id", "quantity").get(line.pk, (ZERO,))[0]
    ensure(used + quantity <= declared, "累计入区超过货项申报数量。")
    capacity(site, duty if not exclude else ZERO)


def tasks(board, lot, move=None):
    path = route(LOTS, lot.pk)
    req = board.req
    args = {"shipment": lot.cargo.shipment}
    if lot.state != "draft":
        resolve_action(req, path, "bond-in", lot.state)
    else:
        request_action(req, path, "bond-in", lot.number + " · 复核入区", **args)
    if lot.state == "active" and lot.hold:
        request_action(req, path, "bond-count", lot.number + " · 核对监管库存差异", **args)
    else:
        resolve_action(req, path, "bond-count", lot.state)
    if lot.state == "active":
        request_action(
            req, path, "bond-term", lot.number + " · 监管期限", due=lot.expiry, urgent=False, **args
        )
    else:
        resolve_action(req, path, "bond-term", lot.state)
    if move:
        path = route(MOVES, move.pk)
        resolve_action(req, path, "bond-move", move.state)
        if move.state in OPEN:
            text = {"draft": "复核出区申请", "approved": "核实出区依据", "away": "核实接收或返还"}[
                move.state
            ]
            request_action(
                req,
                path,
                "bond-move",
                move.number + " · " + text,
                due=move.due if move.state == "away" else None,
                **args,
            )


def post(
    board,
    lot,
    kind,
    evidence,
    *,
    at=None,
    move=None,
    quantity=ZERO,
    duty=ZERO,
    reserve=0,
    away=0,
    counted=None,
    hold=None,
):
    when = at or timezone.now()
    if at:
        chronological(at, lot.last_at)
    stock = lot.stock + quantity
    exposure = lot.exposure + duty
    reserved = lot.reserved + (move.quantity * reserve if move else 0)
    committed = lot.committed + (move.duty * reserve if move else 0)
    outside = lot.away + (move.quantity * away if move else 0)
    ensure(
        stock >= reserved >= outside >= 0
        and exposure >= committed >= 0
        and (stock or not exposure),
        "监管账册数量或金额不平衡。",
    )
    fields = dict(
        stock=stock,
        exposure=exposure,
        away=outside,
        reserved=reserved,
        committed=committed,
        hold=lot.hold if hold is None else hold,
    )
    revise(
        lot,
        **fields,
        state="active" if stock or fields["hold"] else "closed",
        last_at=at or lot.last_at,
    )
    entry = board.add(
        BondPost,
        lot=lot,
        move=move,
        actor=board.req.member,
        kind=kind,
        at=when,
        change=quantity,
        delta=duty,
        counted=counted,
        evidence=evidence,
        **fields,
    )
    record_event(board.req, lot, "bond_post", posting=entry.pk, kind=kind)
    tasks(board, lot, move)


def new(board, d):
    line = d["cargo"]
    ensure(
        line.shipment.stage not in (Stage.CLOSED, Stage.CANCELLED) and not line.void_reason,
        "请选择有效货项。",
    )
    admission(
        *[
            d[k]
            for k in (
                "site",
                "cargo",
                "product",
                "declared",
                "quantity",
                "duty",
                "admitted",
                "expiry",
            )
        ]
    )
    lot = board.add(BondLot, "BLT", author=board.req.member, facts=facts(line), **d)
    tasks(board, lot)
    return lot


def accept(board, lot, d):
    independent(board, lot)
    approved = d["decision"] == "accept"
    if approved:
        admission(
            lot.site,
            lot.cargo,
            lot.product,
            lot.declared,
            lot.quantity,
            lot.duty,
            lot.admitted,
            lot.expiry,
            lot.pk,
        )
        source(lot, lot.admitted)
        lot.reviewer = board.req.member
        lot.decision = d["evidence"]
        post(
            board,
            lot,
            "admit",
            d["evidence"],
            at=lot.admitted,
            quantity=lot.quantity,
            duty=lot.duty,
        )
    else:
        revise(lot, state="rejected", reviewer=board.req.member, decision=d["evidence"])
        tasks(board, lot)


def applicable(lot, kind, at):
    if lot.parent_id:
        ensure(not lot.from_move.stock_orders.filter(state="away").exists(), "调拨货物尚待实收。")
    ensure(lot.state == "active" and (not lot.hold or kind == "loss"), "该批次已结清或差异待处理。")
    day = timezone.localdate(at)
    valid(lot.site, day)
    ensure(day <= lot.expiry, "监管期限已过，请先根据主管机关书面意见更新。")
    source(lot, at)


def propose(board, lot, d):
    kind = d["kind"]
    amount = d["quantity"]
    target = d["target"]
    due = d["due"]
    applicable(lot, kind, timezone.now())
    check_units(lot.product, amount)
    ensure(amount <= lot.available, "可出区数量不足，含待审和在外占用。")
    duty = distribute(
        lot.exposure - lot.committed, [amount, lot.available - amount], lot.site.currency
    )[0]
    if kind == "loss":
        last = lot.posts.filter(kind="count").last()
        ensure(
            lot.hold and last and not lot.reserved and lot.stock - last.counted == amount,
            "请先盘点，核实损耗与当前差异，释放其他占用。",
        )
    if kind in PAIR:
        ensure(
            due and timezone.localdate() <= due <= lot.expiry, "请提供期限内的预定返还或转入日期。"
        )
    else:
        ensure(not due, "仅调拨和暂离需填返还或转入日期。")
    if kind == "transfer":
        ensure(
            target
            and target != lot.site
            and (target.country, target.currency) == (lot.site.country, lot.site.currency),
            "调拨仅限同一法域和币种的其他监管场所。跨境请按复运及重新入区处理。",
        )
        valid(target, due)
        capacity(target, duty)
    else:
        ensure(not target, "仅调拨需要目标场所。")
    if d["entry"]:
        ensure(kind in ("domestic", "export"), "请核对出区方式。")
        validate_entry(lot, d["entry"], kind, timezone.now(), amount)
        d["entry_revision"] = d["entry"].revision
    move = board.add(BondMove, "BMV", lot=lot, author=board.req.member, duty=duty, **d)
    post(board, lot, "reserve", move.evidence, move=move, reserve=1)
    return MOVES, move


def validate_entry(lot, entry, kind, at, additional=ZERO):
    expected = "import" if kind == "domestic" else "export"
    ensure(
        entry.shipment_id == lot.cargo.shipment_id
        and entry.jurisdiction == lot.site.country
        and entry.flow == expected,
        "须关联同票、同法域且流向一致的申报。",
    )
    snapshot = released(entry, at)
    ensure(any(x["pk"] == lot.cargo_id for x in snapshot["cargo"]), "放行版本未覆盖本项货物。")
    lines = [
        x for inv in snapshot["invoices"] for x in inv["items"] if x["cargo_id"] == lot.cargo_id
    ]
    ensure(
        lines and all(x["unit"].upper() == lot.product.uom for x in lines),
        "请确认放行行项与库存计量单位一致。",
    )
    maximum = sum(Decimal(x["quantity"]) for x in lines)
    used = entry.bond_moves.filter(lot__cargo=lot.cargo).exclude(state__in=("void", "rejected"))
    ensure(
        fixed_totals(used, "entry_id", "quantity").get(entry.pk, (ZERO,))[0] + additional
        <= maximum,
        "出区累计超出放行数量。",
    )


def check(move, at):
    lot = move.lot
    applicable(lot, move.kind, at)
    trade_guard(lot.cargo.shipment, recipient=move.recipient, day=timezone.localdate(at))
    if move.kind == "loss":
        last = lot.posts.filter(kind="count").last()
        ensure(
            lot.hold
            and last
            and lot.stock - last.counted == move.quantity
            and lot.reserved == move.quantity,
            "盘点差异已变动，请重新核实。",
        )
    if move.target_id:
        valid(move.target, timezone.localdate(at))
        capacity(move.target)
    if move.entry_id:
        ensure(move.entry.revision == move.entry_revision, "关联放行版本已变更，须重办出区申请。")
        validate_entry(lot, move.entry, move.kind, at)
    elif move.kind in ("domestic", "export"):
        flow = "import" if move.kind == "domestic" else "export"
        q = lot.cargo.shipment.entries.filter(flow=flow, jurisdiction=lot.site.country).exclude(
            state="void"
        )
        ensure(not q.exists(), "该票有相应申报，请在申请中关联已放行的有效版本。")


def review(board, r, d):
    independent(board, r)
    if d["decision"] == "accept":
        check(r, timezone.now())
        revise(r, state="approved", reviewer=board.req.member, decision=d["evidence"])
        tasks(board, r.lot, r)
    else:
        revise(r, state="rejected", reviewer=board.req.member, decision=d["evidence"])
        post(board, r.lot, "cancel", r.decision, move=r, reserve=-1)


def cancel(board, r, d):
    ensure(not r.stock_orders.exclude(state="void").exists(), "请先撤销关联仓库预留。")
    revise(r, state="void", reason=d["evidence"])
    post(board, r.lot, "cancel", r.reason, move=r, reserve=-1)


def dispatch(board, r, d, *, custody=None):
    lot = r.lot
    if lot.physical.exists():
        ensure(
            custody and custody.move_id == r.pk and custody.state == "reserved",
            "已关联监管库存，请从仓库调拨与监管交接扫码出区。",
        )
    at = d["at"]
    check(r, at)
    if r.kind in PAIR:
        revise(r, left_at=at, state="away")
        post(board, lot, "leave", d["evidence"], move=r, at=at, away=1)
    else:
        revise(r, left_at=at, finished_at=at, outcome=d["evidence"], state="closed")
        post(
            board,
            lot,
            r.kind,
            d["evidence"],
            at=at,
            move=r,
            quantity=-r.quantity,
            duty=-r.duty,
            reserve=-1,
        )


def receive(board, r, d):
    lot = r.lot
    at = d["at"]
    chronological(at, r.left_at)
    if r.kind == "temporary":
        revise(r, state="closed", finished_at=at, outcome=d["evidence"])
        post(board, lot, "return", d["evidence"], at=at, move=r, reserve=-1, away=-1)
        return
    target = r.target
    valid(target, timezone.localdate(at))
    capacity(target)
    ensure(
        timezone.localdate(at) <= d["expiry"] <= min(target.valid_until, lot.expiry),
        "转仓不能擅自延长原监管期限。",
    )
    child = board.add(
        BondLot,
        "BLT",
        author=r.author,
        reviewer=r.reviewer,
        evidence=d["evidence"],
        decision=r.decision,
        site=target,
        parent=lot,
        product=lot.product,
        cargo=lot.cargo,
        facts=lot.facts,
        reference=d["reference"],
        line=d["line"],
        procedure=r.procedure,
        status=d["status"],
        declared=lot.declared,
        quantity=r.quantity,
        duty=r.duty,
        admitted=at,
        expiry=d["expiry"],
    )
    revise(r, state="closed", intake=child, finished_at=at, outcome=d["evidence"])
    post(
        board,
        lot,
        "transfer",
        d["evidence"],
        at=at,
        move=r,
        quantity=-r.quantity,
        duty=-r.duty,
        reserve=-1,
        away=-1,
    )
    post(board, child, "receive", d["evidence"], at=at, move=r, quantity=r.quantity, duty=r.duty)
    return LOTS, child


def count(board, r, d):
    n = d["counted"]
    check_units(r.product, n)
    match = n == r.stock - r.away
    post(board, r, "count", d["evidence"], at=d["at"], counted=n, hold=r.hold or not match)


def clear(board, r, d):
    last = r.posts.last()
    ensure(
        last.kind == "count"
        and last.actor_id != board.req.member.pk
        and last.counted == r.stock - r.away,
        "须先重新盘点，与账面一致后由另一位主管核准。",
    )
    post(board, r, "reconcile", d["evidence"], hold=False)
