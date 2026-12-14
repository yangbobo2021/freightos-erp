# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Transportation, unreviewed evidence and the open work that owns it."""

from datetime import timedelta
from itertools import groupby, islice
from operator import attrgetter

from django.db.models import Exists, F, FilteredRelation, OuterRef, Prefetch, Q
from django.utils import timezone

from .. import product
from ..access import DESK, LEADS, SALES, STAFF
from ..air.common import CONFIRMED, GROUND, PLANNING
from ..air.models import AirBooking, AirLoad, GroundReceipt, Hop
from ..air.timetable import checkpoint_due, live, overdue_proof, plan_day
from ..boards.related import permitted_batch
from ..checks import FIELDS, document_differences
from ..commitments import due as arrival_due
from ..commitments import shipment_dates
from ..decisions.referrals import active as valid_recipient
from ..decisions.visibility import visible
from ..models import Enquiry, PlanAssignment, Quote, Shipment, Stage, Task
from ..opening.models import OpeningBatch
from ..teamwork.access import disqualified
from ..transport import FINAL


def job_group(job):
    return {"air": "air", "ocean": "sea"}.get(job.mode, "freight")


def documents_and_dates(ctx, awaiting_proof=()):
    today = ctx.today
    jobs = (
        Shipment.objects.filter(workspace=ctx.ws)
        .exclude(stage__in=FINAL)
        .annotate(
            effective_eta=plan_day("eta"),
            formal_air=Exists(live()),
            active_doc=FilteredRelation("documents", condition=Q(documents__archived_reason="")),
        )
        .filter(
            Q(active_doc__pk__isnull=False)
            | Q(
                stage__in=(Stage.BOOKED, Stage.LOADED),
                consol__cutoff__lte=today + timedelta(days=2),
            )
            | Q(stage=Stage.DEPARTED, effective_eta__lt=today)
        )
        # Keep the active document restriction on the join. A shipment with
        # only archived documents may still have a transport deadline.
        .order_by("pk", "active_doc__pk")
        .values_list(
            "pk",
            "number",
            "customer_name",
            "owner_id",
            "direction",
            "mode",
            "stage",
            "formal_air",
            "effective_eta",
            "booking",
            *FIELDS,
            "consol_id",
            "consol__number",
            "consol__mbl",
            "consol__voyage",
            "consol__cutoff",
            "active_doc__pk",
            "active_doc__number",
            "active_doc__fields",
            "active_doc__reviewed_by_id",
            named=True,
        )
    )
    for _, group in groupby(jobs.iterator(chunk_size=1000), key=attrgetter("pk")):
        evidence = list(group)
        job = evidence[0]
        docs = evidence if job.active_doc__pk is not None else []
        path = f"/shipments/{job.pk}"
        basics = dict(
            customer=job.customer_name,
            shipment=job.pk,
            owner=job.owner_id,
            owner_roles=DESK,
            proposal={"shipment": job.pk} if ctx.role in STAFF else None,
        )
        issues = document_differences(
            job, [(d.active_doc__number, d.active_doc__fields) for d in docs]
        )
        pending = [d.active_doc__number for d in docs if not d.active_doc__reviewed_by_id]
        if issues:
            yield ctx.signal(
                job,
                "mismatch",
                "docs",
                "单证数据不一致|Document mismatch",
                path + "?tab=documents",
                "业务资料与单证存在冲突，需确认实际值。|Business records and documents disagree.",
                "对照原件核实差异后，修正来源记录。|Check originals and correct the source record.",
                priority=0,
                issues=issues,
                refs=[v["source"] for i in issues for v in i["values"]],
                **basics,
            )
        elif pending:
            yield ctx.signal(
                job,
                "verify",
                "docs",
                "单证待复核|Review documents",
                path + "?tab=documents",
                [
                    f"{len(pending)} 份有效单证尚未复核。",
                    f"{len(pending)} active documents await review.",
                ],
                "打开原件，逐项核实提取结果。|Open the originals and verify extracted values.",
                refs=pending,
                **basics,
            )
        if not job.consol_id:
            continue
        refs = [
            job.consol__number,
            job.consol__mbl,
            job.consol__voyage,
            job.booking,
            job.hbl,
            job.origin + " → " + job.destination,
        ]
        if (
            job.stage in (Stage.BOOKED, Stage.LOADED)
            and job.direction != "import"
            and not job.formal_air
            and job.consol__cutoff
            and job.consol__cutoff <= today + timedelta(days=2)
        ):
            yield ctx.signal(
                job,
                "cutoff",
                job_group(job),
                "核对运输截点|Verify cut-off",
                path,
                "运输计划已到或临近截点，尚未完成放行。|Cut-off is approaching or past and release is pending.",
                "核实交货、单据和放行状态，必要时与承运人改约。|Check handover, documents and release with the carrier.",
                due=job.consol__cutoff,
                priority=0 if job.consol__cutoff <= today else 1,
                refs=refs,
                **basics,
            )
        elif (
            job.pk not in awaiting_proof
            and job.stage == Stage.DEPARTED
            and job.effective_eta
            and job.effective_eta < today
        ):
            yield ctx.signal(
                job,
                "eta",
                job_group(job),
                "到达待确认|Check arrival",
                path,
                "计划到达日已过，尚无实际到达节点。|The ETA has passed without a recorded arrival.",
                "与目的地代理核实到达时间和后续安排。|Confirm arrival and onward handling with the destination agent.",
                due=job.effective_eta,
                priority=1,
                refs=refs,
                **basics,
            )


