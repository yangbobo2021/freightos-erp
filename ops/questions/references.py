# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve an explicit freight reference against current links in one office."""

import re
from dataclasses import dataclass
from unicodedata import normalize

from django.db.models import Q
from rest_framework.exceptions import ValidationError

from ..air.common import ACTIVE
from ..air.guards import canonical
from ..air.models import AirLoad, House
from ..carriage.models import RETIRED, CarrierOrder
from ..models import Container, Shipment
from ..sea.models import RELEASED, SeaPart, SeaUnit, Stuffing

# Staff can use a named identifier with quoted punctuation or a compact reference.
KINDS = {
    "consol": ("集运", "Consolidation", r"集运(?:单)?|consolidation|consol"),
    "mawb": (
        "航空主单",
        "MAWB",
        r"航空主运单|空运主运单|航空主单|空运主单|mawb|master\s+(?:awb|air\s*waybill)",
    ),
    "hawb": (
        "航空分单",
        "HAWB",
        r"航空分运单|空运分运单|航空分单|空运分单|hawb|house\s+(?:awb|air\s*waybill)",
    ),
    "master": (
        "主单",
        "Master",
        r"海运主提单|海运主单|主提单|主运单|主单|mb/?l|master\s+(?:bill(?: of lading)?|b/?l|waybill)",
    ),
    "house": (
        "分单",
        "House",
        r"海运分提单|海运分单|分提单|分运单|分单|hb/?l|house\s+(?:bill(?: of lading)?|b/?l|waybill)",
    ),
    "container": ("箱号", "Container", r"集装箱(?:箱)?|货柜|箱号|柜号|container|cntr"),
    "customer": (
        "客户参考号",
        "Client reference",
        r"客户(?:参考|委托|订单|单号)|订单号|委托参考|客参|业务参考|(?:customer|client)\s*(?:ref(?:erence)?\.?|order|po)|purchase order|po",
    ),
    "booking": (
        "订舱",
        "Booking",
        r"订舱(?:确认|参考|委托)?|booking(?:\s+(?:ref(?:erence)?|confirmation))?",
    ),
    "carrier": (
        "承运跟踪",
        "Carrier tracking",
        r"承运委托|跟踪号|追踪号|物流单|快递单|tracking(?:\s*(?:id|ref))?|carrier order",
    ),
    "transport": (
        "运输单据",
        "Transport document",
        r"海运提单|提单|运单|航空货运单|awb|waybill|air\s*waybill|bill of lading|b/l",
    ),
    "any": ("业务编号", "Reference", r"查件|查货|查单|查一下|跟踪|查询|track|trace|look up"),
}
LABELS = "|".join(f"(?P<{key}>{expr})" for key, (_, _, expr) in KINDS.items())
AIR_NUMBER = r"[0-9]{3}[- ]?[0-9]{4} ?[0-9]{4}"
BOX = r"[a-z]{3}[ujz][- ]?[0-9]{6}[- ]?[0-9]"
QVALUE = r'["“「]([^"”」\n]{1,160})["”」]'
PLAIN = rf"(?:{AIR_NUMBER}|{BOX}|[a-z0-9][a-z0-9/._-]{{0,159}})"
NAMED = re.compile(
    rf"(?=(?P<full>(?<![a-z0-9])(?:{LABELS})(?:(?![a-z])|(?<![a-z]))\s*(?:号码|编号|单号|号|number|id\b|no\.?)?\s*(?:是|为|is\b)?\s*[#:：]?\s*"
    rf"(?:{QVALUE}|({PLAIN})(?![a-z0-9/_-]))))",
    re.I | re.ASCII,
)
STANDARD = re.compile(
    rf"(?<![a-z0-9/._-])(?:(?P<mawb>{AIR_NUMBER})|(?P<container>{BOX})|(?P<consol>M\d{{7,20}}))(?![a-z0-9/_-])",
    re.I | re.ASCII,
)
SERVICE_CODE = re.compile(r"(?<![A-Z0-9])(?:SR|CP)\d{7,20}(?![A-Z0-9])", re.I)
INTERNAL = re.compile(r"(?:S|BI|VB|SR|CP)\d{7,20}", re.I)
EQUIPMENT = re.compile(r"(?:[0-9]+[x×])?(?:20|40|45)(?:hq|gp|rf|hc|ot|fr|rh|ft)", re.I)
ACTION_REFS = re.compile(r"(?:BI|VB|S|M|SR|CP)\d{7,20}", re.I)
NEEDS_VALUE = re.compile(
    r"(?:主单号|分单号|提单号|箱号|柜号|客户参考号|订舱号|跟踪号|运单号|[mh]awb|[mh]bl|tracking number|^查件|^查货)\s*[#：:]?\s*(?:$|[?？])",
    re.I,
)


