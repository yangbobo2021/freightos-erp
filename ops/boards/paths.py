# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Derive guidance from the same registered operations the freight desks publish."""

from ..actions.guidance import Path
from ..foundation.fingerprints import digest
from ..report_read import consistent_read
from .base import BOARDS, resolve, route


@consistent_read
def inspect(path, request, selected, now, en, prepare):
    board = resolve(request, path.subject)
    obj = board.query().filter(pk=selected).first()
    if obj is None:
        return {}
    command = board.commands[path.command.split(".")[1]]
    allowed = command.available(board, obj)
    return dict(
        record=obj.number,
        version=obj.version,
        to=route(path.subject, selected),
        basis=digest([obj.version, obj.state, allowed]),
        issue="" if allowed else path.condition.split("|")[en],
    )


def path(key, title, board, verb, condition, effect, *, start="", follows=()):
    source = BOARDS[board]
    command = source.commands[verb]
    steps = [source.title]
    if start:
        steps.append(source.commands[start].title)
    steps.append(command.title)
    return Path(
        key,
        title,
        route(board),
        tuple(steps),
        condition,
        effect,
        board + "." + verb,
        board,
        follows=follows,
        inspect=None if command.create else inspect,
    )


class Paths:
    def __iter__(self):
        # Board registration is complete once the product routes are loaded.
        yield path(
            "air.space",
            "空运选路与申请舱位|Find flights and request space",
            "air-files",
            "request",
            "选择开放的航空档案，核对各分单未配货量、航班及衔接，填写订舱申请号。|Open air file. Check remaining house allocations, flights and connections. Supply the request reference.",
            "按选路预占内部舱位，仍须核实航司回执。|Reserves capacity internally. Verify the carrier reply separately.",
            start="plan",
            follows=("air.confirm",),
        )
        yield path(
            "air.confirm",
            "登记航司确认|Confirm air booking",
            "air-bookings",
            "accept",
            "订舱已申请且没有待复核的变更，须取得承运人确认回执。|Requested booking with no pending revision. Carrier confirmation is required.",
            "核实首复时刻与承运凭据后确认舱位，地勤收运另行登记。|Confirm capacity with carrier evidence and first reply time. Record handling separately.",
        )
        yield path(
            "air.prealert",
            "接收空运进口预报|Accept import air pre-alert",
            "air-files",
            "import-advice",
            "核对代理来件、主分单、航线与货量，处理匹配差异。|Review agent evidence, master, houses, routing, quantities and mismatches.",
            "按已核对预报接收进口资料，后续到货和放货单独办理。|Accept verified import data. Record arrival and release separately.",
            start="read-advice",
        )
        yield path(
            "ocean.submit",
            "海运申请订舱|Submit a sea booking request",
            "ocean-bookings",
            "request",
            "选择草稿或退修中的订舱，先核实集运、货量、设备和实际报送凭证。|Draft or returned booking. Check the consol, cargo, equipment and proof of the actual request.",
            "登记已发生的申请和送达凭据，等待对方答复。|Record the actual application and delivery evidence. Await the reply.",
            follows=("ocean.confirm",),
        )
        yield path(
            "ocean.confirm",
            "登记船公司订舱确认或拒绝|Record the ocean carrier decision",
            "ocean-bookings",
            "reply",
            "待答复的申请或取消请求，核对原始回执和申请版本。|A pending request or cancellation, original reply and correct revision.",
            "按实际答复登记确认、拒绝、退修或取消结果，保留历史。|Record the carrier decision or request for changes, preserving history.",
        )
        yield path(
            "ocean.prealert",
            "接收海运进口预报|Receive an inbound sea pre-alert",
            "ocean-bookings",
            "import-advice",
            "核对预报原文、代理、航次、提单及匹配结果。|Check the original pre-alert, agent, voyage, bill of lading and matches.",
            "按确认的依据接收进口资料，实际到港与放货另行办理。|Accept verified import details. Record actual arrival and release separately.",
            start="read-advice",
        )


PATHS = Paths()
SUGGESTIONS = {
    "air.request": ("air.space", "air.confirm", "air.prealert"),
    "ocean.request": ("ocean.submit", "ocean.confirm", "ocean.prealert"),
}