def air_targets(ctx):
    if ctx.role not in DESK:
        return
    jobs = (
        Shipment.objects.filter(workspace=ctx.ws, mode="air")
        .exclude(stage__in=(*FINAL, Stage.ARRIVED, Stage.RELEASED, Stage.DELIVERED))
        .exclude(direction="import", stage=Stage.CLEARED)
        .filter(Exists(live()))
        .annotate(effective_eta=plan_day("eta"))
        .select_related("consol", "quote")
        .prefetch_related(shipment_dates(ctx.ws))
        .only(
            "number",
            "customer_name",
            "owner_id",
            "hbl",
            "requested_on",
            "accepted_due",
            "quote__timing",
            "consol__mbl",
        )
    )
    for j in jobs.iterator(chunk_size=250):
        if not (deadline := arrival_due(j)):
            continue
        overdue = deadline < ctx.today
        eta = j.effective_eta
        if not overdue and (not eta or eta <= deadline):
            continue
        yield ctx.signal(
            j,
            "air_target",
            "air",
            "到达要求已过|Arrival target passed"
            if overdue
            else "航班晚于客户要求|Flight misses target",
            f"/shipments/{j.pk}",
            [
                f"客户要求 {deadline} · 整票计划 {eta or '待确认'}，尚无到达记录。",
                f"Requested {deadline} · current ETA {eta or 'unconfirmed'}. Arrival is outstanding.",
            ],
            "核实各批次实际航班与交接，评估改配或告知客户。|Check each batch and handover. Evaluate rebooking or update the customer.",
            due=deadline,
            priority=0 if overdue or deadline <= ctx.today + timedelta(days=1) else 1,
            owner=j.owner_id,
            owner_roles=DESK,
            customer=j.customer_name,
            shipment=j.pk,
            refs=[j.hbl, j.consol.mbl, deadline, eta],
        )


def house_proofs(ctx, order, hop):
    """Shipments require their own follow-up even when several share an uplift."""
    if (
        ctx.role not in DESK
        or order.state not in CONFIRMED
        or order.file.state == "cancelled"
        or not order.pending_loads
    ):
        return
    gap = overdue_proof([hop], ctx.now)
    if not gap:
        return
    for load in order.pending_loads:
        house = load.house
        job = house.shipment
        code = f"air-proof-{gap['kind']}-{hop.pk}"
        detail = f"{order.number} · {house.label} · #{hop.sequence} {gap['code']} · {gap['airport']} · {gap['at']}"
        row = ctx.signal(
            job,
            "air-proof",
            "air",
            gap["title"],
            f"/shipments/{job.pk}",
            [
                f"本批 {load.pieces} 件，已到核实时间。{detail}",
                f"Evidence is due for {load.pieces} pcs in this batch. {detail}",
            ],
            "向承运人或代理核实本批凭据，登记实际时间。仅完成跟进任务不会确认航段。|Verify this batch with the carrier or agent and record the actual event. Closing a task does not confirm the flight.",
            priority=0,
            due=checkpoint_due(hop),
            owner=order.owner_id or job.owner_id,
            owner_roles=(*PLANNING, *DESK),
            customer=job.customer_name,
            shipment=job.pk,
            proposal=dict(shipment=job.pk),
            focus=code,
            refs=[
                order.file.number,
                order.file.waybill.code,
                house.label,
                order.number,
                gap["code"],
                gap["airport"],
            ],
        )
        row["key"] += f".{code}"
        if ctx.role in PLANNING:
            row["booking"] = dict(number=order.number, path=f"/work/air-bookings/{order.pk}")
        yield row