@dataclass(frozen=True)
class Reference:
    kind: str
    value: str

    def label(self, q):
        return q.t(*KINDS[self.kind][:2]) + " · " + self.value

    def public(self):
        return dict(kind=self.kind, value=self.value)


def split(q):
    text = normalize("NFKC", q.text).strip()
    refs = set()
    covered = []
    quoted_text = [m.span() for m in re.finditer(QVALUE, text)]
    # Quoted PO numbers may include words that are also actions or billing intents.
    for match in NAMED.finditer(text):
        if any(a <= match.start() < b for a, b in covered + quoted_text):
            continue
        kind = next(k for k in KINDS if match[k])
        quoted, plain = match.groups()[-2:]
        token = quoted.strip() if quoted else plain.rstrip(".")
        # A compact label without a digit is usually a noun in normal conversation.
        if (
            not token
            or not quoted
            and not any(c.isdigit() for c in token)
            and not re.search(r"[#:]", match["full"])
        ):
            continue
        if kind == "any" and not quoted:
            if (
                INTERNAL.fullmatch(token)
                or EQUIPMENT.fullmatch(token)
                or re.fullmatch(r"[0-9]{4}[-./][0-9]{1,2}(?:[-./][0-9]{1,2})?", token)
                or re.fullmatch(r"[0-9]+[dD]?", token)
                and len(token) != 11
            ):
                continue
            if re.fullmatch(AIR_NUMBER, token):
                kind = "mawb"
            if re.fullmatch(BOX, token, re.I):
                kind = "container"
        refs.add(Reference(kind, token))
        covered.append(match.span("full"))
    for match in STANDARD.finditer(text):
        if any(a <= match.start() < b for a, b in covered + quoted_text):
            continue
        if (
            match.lastgroup == "mawb"
            and match[0].isdecimal()
            and text != match[0]
            and not re.search(r"航空|空运|主单|查件|查货|运单|awb|track|flight", text, re.I)
        ):
            continue
        refs.add(Reference(match.lastgroup, match[0]))
        covered.append(match.span())
    if (
        not refs
        and re.fullmatch(PLAIN, text, re.I)
        and re.search("[a-z]", text, re.I)
        and re.search("[0-9]", text)
        and not ACTION_REFS.fullmatch(text)
        and not EQUIPMENT.fullmatch(text)
    ):
        if len(text) >= 4:
            refs.add(Reference("any", text))
            covered.append((0, len(text)))
    if len(refs) > 1:
        raise ValidationError(
            q.t("请一次核对一个运输编号。", "Check one freight reference at a time.")
        )
    if not refs:
        if (
            NEEDS_VALUE.search(text)
            or re.search(
                r"^(?:查件|查货|查单|箱号|主单号|分单号|客户参考号|跟踪号|运单号|订舱号|(?:track|[mh]awb|[mh]bl|tracking number|container no\.?)\b)",
                text,
                re.I | re.ASCII,
            )
            and not re.search(r"(?:S|BI|VB|SR|CP)\d{7,20}", text, re.I)
        ):
            raise ValidationError(
                q.t(
                    "请附完整编号，含空格时用引号括起。",
                    "Provide the full reference. Quote references containing spaces.",
                )
            )
        return None, text
    for a, b in sorted(covered, reverse=True):
        text = text[:a] + " " + text[b:]
    return normalized(refs.pop()), text.strip()


