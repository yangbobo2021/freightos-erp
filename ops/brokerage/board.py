# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..access import LEADS, OPERATIONS
from ..boards.base import Board, command, external, label, page, register, state
from ..boards.forms import area, choice, day, instant, proof, ref, text
from ..boards.freight import JOBS, country
from ..dossiers.common import PROOFS
from ..dossiers.planning import MEDIUM
from ..models import Role, Stage
from ..movement import next_step
from ..planning import SNAPSHOT
from . import plans, service
from .guards import SIDE, SLUG, STATES, change_locked
from .models import BrokerCase
from .panels import display

CONTROL = (*OPERATIONS, Role.CUSTOMS)
VERIFY = (*LEADS, Role.CUSTOMS)
WHEN = instant("at", "实际时间|Actual time")
ORIGIN = text("origin", "通知方及渠道|Source and channel", 160)
TRANSFER = choice("medium", "交付方式|Medium", MEDIUM, default="electronic")
RECORD = [WHEN, ORIGIN, proof()]
JOB = ref("shipment", "单票|Shipment", JOBS)


def mutable(c):
    return c.shipment.stage not in (Stage.CLOSED, Stage.CANCELLED) and c.state != "void"


def allow(*states):
    return lambda c: mutable(c) and c.state in states


@register
class Brokerage(Board):
    module = "dossiers"
    slug = SLUG
    model = BrokerCase
    title = "报关协同|Customs coordination"
    subtitle = "核实报关行授权、交单、补正、申报回执及放行依据。|Check broker mandates, handovers, corrections and official release evidence."
    noun = "报关委托|Broker case"
    states = STATES
    write = CONTROL
    select = ("shipment", "broker")
    filters = {
        "shipment": "shipment_id",
        "customer": ("shipment__customer_id", "broker_id"),
        "consol": "shipment__consol_id",
        "country": "country",
        "side": "side",
    }
    search = (
        "number",
        "shipment__number",
        "shipment__reference",
        "shipment__hbl",
        "broker__name",
        "identity__name",
        "country",
        "office",
        "reference",
    )
    columns = (
        "委托|Case",
        "单票|Shipment",
        "报关行|Broker",
        "环节|Side",
        "国家或地区|Country",
        "关区|Office",
        "受理号|Filing ref.",
        "交单期限|Due",
        "进度|Status",
    )

    def row(self, c):
        return [
            c.number,
            external(c.shipment, "shipments"),
            c.identity["name"],
            label(SIDE[c.side]),
            c.country,
            c.office,
            c.reference,
            c.due,
            state(c.state, STATES),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待交单|Collecting", q.filter(state="collect").count()),
                ("补正或暂停|Correction or hold", q.filter(state__in=("hold", "change")).count()),
                ("放行待核|Review", q.filter(state="review").count()),
                ("已核实放行|Released", q.filter(state="released").count()),
            ]
        )

    def display(self, c):
        return display(self, c)

    def visible(self, c):
        result = super().visible(c)
        if (
            c
            and c.state == "review"
            and c.releases.filter(revision=c.revision, author=self.req.member).exists()
        ):
            return [item for item in result if item["code"] != "review"]
        return result

    @command(
        "plan",
        "安排报关|Arrange brokerage",
        [
            JOB,
            country(
                "jurisdiction", "指定地区（留空按起讫地）|Jurisdiction override", required=False
            ),
        ],
        create=True,
        preview=True,
    )
    def plan(self, c, d):
        return plans.propose(self, d)

    @command(
        "new",
        "确认报关委托|Confirm appointment",
        [
            SNAPSHOT,
            JOB,
            ref(
                "broker",
                "指定报关行|Broker",
                plans.AGENCY,
                hint="在往来单位中为受托方登记报关行身份。|Assign the broker relationship in the directory.",
            ),
            text("office", "办理关区或口岸|Customs office or port", 120),
            instant("appointed", "实际委托时刻|Appointment time"),
            day("due", "交单期限|Due"),
            proof("委托授权依据|Authority", "authorization"),
            area("instructions", "经核对的办理要求|Instructions", 900),
            TRANSFER,
            ref(
                "dossier",
                "已有报关交单（留空建立新清单）|Existing pack (optional)",
                plans.PACKS,
                False,
            ),
        ],
        create=True,
        help="保存委托和交单要求，不向报关行或监管机构发报。|Creates an instruction and document checklist. No transmission to a broker or authority.",
    )
    def new(self, c, d):
        return plans.create(self, d)

    @command(
        "lodge",
        "登记受理|Record filing acceptance",
        [text("reference", "受理或申报编号|Filing reference", 120), *RECORD],
        when=allow("collect", "lodged", "change"),
        help="全部交单收妥后按报关行反馈登记实际受理。|Verify acceptance against the broker's reply after all documents are acknowledged.",
    )
    def lodge(self, c, d):
        service.lodge(self, c, d)

    @command(
        "ask",
        "追加补件|Request more documents",
        [
            WHEN,
            ORIGIN,
            day("due", "补件期限|Correction due"),
            TRANSFER,
            proof("补件要求及依据|Request and authority"),
        ],
        when=mutable,
        help="将新增交单清单，原放行核验失效。退回已有文件请从原交单处理。|Adds a supplemental pack and retires any current release. Use the existing pack for returned items.",
    )
    def ask(self, c, d):
        service.ask(self, c, d)

    @command(
        "hold",
        "登记暂停|Record hold",
        RECORD,
        when=lambda c: mutable(c) and c.state != "hold",
        style="danger",
        help="按实际通知暂停，旧的放行核验不再适用。|A hold retires any current release.",
    )
    def hold(self, c, d):
        service.hold(self, c, d)

    @command(
        "resume",
        "核准恢复办理|Resume processing",
        RECORD,
        roles=VERIFY,
        when=allow("hold"),
        help="恢复后仍须核实放行结果。|A fresh release review is required.",
    )
    def resume(self, c, d):
        service.resume(self, c, d)

    @command(
        "release",
        "登记放行通知|Record release notice",
        [
            text("authority", "签发机构|Issuing authority", 160),
            text("reference", "放行凭证编号|Release reference", 120),
            instant("at", "实际放行时刻|Released at"),
            ref("original", "已复核的本票凭证|Reviewed release document", PROOFS, False),
            proof("放行凭据及核实渠道|Release evidence and source"),
        ],
        when=allow("lodged"),
    )
    def release(self, c, d):
        service.register_release(self, c, d)

    @command(
        "review",
        "独立核实放行|Verify release",
        [
            choice(
                "decision",
                "核实结果|Decision",
                {"approve": "放行属实|Verified", "reject": "退回核对|Return for correction"},
            ),
            proof("独立核实依据|Independent review"),
        ],
        roles=VERIFY,
        when=allow("review"),
    )
    def review(self, c, d):
        service.review(self, c, d)

    def when(self, c):
        return [
            day(
                "day",
                "单票放行日期|Job clearance date",
                default=timezone.localdate(c.last_at).isoformat(),
            ),
            proof("单票推进依据|Posting evidence"),
        ]

    @command(
        "apply",
        "登记单票放行|Post clearance to shipment",
        "when",
        when=lambda c: (
            allow("released")(c)
            and c.gate in (Stage.CLEARED, Stage.RELEASED)
            and next_step(c.shipment) == c.gate
        ),
    )
    def apply(self, c, d):
        service.apply(self, c, d)

    @command(
        "void",
        "撤销委托|Withdraw appointment",
        RECORD,
        roles=LEADS,
        style="danger",
        when=lambda c: mutable(c) and not change_locked(c) and not c.restrictions,
        help="请核实正式撤回通知及既有受理处置。有关交单仍保留，须另行处理。|Confirm withdrawal and disposition of existing filings. Document packs remain separate.",
    )
    def withdraw(self, c, d):
        service.withdraw(self, c, d)
