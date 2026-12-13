# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Single-group, single-document interchanges under explicit partner profiles."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from ..boards.freight import canonical_digest, ensure

BNSF = "bnsf4010"
CNR = "cn8050"
PROFILES = {BNSF: "BNSF · 004010", CNR: "Canadian National · 008050"}
SCAC = {BNSF: "BNSF", CNR: "CN"}
VERSIONS = {BNSF: "004010", CNR: "008050"}
ENVS = {"T": "测试|Test", "P": "正式|Production"}
SEPARATORS = {"tilde": "~", "hex15": "Hex 15", "newline": "LF"}
END = {"tilde": "~", "hex15": "\x15", "newline": "\n"}
GROUP = {"997": "FA", "824": "AG", "404": "SR"}
RESULT = {
    "A": "格式接受|Acknowledged",
    "E": "格式有误|Accepted with errors",
    "R": "格式拒绝|Rejected",
    "TA": "业务接受|Accepted",
    "TE": "带差错接受|Accepted with errors",
    "TR": "业务拒绝|Rejected",
}


def printable(value, maximum, minimum=1):
    raw = str(value).strip()
    ensure(
        raw.isascii()
        and minimum <= len(raw) <= maximum
        and re.fullmatch(r"[A-Za-z0-9 .,/+()'&#@%_=-]+", raw),
        f"请按伙伴约定使用 {minimum} 至 {maximum} 位可交换英文文本，不要包含分隔符。",
    )
    return raw.upper()


def control(value, minimum=1, maximum=9):
    ensure(
        value.isascii() and value.isdigit() and minimum <= len(value) <= maximum,
        "请核对 EDI 数字控制号和位数。",
    )
    return value


def validate(mail):
    for token, maximum in [(mail.sender, 15), (mail.application, 12)]:
        ensure(
            re.fullmatch(r"[A-Z0-9_-]{2,15}", token)
            and len(token) <= maximum
            and token != SCAC[mail.profile],
            "请核对交换标识和应用标识。",
        )
    ensure(mail.profile != BNSF or mail.qualifier == "02", "当前 BNSF 约定使用 02 标识。")


def domain(m):
    return canonical_digest(m.profile, m.usage, m.sender)


def wrap(mail, ids, when, details):
    stamp = when.astimezone(ZoneInfo(mail.zone))
    receiver = SCAC[mail.profile]
    version = VERSIONS[mail.profile]
    end = END[mail.separator]
    component = "~" if end == "\x15" else ":"
    if mail.profile == CNR:
        component = ":"
    ic, gs, st = ids
    control(ic, 9)
    control(gs)
    ensure(gs == str(int(gs)), "请按整数填写功能组号，不带前置零。")
    control(st, 4)
    day, at = stamp.strftime("%Y%m%d"), stamp.strftime("%H%M")
    isa = [
        "ISA",
        "00",
        " " * 10,
        "00",
        " " * 10,
        mail.qualifier,
        mail.sender.ljust(15),
        "02",
        receiver.ljust(15),
        day[2:],
        at,
        "U" if mail.profile == BNSF else "^",
        version[:5],
        ic,
        "0",
        mail.usage,
        component,
    ]
    rows = [
        isa,
        ["GS", "SR", mail.application, receiver, day, at, gs, "X", version],
        ["ST", "404", st],
        *details,
        ["SE", str(len(details) + 2), st],
        ["GE", "1", gs],
        ["IEA", "1", ic],
    ]
    for row in rows[2:-3]:
        for field in row:
            ensure(
                field.isascii()
                and field.isprintable()
                and all(x not in field for x in ("*", end, component, "^")),
                "指令中含有不兼容的分隔符。",
            )
    output = end.join("*".join(v) for v in rows) + end
    validate_envelope(mail, output, False)
    return output