def air(ctx):
    yield from air_targets(ctx)
    if ctx.role not in GROUND and ctx.role not in DESK:
        return
    active = (
        Hop.objects.filter(active=True)
        .exclude(state="completed")
        .annotate(
            outsourced=Exists(GroundReceipt.objects.filter(hop_id=OuterRef("pk"), withdrawn=None))
        )
        .order_by("sequence")
        .select_related("flight")
    )
    bookings = (
        AirBooking.objects.filter(
            workspace=ctx.ws, state__in=("requested", "confirmed", "travelling"), review=False
        )
        .select_related("file__waybill")
        .defer("history")
        .prefetch_related(Prefetch("hops", active, to_attr="remaining"))
    )
    if ctx.role in DESK:
        loads = (
            AirLoad.objects.filter(
                workspace=ctx.ws,
                pieces__gt=0,
                house__workspace=ctx.ws,
                house__shipment__workspace=ctx.ws,
                house__shipment__consol_id=F("house__file__consol_id"),
                house__file_id=F("booking__file_id"),
            )
            .exclude(house__shipment__stage__in=FINAL)
            .select_related("house__shipment")
            .only(
                "booking_id",
                "pieces",
                "house__label",
                "house__shipment__number",
                "house__shipment__customer_name",
                "house__shipment__owner_id",
            )
            .order_by("pk")
        )
        bookings = bookings.prefetch_related(Prefetch("loads", loads, to_attr="pending_loads"))
    for r in bookings.iterator(chunk_size=250):
        if not r.remaining:
            continue
        hop = r.remaining[0]
        signals = list(house_proofs(ctx, r, hop))
        if signals:
            yield from signals
            continue
        if ctx.role not in GROUND:
            continue
        f = hop.flight
        due = checkpoint_due(hop)
        if r.state == "requested":
            if ctx.role not in PLANNING:
                continue
            name = "核对空运订舱回执|Check air booking response"
            next_step = "核实承运确认号、批复件重和航段。|Check the carrier reference, accepted quantity and routing."
            due = f.cutoff
        elif hop.state == "planned":
            name = "待收运|Freight acceptance pending"
            next_step = "复核运单，再核对地勤回执或本地配载。|Review the waybill and check the handler receipt or local allocation."
            if hop.partner:
                name = "核实代理收运|Check agent handover"
                next_step = "复核运单，向代理核对实际交接并登记地勤回执。|Review the waybill and record the agent’s handling receipt."
        elif hop.state == "accepted":
            if ctx.role not in PLANNING:
                continue
            name = "核实实际起飞|Check uplift"
            next_step = "核实封签及承运人起飞凭据。|Verify seals and the carrier's uplift record."
            if hop.outsourced:
                next_step = "向地勤和承运人核实实际起飞时刻与承运凭据。|Verify uplift time and receipt with the handler and carrier."
        elif hop.state == "departed":
            name = "核实航段到达|Check flight arrival"
            next_step = "按实际到达凭据核对各分单实到件数。|Check actual arrivals by house against the receipt."
        else:
            name = "核实到货交接|Check terminal handover"
            next_step = "核对理货差异与异常处理结果后再交接。|Check tally discrepancies and incident resolution before handover."
        if due and due > ctx.now + timedelta(days=2) and r.state != "requested":
            continue
        level = (
            0
            if due and due <= ctx.now + timedelta(hours=3)
            else 1
            if not due or due <= ctx.now + timedelta(hours=24)
            else 2
        )
        yield ctx.signal(
            r,
            "air",
            "air",
            name,
            f"/work/air-bookings/{r.pk}",
            [
                f"第 {hop.sequence} 段 · {f.code} · {f.origin} → {f.destination}",
                f"Leg {hop.sequence} · {f.code} · {f.origin} → {f.destination}",
            ],
            next_step,
            priority=level,
            due=due,
            owner=r.owner_id,
            owner_roles=PLANNING,
            customer=r.file.waybill.code,
            refs=[r.file.number, r.file.waybill.code, f.code, r.request_ref],
        )