def normalized(ref):
    if ref.kind == "container":
        return Reference(
            ref.kind,
            re.sub(r"[ -]", "", ref.value).upper()
            if re.fullmatch(BOX, ref.value, re.I)
            else ref.value,
        )
    if ref.kind == "mawb" and re.fullmatch(r"[0-9 -]+", ref.value):
        return Reference(ref.kind, canonical(ref.value))
    return ref


def connected(ws, ref):
    """Keep matching at house level. One shared unit or batch may serve only a subset."""
    value = ref.value
    kind = ref.kind
    broad = kind == "any"
    transport = kind == "transport" or broad
    parts = SeaPart.objects.filter(workspace=ws, active=True).exclude(booking__state__in=RELEASED)
    houses = House.objects.filter(workspace=ws).exclude(file__state="cancelled")
    target = Q(pk__in=[])

    def related(rows, field="shipment_id"):
        return Q(pk__in=rows.order_by().values(field))

    if broad:
        target |= Q(number__iexact=value)
    if broad or kind == "consol":
        target |= Q(consol__number__iexact=value)
    if broad or kind == "customer":
        target |= Q(reference__iexact=value) | related(parts.filter(party_ref__iexact=value))
    if transport or kind in ("master", "mawb"):
        variants = Q(consol__mbl__iexact=value)
        if re.fullmatch(AIR_NUMBER, value):
            digits = re.sub("[ -]", "", value)
            variants |= Q(consol__mbl__iexact=digits[:3] + "-" + digits[3:]) | Q(
                consol__mbl__iexact=digits
            )
        if kind == "mawb":
            variants &= Q(mode="air")
        else:
            variants |= related(
                parts.filter(booking__bills__part=None, booking__bills__reference__iexact=value)
            )
        target |= variants
    if transport or kind in ("house", "hawb"):
        variants = Q(hbl__iexact=value) | related(houses.filter(label__iexact=value))
        if kind == "hawb":
            variants &= Q(mode="air")
        else:
            variants |= related(parts.filter(bill__reference__iexact=value))
        target |= variants
    if broad or kind == "container":
        unit_code = normalized(Reference("container", value)).value
        target |= related(Container.objects.filter(workspace=ws, code__iexact=unit_code))
        units = SeaUnit.objects.filter(workspace=ws, code__iexact=unit_code).exclude(state="void")
        target |= related(units.filter(part__in=parts), "part__shipment_id")
        contents = Stuffing.objects.filter(workspace=ws, part__in=parts, unit__in=units, voided="")
        target |= related(contents, "part__shipment_id")
    if broad or kind == "booking":
        air = AirLoad.objects.filter(
            workspace=ws, house__in=houses, pieces__gt=0, booking__state__in=ACTIVE
        ).filter(
            Q(booking__number__iexact=value)
            | Q(booking__request_ref__iexact=value)
            | Q(booking__confirmation__iexact=value)
        )
        target |= Q(booking__iexact=value) | related(air, "house__shipment_id")
        target |= related(
            parts.filter(
                Q(booking__number__iexact=value)
                | Q(booking__carrier_ref__iexact=value)
                | Q(booking__service_ref__iexact=value)
            )
        )
    if broad or kind == "carrier":
        orders = (
            CarrierOrder.objects.filter(workspace=ws)
            .exclude(state__in=RETIRED)
            .filter(Q(tracking__iexact=value) | Q(number__iexact=value))
        )
        target |= related(orders)
    return Shipment.objects.filter(target, workspace=ws).select_related("consol").order_by("-pk")