def validate_envelope(mail, raw, inbound=True):
    end = END[mail.separator]
    ensure(
        raw.isascii() and len(raw) > 106 and raw[105] == end, "请核对 ISA 长度、编码和约定分隔符。"
    )
    parts = raw.split(end)
    ensure(
        8 <= len(parts) <= 3001 and parts[-1] in ("", "\n", "\r\n"),
        "只接受完整的单信封指令或回执。",
    )
    segments = [s.strip("\r\n").split("*") for s in parts[:-1]]
    ensure(
        all(2 <= len(s) <= 32 and all(v.isprintable() for v in s) for s in segments),
        "请核对 EDI 段与分隔符。",
    )
    isa, group, start, *body, trailer, ge, iea = segments
    ensure(
        isa[0] == "ISA"
        and len(isa) == 17
        and [len(k) for k in isa[1:]] == [2, 10, 2, 10, 2, 15, 2, 15, 6, 4, 1, 5, 9, 1, 1, 1],
        "ISA 字段或定长标识不符。",
    )
    ensure(
        group[0] == "GS" and len(group) == 9 and start[0] == "ST" and len(start) == 3,
        "请核对组及事务报头。",
    )
    kind = start[1]
    ensure(
        kind in (("997", "824") if inbound else ("404",)) and group[1] == GROUP[kind],
        "用途和报文类型不匹配。",
    )
    remote = SCAC[mail.profile]
    sender = mail.sender
    app = mail.application
    qualifying = mail.qualifier
    version = VERSIONS[mail.profile]
    expected = (
        ("02", remote, qualifying, sender, remote, app)
        if inbound
        else (qualifying, sender, "02", remote, app, remote)
    )
    ensure(
        (isa[5], isa[6].rstrip(), isa[7], isa[8].rstrip(), group[2], group[3]) == expected,
        "发件方、收件方或应用标识不符。",
    )
    blank = ["00", " " * 10]
    ensure(
        isa[3:5] == blank
        and (
            isa[1:3] == blank
            or (mail.profile == CNR and kind == "824" and isa[1:3] == ["04", "SW824".ljust(10)])
        ),
        "不接受伙伴约定外的报头字段。",
    )
    ensure(
        group[7:] == ["X", version]
        and isa[12] == version[:5]
        and isa[15] == mail.usage
        and isa[14] in ("0", "1"),
        "X12 版本或测试标志不符。",
    )
    ensure(
        isa[16] in (":", "~", ">", "_", "^")
        and isa[16] != end
        and isa[11] in (("U", "^") if mail.profile == CNR else ("U",))
        and isa[11] != isa[16],
        "请核实复合和重复分隔符。",
    )
    control(isa[13], 9)
    control(group[6])
    control(start[2], 4)
    ensure(
        iea == ["IEA", "1", isa[13]]
        and ge == ["GE", "1", group[6]]
        and trailer == ["SE", str(len(body) + 2), start[2]],
        "信封、功能组、事务的数量或控制号不相符。",
    )
    ensure(
        not any(r[0] in ("SE", "GE", "IEA", "ISA", "GS", "ST") for r in body),
        "不支持嵌套或多份事务。",
    )
    ensure(
        len(group[4]) == 8
        and group[4].isdigit()
        and len(group[5]) in (4, 6)
        and group[5].isdigit(),
        "请核对报文生成时刻。",
    )
    try:
        stamp = datetime.strptime(
            group[4] + group[5], "%Y%m%d%H%M" if len(group[5]) == 4 else "%Y%m%d%H%M%S"
        )
        envelope = datetime.strptime(isa[9] + isa[10], "%y%m%d%H%M")
    except ValueError:
        ensure(False, "无效的 EDI 日期或时间。")
    ensure(abs((envelope - stamp).total_seconds()) <= 86400, "信封与组的日期不相符。")
    return (
        dict(interchange=isa[13], batch=group[6], transaction=start[2], message=kind),
        stamp,
        body,
    )