def desk(ctx):
    if ctx.role in SALES:
        obsolete = (
            Quote.objects.filter(workspace=ctx.ws, enquiry__isnull=False)
            .exclude(state__in=("void", "won"))
            .exclude(enquiry_edition=F("enquiry__edition"))
        )
        for q in obsolete.only(
            "number", "customer_snapshot", "valid_until", "enquiry_id"
        ).iterator():
            yield ctx.signal(
                q,
                "reprice",
                "sales",
                "补件影响报价|Source amended",
                f"/quotes/{q.pk}",
                "客户已补充要求，旧报价暂停使用。|New information puts this quote on hold.",
                "核对客户变更，作废旧报价后重报。|Check the changes, void this quote and reprice.",
                review=True,
                priority=1,
                due=q.valid_until,
                customer=q.customer_snapshot["name"],
                enquiry=q.enquiry_id,
            )
    if ctx.role in LEADS:
        for q in (
            Quote.objects.filter(workspace=ctx.ws, state="draft")
            .filter(Q(enquiry__isnull=True) | Q(enquiry_edition=F("enquiry__edition")))
            .only("number", "customer_snapshot", "valid_until", "origin", "destination")
            .iterator()
        ):
            expired = q.valid_until < ctx.today
            yield ctx.signal(
                q,
                "approval",
                "sales",
                "报价有效期已过|Quote expired" if expired else "报价待审批|Review quote",
                f"/quotes/{q.pk}",
                "有效期已过，不能直接批准。|Expired quotes cannot be approved."
                if expired
                else "草稿尚未完成主管审批。|A draft awaits approval.",
                "核实有效期和成本，决定修订或退回。|Review validity and cost before revision or rejection."
                if expired
                else "核实计费依据、成本和利润后审批。|Check the rating basis, cost and margin.",
                review=True,
                priority=1 if q.valid_until <= ctx.today else 2,
                due=q.valid_until,
                customer=q.customer_snapshot["name"],
                refs=[q.origin + " → " + q.destination],
            )
    if ctx.role in DESK:
        for m in (
            Enquiry.objects.filter(workspace=ctx.ws, state="new")
            .only("number", "subject", "sender", "edition")
            .iterator()
        ):
            yield ctx.signal(
                m,
                "mail",
                "sales",
                "补件待核对|Review reply" if m.edition else "新委托待处理|New enquiry",
                f"/inbox/{m.pk}",
                "委托尚未核对。|The source has not been checked.",
                "对照来件确认客户、路线、时限和货量。|Verify the customer, lane, deadline and freight.",
                title=m.subject,
                refs=[m.sender],
                **({"proposal": {"source": m.pk}} if not m.edition else {"priority": 1}),
            )


def plans(ctx):
    if ctx.role not in STAFF:
        return
    active = PlanAssignment.objects.filter(workspace=ctx.ws, state="open").select_related(
        "recipient__user"
    )
    for p in (
        visible(ctx.req)
        .filter(state="review")
        .only("number", "actor_id", "title", "shipment_id", "enquiry_id", "bill_id")
        .prefetch_related(Prefetch("assignments", queryset=active, to_attr="outstanding"))
        .order_by("-pk")
        .iterator(chunk_size=200)
    ):
        owner = p.actor_id
        label = "行动方案待确认|Review plan"
        why = "方案已保存，尚未写入业务。|The plan is saved but has not been applied."
        step = "复核依据并选择方案，资料变更时重新规划。|Check sources, then select or revise the plan."
        due = None
        review = False
        priority = 2
        if p.outstanding:
            x = p.outstanding[0]
            due = x.due_on
            priority = 0 if due < ctx.today else 1
            if not valid_recipient(x):
                label = "移交岗位已变更|Reassign plan"
                why = "接收人不再具备原岗位权限。|The assigned role or membership has changed."
                step = "请收回后重新指派。|Recall and nominate an eligible recipient."
                priority = 0
            else:
                owner = x.recipient_id
                review = owner == ctx.req.member.pk
                label = (
                    "委托待定价|Price enquiry"
                    if x.purpose == "price"
                    else "方案待复核|Review referred plan"
                )
                why = "已交给指定同事处理。|Assigned to a named colleague."
                step = (
                    "核对委托，重新比价或退回。|Verify the enquiry, then price or return it."
                    if x.purpose == "price"
                    else "复核候选行动，确认或退回。|Review alternatives, then act or return."
                )
        yield ctx.signal(
            p,
            "plan",
            "plan",
            label,
            f"/studio/{p.pk}",
            why,
            step,
            priority=priority,
            owner=owner,
            due=due,
            review=review,
            title=p.title,
            shipment=p.shipment_id,
            enquiry=p.enquiry_id,
            bill=p.bill_id,
        )


