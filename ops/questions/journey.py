# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile the time and scope of one shipment. No message bodies or invoice amounts."""

import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from .. import product
from ..air.models import AirIncident
from ..air.timetable import facts as flights
from ..billing import exposure
from ..boards.base import BOARDS
from ..brokerage.panels import facts as brokerage
from ..carriage import outturn
from ..carriage.models import CarrierOrder
from ..carriage.panels import facts as orders
from ..milestones import actual_days
from ..models import Stage
from ..sales.tracking import status as commitment
from ..sea.jobs import facts as ocean


def instant(value):
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M %z")


def joined(*parts):
    return " · ".join(str(v) for v in parts if v is not None and v != "")


class Journey:
    def __init__(self, q, job):
        self.q = q
        self.now = timezone.now()
        self.job = job
        self.t = q.t
        self.path = f"/shipments/{job.pk}"
        self.events = actual_days(job)
        self.tasks = sorted(
            (
                t
                for t in job.tasks.all()
                if not t.completed_at and product.has_access(q.ws, t.work_link)
            ),
            key=lambda t: (t.due_on, t.priority != "high", t.pk),
        )
        self.legs = sorted(
            (leg for leg in job.legs.all() if not leg.void_reason), key=lambda leg: leg.sequence
        )
        self.air = flights(job)
        self.incidents = (
            list(
                AirIncident.objects.filter(
                    workspace=q.ws, house_id=self.air["house"], state="open"
                ).order_by("pk")
            )
            if self.air
            else []
        )
        self.sea = ocean(job)
        self.customs = brokerage(job)
        self.scope = outturn.public(job)
        self.orders = orders(job)
        self.actual = {
            key: (pickup, received)
            for key, pickup, received in CarrierOrder.objects.filter(
                workspace=q.ws, shipment=job, pk__in=[r["id"] for r in self.orders]
            ).values_list("pk", "collected_at", "received_at")
        }
        self.agreed = commitment(job)
        self.hold = exposure.stopped(exposure.evaluate(q.ws, [job])[job.pk], "release")
        self.changes = any(
            t.source.startswith(("flight-", "sailing-", "sea-change")) for t in self.tasks
        )
        self.pending = self.reasons()
        self.etd, self.eta = self.plan()
        self.rows = []
        self.notes = []

    def reasons(self):
        """Never publish obsolete timing when a complete movement is under review."""
        t = self.t
        out = []
        if self.job.stage == Stage.CANCELLED:
            return [t("单票已取消", "Shipment cancelled")]
        if self.air and self.air["phase"] != "confirmed":
            out.append(
                t("空运改配待核", "Air routing under review")
                if self.air["phase"] == "review"
                else t("空运舱位未全数确认", "Only partially allocated or unconfirmed")
            )
        if self.air:
            for batch in self.air["batches"]:
                if gap := batch.get("proof"):
                    out.append(joined(gap["code"], t(*gap["title"]), gap["airport"], gap["at"]))
        if self.sea and (
            self.sea["review"]
            or self.sea["state"] not in ("confirmed", "moving", "received", "closed")
        ):
            out.append(t("海运订舱待核", "Ocean booking under review"))
        if self.changes:
            out.append(t("变更待跟进", "Schedule change requires follow-up"))
        if any(r["state"] == "hold" for r in self.orders):
            out.append(t("承运交接暂停", "Carrier hold"))
        if any(
            r["state"] in ("hold", "change") or r["state"] == "released" and not r["valid"]
            for r in self.customs
        ):
            out.append(t("关务状态待核", "Brokerage needs review"))
        if self.incidents:
            out.append(t("空运异常待核", "Open air exception"))
        if self.sea and self.sea["claim"]:
            out.append(t("点收差异待核", "Tally discrepancy"))
        return out

    def plan(self):
        if self.pending:
            return None, None
        if self.air:
            return self.air["etd"], self.air["eta"]
        if self.job.stage == Stage.DRAFT:
            return None, None
        c = self.job.consol
        start, end = (c.etd, c.eta) if c else (None, None)
        if self.legs:
            if self.legs[0].origin == self.job.origin:
                start = timezone.localdate(self.legs[0].depart_at)
            if self.legs[-1].destination == self.job.destination:
                end = timezone.localdate(self.legs[-1].arrive_at)
        return start, end

    def digest(self):
        """Record a fingerprint per topic. Never stash personal or commercial facts in chat state."""

        def digest(rows):
            data = json.dumps(rows, sort_keys=True, cls=DjangoJSONEncoder).encode()
            return hashlib.sha256(data).hexdigest()

        return {
            "job": digest([self.job.version, self.events]),
            "delivery": digest(self.scope),
            "air": digest([self.air, [(r.pk, r.version) for r in self.incidents]]),
            "ocean": digest(
                [
                    self.sea,
                    [
                        (b["id"], bool(b["expires"] and b["expires"] < self.now))
                        for b in self.sea["papers"]
                    ]
                    if self.sea
                    else [],
                ]
            ),
            "legs": digest([self.orders, self.actual, [(r.pk, r.version) for r in self.legs]]),
            "release": digest([self.customs, self.hold]),
            "plan": digest(
                [
                    self.agreed,
                    self.etd,
                    self.eta,
                    self.job.consol.version if self.job.consol_id else None,
                    self.q.day,
                ]
            ),
            "tasks": digest([(r.pk, r.version) for r in self.tasks]),
        }

    def row(self, label, value, note="", to=""):
        if to and to.startswith("/work/"):
            board = BOARDS.get(to.split("/")[2])
            if (
                not board
                or self.q.req.member.role not in board.read
                or not product.permitted(self.q.ws, board)
            ):
                to = ""
        self.rows.append(dict(label=label, value=str(value), note=note, to=to or self.path))

    def timing(self):
        t = self.t
        arrived = self.events.get(Stage.ARRIVED)
        delivered = self.events.get(Stage.DELIVERED)
        if self.job.stage == Stage.UNDELIVERED:
            return joined(
                t("未交付结案", "Closed without delivery"), self.events.get(Stage.UNDELIVERED)
            )
        if delivered:
            return joined(t("整票已签收", "Shipment delivered"), delivered)
        if arrived:
            return joined(t("整票实际到达", "Shipment arrived"), arrived)
        if self.job.stage == Stage.CANCELLED:
            return t("原运输计划已失效。", "The shipment plan is no longer active.")
        if self.pending:
            return t("整票到达时间待核", "Whole-shipment timing under review")
        if self.eta and self.eta < self.q.day:
            return t(
                f"已过计划到达日 {self.eta}，尚无整票到达凭据。",
                f"ETA {self.eta} has passed. Whole-shipment arrival is unverified.",
            )
        if self.eta:
            return joined(t("整票计划到达", "Planned arrival"), self.eta)
        return t("尚无可核实的整票到达日期。", "No verified whole-shipment arrival date yet.")

    def schedule(self):
        t = self.t
        lines = []
        if self.etd or self.eta:
            self.row(
                t("整票计划", "Shipment plan"),
                joined(
                    f"ETD {self.etd}" if self.etd else "", f"ETA {self.eta}" if self.eta else ""
                ),
                joined(
                    self.q.ws.time_zone, t("不能替代实际凭据", "Not a record of actual movement")
                ),
            )
        if self.agreed and self.agreed["requested"]:
            due = self.agreed["requested"]
            result = self.agreed["result"]
            label = t("尚待到达", "Awaiting arrival")
            if result == "cancelled":
                label = t("已取消", "Cancelled")
            elif result == "met":
                label = t("按期到达", "Arrived on time")
            elif result == "late":
                delta = self.agreed["delta"]
                label = t(f"实际晚到 {delta} 天", f"Arrived {delta} days late")
            elif result == "unverified":
                label = t(
                    "已过要求日，尚无到达记录",
                    "Requested date has passed without an arrival record",
                )
            elif self.eta and str(self.eta) > due:
                label = t("按现计划有延误风险", "Current plan is later than requested")
            self.row(t("客户要求到达", "Requested arrival"), due, label)
            lines.append(label)
        return lines
