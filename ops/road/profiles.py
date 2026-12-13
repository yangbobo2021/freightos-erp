# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import (
    Lookup,
    choice,
    code,
    count,
    flag,
    instant,
    lines,
    location,
    number,
    proof,
    ref,
    text,
)
from ..boards.freight import PARTIES, country, ensure, qty
from ..boards.freight import amount_text as num
from ..models import Membership, Role
from ..movement import CONTAINERS
from ..regions import TIME_ZONES
from . import common as c
from . import maintenance as m
from .models import Fleet, RoadAsset, RoadDriver
from .rights import Profile, list_rights


@register
class Fleets(Profile):
    model = Fleet
    slug = c.FLEETS
    title = "陆运车队|Road carriers"
    subtitle = "核准自营与外协范围，查看司机、设备和证明。|Review fleet and supplier coverage, drivers, equipment and credentials."
    noun = "车队|Fleet"
    columns = ["车队|Fleet", "名称|Name", "经营方式|Operation", "基地|Home", "状态|Status"]
    search = ("number", "code", "name", "partner__name", "home")
    select = ("partner",)
    filters = {"customer": "partner_id"}

    def row(self, r):
        return [c.site(r), r.name, label(c.PROVIDERS[r.kind]), r.home, state(r.state, c.ACTIVE)]

    def display(self, r):
        return page(
            group(
                "运营范围|Operations",
                [
                    ("车队|Fleet", r.name),
                    ("类型|Type", label(c.PROVIDERS[r.kind])),
                    (
                        "合同方|Provider",
                        external(r.partner, "customers", "name")
                        if r.partner_id
                        else r.workspace.name,
                    ),
                    ("基地|Home", r.home),
                    ("作业时区|Time zone", r.zone),
                    ("调度联络|Dispatcher", r.desk),
                    (
                        "保障凭据|Coverage",
                        label(
                            "须单独核对|Separate credential"
                            if r.insurance
                            else "随承运资质核对|Included in authority"
                        ),
                    ),
                    ("准入依据|Evidence", r.evidence),
                    ("变更|Change", r.reason),
                ],
            ),
            list_rights(r.licences.filter(driver=None, asset=None)),
            table(
                "司机|Drivers",
                ["司机|Driver", "基地|Base", "状态|State"],
                [
                    [c.name(x), x.base, state(x.state, c.ACTIVE)]
                    for x in r.drivers.order_by("code")[:80]
                ],
            ),
            table(
                "车辆和设备|Assets",
                ["设备|Asset", "类型|Type", "基地|Base", "状态|State"],
                [
                    [c.plate(x), label(c.VEHICLE[x.kind]), x.base, state(x.state, c.ACTIVE)]
                    for x in r.assets.order_by("code")[:80]
                ],
            ),
            metrics=[("司机|Drivers", r.drivers.count()), ("设备|Assets", r.assets.count())],
            extra=dict(state=r.state),
        )

    @command(
        "new",
        "登记车队|Register fleet",
        [
            code("code", "代码|Code", 36),
            text("name", "名称|Name", 160),
            choice("kind", "经营方式|Operation", c.PROVIDERS),
            ref("partner", "外协合同方|Subcontractor", PARTIES, False),
            location("home", "基地地点代码|Home location"),
            choice("zone", "作业时区|Time zone", {k: k for k in TIME_ZONES}),
            text("desk", "调度联络|Dispatch contact", 120, False),
            flag("insurance", "单独核验保险凭据|Verify separate insurance", True),
            proof("准入、合同与保险核验依据|Authority and coverage basis"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        ensure((d["kind"] == "contract") == bool(d["partner"]), "仅外协车队须指定合同方。")
        return self.add(Fleet, "FL", **d)


@register
class Drivers(Profile):
    @command(
        "bind",
        "绑定司机账号|Assign driver account",
        [
            ref(
                "account",
                "司机账号|Driver account",
                Lookup(
                    Membership,
                    ("user__username", "user__first_name"),
                    lambda x: x.user.username,
                    lambda q, req, obj: q.filter(
                        active=True, role=Role.DRIVER, driving=None
                    ).select_related("user"),
                ),
                False,
            ),
            proof(),
        ],
        roles=LEADS,
        help="留空解除绑定。请先完成或取消未结班次。|Leave blank to unlink. Close or cancel outstanding shifts first.",
    )
    def bind(self, r, d):
        from . import roster

        ensure(r.account != d["account"], "账号未变化。")
        ensure(
            not r.duties.filter(state__in=roster.BOOKED).exists()
            and not r.assist.filter(state__in=roster.BOOKED).exists(),
            "请先完成或取消已排班次。",
        )
        revise(r, account=d["account"])

    model = RoadDriver
    slug = c.DRIVERS
    title = "司机档案|Drivers"
    subtitle = (
        "管理车队归属、常驻地和准驾范围。|Manage fleet assignment, base and approved classes."
    )
    noun = "司机|Driver"
    columns = ["司机|Driver", "车队|Fleet", "常驻|Base", "签发地|Issuer", "状态|State"]
    search = ("number", "code", "name", "base", "fleet__name", "fleet__code")
    select = ("fleet__partner", "account__user")
    filters = {"fleet": "fleet_id"}

    def row(self, r):
        return [c.name(r), c.site(r.fleet), r.base, r.issuer, state(r.state, c.ACTIVE)]

    def display(self, r):
        return page(
            group(
                "档案|Profile",
                [
                    ("姓名|Name", r.name),
                    ("车队|Fleet", c.site(r.fleet)),
                    ("常驻|Base", r.base),
                    ("档案签发地|Issuer", r.issuer),
                    ("内部索引|Internal reference", r.identity),
                    ("工作联络|Work contact", r.contact),
                    ("作业账号|Operator login", r.account.user.username if r.account_id else ""),
                    ("记录依据|Basis", r.evidence),
                    ("变更|Change", r.reason),
                ],
            ),
            list_rights(r.licences.all()),
            extra=dict(state=r.state),
        )

    @command(
        "new",
        "登记司机|Register driver",
        [
            c.FLEET,
            code("code", "内部代码|Code", 36),
            text("name", "姓名|Name", 100),
            location("base", "常驻地点代码|Base location"),
            country("issuer", "资质签发地|Issuing country"),
            code(
                "identity",
                "人员唯一档案索引|Unique driver file reference",
                64,
                hint="请使用档案代号，避免录入身份证号码。|Use internal references and avoid national IDs.",
            ),
            text("contact", "工作联络|Work contact", 100, False),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return self.add(RoadDriver, "DRV", **d)


def dimensions(d):
    kind = d["kind"]
    body = d["configuration"]
    sizes = c.unique(d.pop("sizes"), "size")
    d["sizes"] = sizes
    ensure(
        (kind == "tractor") == (body == "prime") and (kind == "chassis") == (body == "container"),
        "请核对动力、底盘与车身组合。",
    )
    ensure(
        bool(d["coupling"]) == (kind in ("tractor", "chassis", "trailer")),
        "牵引和被牵引设备须填写企业匹配代号。",
    )
    ensure(bool(sizes) == (kind == "chassis"), "仅集装箱底盘须选择可载箱型。")
    if body == "reefer":
        ensure(
            d["low"] is not None and d["high"] is not None and d["low"] <= d["high"],
            "请核对温控上下限。",
        )
    else:
        ensure(d["low"] is None and d["high"] is None, "请先选择温控设备。")
    if body in ("prime", "container"):
        ensure(
            not any(d[k] for k in ("pallets", "volume", "length", "width", "height")),
            "牵引车与底盘不登记货厢尺寸、容积或托盘。",
        )
    else:
        ensure(
            all(d[k] for k in ("length", "height", "width", "volume")), "请核对货厢有效尺寸与容积。"
        )
        ensure(d["volume"] <= d["length"] * d["height"] * d["width"], "有效容积超过货厢尺寸。")
        ensure(d["height"] <= d["overall"], "货厢净高不应超过车辆外高。")


def kit_fields():
    return [
        c.FLEET,
        code("code", "设备编号|Unit code", 36),
        code("registration", "注册号或车牌|Registration", 60),
        country("issuer", "登记地|Registered in"),
        location("base", "常驻地点代码|Base location"),
        choice("kind", "类型|Type", c.VEHICLE),
        choice("configuration", "车身|Body", c.BODY),
        code("coupling", "牵挂匹配代号|Coupling code", 24, False),
        qty("tare", "自重 kg|Tare kg"),
        qty("overall", "外高 m|Exterior height m"),
        qty(
            "capacity",
            "可用承载 kg|Allowed payload kg",
            hint="牵引车填可牵引的挂车连货总重。|For tractors use the permitted combined trailer and cargo mass.",
        ),
        qty("volume", "有效容积 m³|Usable m³", "0", default="0"),
        count("pallets", "托盘位|Pallet slots", 0, 999, default=0),
        qty("length", "有效长 m|Internal length m", "0", default="0"),
        qty("width", "有效宽 m|Internal width m", "0", default="0"),
        qty("height", "净高 m|Clear height m", "0", default="0"),
        number("low", "最低 °C|Min °C", "-200", "200", 2, required=False),
        number("high", "最高 °C|Max °C", "-200", "200", 2, required=False),
        lines(
            "sizes",
            "底盘可载箱型|Chassis sizes",
            [choice("size", "箱型|Size", {k: k for k in CONTAINERS})],
            lo=0,
            hi=len(CONTAINERS),
        ),
        instant("last_at", "期初里程读数时间|Opening reading at"),
        m.KM,
        m.DATE,
        m.DUE,
        proof("登记、检修与承载依据|Registration, service and capacity evidence"),
    ]


@register
class Assets(Profile):
    model = RoadAsset
    slug = c.VEHICLES
    title = "车辆与挂具|Vehicles & trailers"
    subtitle = "控制设备组合、可用空间、保养期限和能耗。|Check equipment, usable capacity, maintenance and energy."
    noun = "车辆或挂具|Vehicle or trailer"
    columns = [
        "注册号|Registration",
        "车队|Fleet",
        "类型|Type",
        "承载 kg|Payload kg",
        "复检日|Inspect by",
        "状态|State",
    ]
    search = ("number", "code", "registration", "base", "fleet__name", "fleet__code")
    select = ("fleet__partner",)
    filters = {"fleet": "fleet_id", "kind": "kind"}

    def row(self, r):
        return [
            c.plate(r),
            c.site(r.fleet),
            label(c.VEHICLE[r.kind]),
            num(r.capacity),
            str(r.inspect_by),
            state(r.state, c.ACTIVE),
        ]

    def display(self, r):
        flags = []
        if r.inspect_by < c.local(r.fleet) or (r.service_km is not None and r.service_km <= r.km):
            flags.append(
                note("复检或里程维护已到期。|Inspection or mileage service due.", "warning")
            )
        if r.services.filter(state__in=["open", "review"]).exists():
            flags.append(
                note(
                    "停驶中，待全部检修验收。|Off road pending release of all service jobs.",
                    "warning",
                )
            )
        return page(
            group(
                "车辆资料|Asset",
                [
                    ("注册号|Registration", r.registration),
                    ("车队|Fleet", c.site(r.fleet)),
                    ("登记地|Registered in", r.issuer),
                    ("基地|Base", r.base),
                    ("类型|Type", label(c.VEHICLE[r.kind])),
                    ("车身|Configuration", label(c.BODY[r.configuration])),
                    ("牵挂匹配|Coupling", r.coupling),
                    ("自重 kg|Tare kg", num(r.tare)),
                    ("外高 m|External height m", num(r.overall)),
                    ("可用载重 kg|Payload kg", num(r.capacity)),
                    ("有效容积 m³|Volume m³", num(r.volume)),
                    ("托盘位|Pallets", r.pallets),
                    (
                        "内部尺寸 m|Internal m",
                        " × ".join(map(num, (r.length, r.width, r.height))) if r.volume else "",
                    ),
                    (
                        "温控 °C|Temperature °C",
                        num(r.low) + " – " + num(r.high) if r.low is not None else "",
                    ),
                    ("箱型|Sizes", ", ".join(r.sizes)),
                    ("依据|Evidence", r.evidence),
                    ("变更|Change", r.reason),
                ],
            ),
            list_rights(r.licences.all()),
            table(
                "检修及故障|Service and defects",
                ["单号|Number", "类型|Type", "起始|Start", "状态|State"],
                [
                    [
                        link(x, c.SERVICES),
                        label(c.SERVICE_TYPES[x.kind]),
                        stamp(x.start),
                        state(x.state, c.MAINTENANCE),
                    ]
                    for x in r.services.order_by("-pk")[:60]
                ],
            ),
            table(
                "里程与能源|Mileage and energy",
                [
                    "读数编号|Reading ID",
                    "时间|Time",
                    "里程 km|Odometer",
                    "新增 km|Distance",
                    "能源|Energy",
                    "用量|Quantity",
                    "来源|Source",
                    "人员|By",
                    "依据|Evidence",
                ],
                [
                    [
                        "R" + str(x.pk),
                        stamp(x.at),
                        num(x.km),
                        num(x.distance),
                        label(c.ENERGY[x.fuel]) if x.fuel else "",
                        num(x.energy),
                        x.reference or x.source,
                        x.actor.user.username,
                        x.evidence,
                    ]
                    for x in r.readings.select_related("actor__user").order_by("-at", "-pk")[:120]
                ],
            ),
            notes=flags,
            metrics=[
                ("里程 km|Odometer", num(r.km)),
                ("下次保养 km|Service km", num(r.service_km)),
                ("复检日|Inspection due", str(r.inspect_by)),
            ],
            extra=dict(
                state=r.state,
                km=num(r.km),
                inspect_by=str(r.inspect_by),
                service_km=num(r.service_km),
                service_hold=bool(flags),
            ),
        )

    @command("new", "登记车辆或挂具|Register equipment", kit_fields(), create=True, style="primary")
    def new(self, r, d):
        dimensions(d)
        asset = self.add(RoadAsset, "VE", **d)
        m.verify_due(asset, asset.last_at, asset.inspect_by, asset.km, asset.service_km)
        m.reading(self, asset, asset.last_at, asset.km, asset.evidence, "initial")
        return asset

    @command(
        "read",
        "登记里程与用能|Record use",
        [
            instant("at", "读数时刻|Reading at"),
            m.KM,
            choice("fuel", "能源种类|Energy type", c.ENERGY, required=False),
            qty("energy", "用量|Quantity", required=False),
            proof(),
        ],
    )
    def read_meter(self, r, d):
        from .shifts import asset_change

        m.reading(self, r, source="manual", **d)
        asset_change(self, r)

    @command(
        "defect",
        "故障停用|Report defect",
        [
            instant("at", "发生时间|Occurred"),
            text("topic", "情况|Issue", 240),
            text("responsible", "处理单位|Assigned to", 140),
            proof(),
        ],
        style="danger",
    )
    def report_defect(self, r, d):
        return c.SERVICES, m.defect(self, r, **d)