def functional(instruction, rows):
    ensure(len(rows) >= 2 and rows[0] == ["AK1", "SR", instruction.batch], "997 没有引用原功能组。")
    trailer = rows[-1]
    ensure(
        trailer[0] == "AK9" and 5 <= len(trailer) <= 10 and trailer[1] in ("A", "E", "R"),
        "请核对 AK9 状态。",
    )
    status = trailer[1]
    ensure(
        trailer[2:5] == ["1", "1", "0" if status == "R" else "1"],
        "本约定只处理一个组内单份 404 的完整回执。",
    )
    data = []
    if len(rows) > 2:
        ensure(
            len(rows) >= 4 and rows[1] == ["AK2", "404", instruction.transaction],
            "997 原事务号不符。",
        )
        tail = rows[-2]
        ensure(
            tail[0] == "AK5" and 2 <= len(tail) <= 7 and tail[1] in ("A", "E", "R"), "请核对 AK5。"
        )
        ensure((tail[1] == "R") == (status == "R"), "AK5 与 AK9 接受状态冲突。")
        if tail[1] == "E":
            status = "E"
        prior = None
        for row in rows[2:-2]:
            if row[0] == "AK3":
                ensure(
                    3 <= len(row) <= 5
                    and row[2].isdigit()
                    and 0 < int(control(row[2], 1, 6)) <= instruction.summary["segments"],
                    "请核对 AK3 段位置。",
                )
                prior = row[1]
            else:
                ensure(row[0] == "AK4" and prior and 4 <= len(row) <= 5, "AK4 缺少对应 AK3。")
            data.append("*".join(row))
        if len(tail) > 2:
            data.append("*".join(tail))
    if len(trailer) > 5:
        data.append("*".join(trailer))
    ensure(not data or status != "A", "无差错回复包含错误段。")
    return status, dict(messages=data)


def advice(instruction, rows):
    ensure(
        len(rows) >= 2
        and rows[0][0] == "BGN"
        and len(rows[0]) >= 4
        and rows[0][1:3] == ["00", "404"],
        "请提供 404 的 824 应用回复。",
    )
    oti = rows[1]
    ensure(
        oti[0] == "OTI"
        and len(oti) >= 10
        and oti[1] in ("TA", "TE", "TR")
        and oti[2:4] == ["BM", instruction.summary["bill"]],
        "OTI 原单号或应用状态不符。",
    )
    ensure(oti[8:10] == [instruction.batch, instruction.transaction], "824 原组或事务控制号不符。")
    refs = {}
    messages = []
    has_error = False
    for row in rows[2:]:
        if row[0] == "REF":
            ensure(len(row) >= 3 and row[1] not in refs and row[2], "应用回复中参考号重复或缺失。")
            refs[row[1]] = row[2]
        else:
            ensure(row[0] in ("TED", "NTE") and len(row) >= 3, "无法识别的应用回复段。")
            if row[0] == "TED":
                has_error = True
            messages.append("*".join(row))
    ensure(oti[1] != "TR" or has_error, "拒绝回执缺少 TED 错误说明。")
    ensure(oti[1] != "TA" or not has_error, "接受状态与差错说明不符。")
    if "EQ" in refs:
        ensure(refs["EQ"] == instruction.summary["equipment"], "回复设备号不符。")
    return oti[1], dict(messages=messages, references=refs)


def parse(instruction, raw, received):
    identity, when, rows = validate_envelope(instruction.account, raw)
    zone = ZoneInfo(instruction.account.zone)
    earliest = instruction.sent.astimezone(zone).replace(tzinfo=None, second=0, microsecond=0)
    latest = received.astimezone(zone).replace(tzinfo=None)
    ensure(earliest <= when <= latest, "伙伴报文时刻超出交出与接收范围。")
    status, info = (functional if identity["message"] == "997" else advice)(instruction, rows)
    return dict(**identity, status=status, facts=dict(created=when.isoformat(), **info))