def task_group(path):
    slug = path.split("/")[2]
    if slug == "carrier-orders":
        return "freight"
    if slug.startswith("air-") or slug in ("flights", "waybills"):
        return "air"
    if slug.startswith(("ocean-", "sea-")):
        return "sea"
    if slug in (
        "certificates",
        "dossiers",
        "screenings",
        "advance-reports",
        "broker-cases",
        "dispatch-notices",
    ):
        return "docs"
    return "task"


def open_tasks(ctx):
    q = (
        product.tasks(ctx.ws, Task.objects.filter(workspace=ctx.ws, completed_at=None))
        .values_list(
            "pk",
            "number",
            "managed",
            "work_link",
            "title",
            "target_at",
            "due_on",
            "priority",
            "owner_id",
            "shipment_id",
            "shipment__number",
            "source",
            named=True,
        )
        .order_by("pk")
    )
    stream = q.iterator(chunk_size=250)
    while part := list(islice(stream, 250)):
        managed = [t for t in part if t.managed and t.work_link.startswith("/work/")]
        allowed = {t.pk for t in permitted_batch(ctx.req, managed)}
        gaps = (
            dict(disqualified(ctx.ws, (t for t in managed if t.pk in allowed), ctx.serving))
            if allowed
            else {}
        )
        for t in part:
            path = f"/tasks/{t.pk}"
            group = "task"
            if t.managed and t.work_link.startswith("/work/"):
                if t.pk not in allowed:
                    continue
                path = t.work_link
                group = task_group(path)
            target = timezone.localtime(t.target_at) if t.target_at else None
            day = target.date() if target else t.due_on
            record = ctx.signal(
                t,
                "task",
                group,
                "业务跟进|Follow-up",
                path,
                "处理源业务后自动更新任务状态。|The source workflow controls completion."
                if t.managed
                else "任务尚未记录处理结果。|The task has no resolution yet.",
                "前往源业务核实凭据并处理。|Check evidence in the owning workflow."
                if t.managed
                else "确认办理结果并记录依据。|Record the outcome and evidence.",
                priority=0
                if (target and target <= ctx.now) or (t.priority == "high" and day <= ctx.today)
                else 1
                if t.priority == "high" or day <= ctx.today
                else 2,
                due=target or day,
                title=t.title,
                owner=t.owner_id if t.pk not in gaps else None,
                shipment=t.shipment_id,
                managed=t.managed,
                refs=[t.shipment__number] if t.shipment_id else [],
            )
            yield t.source, record


def cutovers(ctx):
    if ctx.role not in LEADS:
        return
    for row in (
        OpeningBatch.objects.filter(workspace=ctx.ws, state="pending", kind="shipments")
        .exclude(preparer=ctx.req.member)
        .only("number", "system", "summary", "cutoff")
        .iterator()
    ):
        n = row.summary["count"]
        yield ctx.signal(
            row,
            "shipment-import",
            "freight",
            "复核在办交接|Review shipment cutover",
            f"/opening-shipments/{row.pk}",
            (f"{row.system} · {n} 票待交接", f"{row.system} · {n} shipments pending handover"),
            "核对主分单、交接清单、实际节点和未完事项。|Check the master and house records, controls, milestones and open work.",
            priority=1,
            review=True,
            refs=[row.system, row.cutoff],
        )
