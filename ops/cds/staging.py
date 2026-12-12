# SPDX-FileCopyrightText: 2026 yangbobo2021
from hashlib import sha256

from django.utils import timezone

from ..access import Conflict, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..borders.handoff import task as filing_task
from ..borders.policy import FILINGS
from ..controls.registers import independent
from . import compare
from .models import ACTIVE, CDSTransmission
from .releases import REVISION

SLUG = "cds-transmissions"
STATES = {
    "draft": "报文待复核|Review XML",
    "approved": "批准待发送|Approved for sending",
    "sending": "递交中|Sending",
    "uncertain": "传输待核实|Delivery unknown",
    "sent": "已提交待通知|Sent to CDS",
    "rejected": "复核退回|Returned",
    "withdrawn": "已撤回|Recalled",
    "failed": "未通过传输|Not submitted",
}
ENVIRONMENTS = {"sandbox": "HMRC 沙箱|HMRC sandbox", "production": "HMRC 生产|HMRC production"}
VERSIONS = {"1.0": "1.0", "2.0": "2.0 · 仅沙箱|2.0 · sandbox only"}


def environment(ws):
    return "sandbox" if ws.training else "production"


def footprint(f, version, target, checksum, facts):
    return canonical_digest(REVISION, f.digest, version, target, checksum, facts)


def facts(f, xml, version):
    ensure(f.profile.channel == "gateway", "请使用授权接口渠道。")
    env = environment(f.workspace)
    ensure(env == "sandbox" or version == "1.0", "生产公司仅可准备 1.0 版。")
    data = compare.check(f, xml, version)
    ensure(len(data["lrn"]) <= 22, "本地参考号过长。")
    return data


def current(m):
    f = m.filing
    ensure(m.environment == environment(m.workspace), "工作环境已变动。")
    values = facts(f, m.xml, m.api_version)
    if (
        m.contract != footprint(f, m.api_version, m.environment, m.checksum, values)
        or m.checksum != sha256(m.xml.encode()).hexdigest()
        or m.facts != values
        or m.lrn != values["lrn"]
    ):
        raise Conflict("原始报文、官方版本或业务资料已变化。")
    return values


def tasks(req, m):
    path = route(SLUG, m.pk)
    resolve_action(req, path, "cds-xml", m.state)
    if m.state not in ACTIVE:
        filing_task(req, m.filing)
        return
    if m.state == "sent":
        return
    resolve_action(req, route(FILINGS, m.filing_id), "filing", m.number)
    e = m.filing.entry
    request_action(
        req,
        path,
        "cds-xml",
        e.shipment.number + " · CDS " + STATES[m.state].split("|")[0],
        "请核实当前报文和委托，传输不确定时先核实渠道回执。",
        shipment=e.shipment,
        due=e.due,
        urgent=m.state in ("sending", "uncertain"),
    )


def create(board, d):
    f = d["filing"]
    env = environment(board.ws)
    data = facts(f, d["xml"], d["api_version"])
    ensure(not f.cds_transmissions.filter(state__in=ACTIVE).exists(), "交接已有待办或已发报文。")
    checksum = sha256(d["xml"].encode()).hexdigest()
    ensure(
        not board.query().filter(state__in=ACTIVE, environment=env, lrn=data["lrn"]).exists(),
        "此 LRN 已用于另一份在途或已发报文。",
    )
    m = board.add(
        CDSTransmission,
        "CDS",
        author=board.req.member,
        environment=env,
        contract=footprint(f, d["api_version"], env, checksum, data),
        checksum=checksum,
        lrn=data["lrn"],
        facts=data,
        **d,
    )
    revise(f)
    record_event(board.req, f, "cds_stage", xml=m.number, sha256=m.checksum)
    tasks(board.req, m)
    return m


def review(board, m, d):
    independent(board, m)
    ok = d["decision"] == "accept"
    if ok:
        current(m)
        ensure(d["confirmed"], "请逐项确认当地申报规范、授权及附加内容。")
    revise(
        m,
        state="approved" if ok else "rejected",
        reviewer=board.req.member,
        decision=d["evidence"],
        reviewed_at=timezone.now(),
    )
    tasks(board.req, m)


def recall(board, m, d):
    revise(m, state="withdrawn", reason=d["evidence"])
    tasks(board.req, m)


def available(f):
    return f.state == "approved" and not f.cds_transmissions.filter(state__in=ACTIVE).exists()
