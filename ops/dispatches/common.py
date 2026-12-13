# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import OPERATIONS
from ..boards.base import route
from ..boards.forms import Lookup
from ..directory.models import DirectorySite
from ..dossiers.models import Dossier
from ..models import Customer, Role

SLUG = "dispatch-notices"
STAFF = (*OPERATIONS, Role.SERVICE)
TOPICS = {
    "confirm": "订舱确认|Booking confirmation",
    "alert": "运输预报|Pre-alert",
    "change": "班期调整|Schedule change",
    "arrival": "到达通知|Arrival notice",
    "delivery": "签收通知|Delivery notice",
    "progress": "进度更新|Status update",
    "documents": "文件交付|Document handover",
}
LANG = {"zh": "中文|Chinese", "en": "英文|English"}
AUDIENCE = {"customer": "委托客户|Customer", "agent": "指定代理|Appointed agent"}
STATES = {
    "review": "待复核|In review",
    "change": "待重拟|Changes needed",
    "ready": "已核准|Approved",
    "sent": "等待回执|Awaiting reply",
    "complete": "已发出|Sent",
    "confirmed": "已收妥|Acknowledged",
    "void": "已终止|Discontinued",
    "superseded": "已被替代|Replaced",
}
LIVE = ("review", "change", "ready", "sent")
ACTIONS = {
    "create": "拟稿|Drafted",
    "redraft": "重拟|Revised",
    "approve": "复核通过|Approved",
    "reject": "退回修改|Returned",
    "send": "登记交付|Handed over",
    "amend": "要求更正|Correction requested",
    "confirm": "确认收妥|Acknowledged",
    "bounce": "未送达|Not delivered",
    "void": "终止跟进|Discontinued",
    "hide": "停止门户展示|Removed from portal",
    "revoke": "依据变更|Evidence changed",
}
CHANNELS = {
    "email": "电子邮件|Email",
    "platform": "指定平台|Partner system",
    "portal": "客户门户|Client portal",
    "partner": "代理空间|Agency workspace",
}
AGENTS = Lookup(
    Customer,
    ("number", "name", "country", "email"),
    lambda o: f"{o.number} · {o.name} · {o.email}",
    lambda q, r, obj: q.filter(active=True, relations__icontains='"agent"'),
)
SITES = Lookup(
    DirectorySite,
    ("label", "party__name", "party__number", "city", "email"),
    lambda s: f"{s.party.name} · {s.label} · {s.email}",
    lambda q, r, obj: q.filter(active=True, party__active=True).select_related("party"),
)
PACKS = Lookup(
    Dossier,
    ("number", "recipient", "shipment__hbl", "shipment__number"),
    lambda p: f"{p.number} · {p.recipient} · {p.shipment.number}",
    lambda q, r, obj: q.filter(
        state="ready",
        direction="out",
        medium="electronic",
        purpose__in=("trade", "delivery", "custom"),
    ).select_related("shipment"),
)


def path(n):
    return route(SLUG, n.pk)


def latest(n):
    return n.editions.select_related(
        "site", "pack__shipment", "source", "author__user", "reviewer__user", "sender__user"
    ).get(revision=n.revision)
