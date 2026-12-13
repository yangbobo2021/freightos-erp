# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Retrieve prior confirmed handovers for this client, without inferring a legal requirement."""

from collections import Counter

from django.utils import timezone

from ..access import Conflict
from ..boards.base import group, label, note, option, suggestions
from ..boards.forms import Lookup
from ..boards.freight import canonical_digest, ensure, lane
from ..directory.references import party
from ..dossiers.models import Dossier
from ..models import Customer, Stage
from ..movement import Direction, reached
from ..planning import seal, unseal
from ..records import ensure_open
from . import service
from .guards import SIDE, active, gate
from .models import BrokerCase

PURPOSE = "broker-appointment"


def eligible(q, req, r):
    return q.filter(active=True, relations__icontains='"broker"')


AGENCY = Lookup(
    Customer,
    ("name", "local_name", "number", "registration", "country"),
    lambda c: f"{c.name} · {c.number} · {c.country}",
    eligible,
)
PACKS = Lookup(
    Dossier,
    ("number", "recipient", "shipment__number"),
    lambda p: f"{p.number} · {p.recipient} · {p.shipment.number}",
    lambda q, req, r: (
        q.filter(direction="out", purpose="customs", broker_bundle__isnull=True)
        .exclude(state="void")
        .select_related("shipment")
    ),
)


def possible(j, side, country):
    end = Stage.DEPARTED if side == "export" else Stage.DELIVERED
    return not reached(j, end) and not active(j).filter(side=side, country=country).exists()


def prior(j, side, country):
    rows = list(
        BrokerCase.objects.filter(
            workspace_id=j.workspace_id,
            state="released",
            shipment__customer_id=j.customer_id,
            side=side,
            country=country,
            shipment__mode=j.mode,
            broker__active=True,
            broker__relations__icontains='"broker"',
        )
        .exclude(shipment=j)
        .select_related("broker")
        .order_by("-last_at", "-pk")[:30]
    )
    best = Counter(x.broker_id for x in rows).most_common(1)
    pick = None
    if best and best[0][1] > len(rows) / 2:
        pick = next(x.broker for x in rows if x.broker_id == best[0][0])
    signature = canonical_digest(
        j.pk,
        j.version,
        j.customer_id,
        side,
        country,
        gate(j, side),
        [(x.pk, x.version, x.broker_id, x.broker.version) for x in rows],
    )
    return pick, (best[0][1] if pick else 0), len(rows), signature


def propose(board, d):
    j = d["shipment"]
    main = "import" if j.direction == Direction.IMPORT else "export"
    choices = []
    for side in [main, "export" if main == "import" else "import"]:
        country = d["jurisdiction"] or (j.origin if side == "export" else j.destination)[:2]
        if not possible(j, side, country):
            continue
        pick, n, total, sig = prior(j, side, country)
        facts = [
            ("委托人|Customer", j.customer_name),
            ("全程|Route", lane(j)),
            ("国家或地区|Country or region", country),
            ("已核实委托样本|Verified history", total),
            ("建议合作方|Suggested broker", pick.name if pick else label("请指定|Select manually")),
        ]
        if pick:
            facts.append(("使用频次|Previous share", f"{n} / {total}"))
        choices.append(
            option(
                SIDE[side],
                "同一客户、方向和方式在本地区的近 30 笔放行记录中，过半委托给同一报关行。|This broker handled a majority of up to 30 recent verified cases for the same client, side, mode and country."
                if pick
                else "没有多数合作方，请按书面授权指定。|No majority broker. Check the written appointment.",
                dict(
                    snapshot=seal(board, None, PURPOSE, [side, country, sig]),
                    shipment=j.pk,
                    broker=pick.pk if pick else None,
                ),
                [group("单票和交接依据|Job and selection evidence", facts)],
                country,
            )
        )
    return suggestions(
        "new",
        choices,
        "起讫地仅供建议。请核实实际委托环节、关区和报关行授权。|Check the actual side, jurisdiction and authority of the appointed broker.",
        []
        if choices
        else [
            note(
                "本票已安排或已完成对应交接。|Matching work has been assigned or completed.", "info"
            )
        ],
    )


def create(board, d):
    j = d["shipment"]
    ensure_open(j)
    side, country, signature = unseal(board, None, PURPOSE, d["snapshot"])
    if not possible(j, side, country) or signature != prior(j, side, country)[3]:
        raise Conflict("委托依据已变化，请重新核对。")
    agency = d["broker"]
    ensure("broker" in agency.relations and agency.active, "请选择在用的报关行。")
    at = d["appointed"]
    ensure(
        at <= timezone.now() and timezone.localdate(at) <= d["due"], "请核实委托时刻和交单期限。"
    )
    profile = party(agency)
    identity = {
        k: profile[k]
        for k in (
            "id",
            "number",
            "version",
            "name",
            "country",
            "registration",
            "contact",
            "email",
            "phone",
        )
    }
    c = board.add(
        BrokerCase,
        "BC",
        shipment=j,
        broker=agency,
        identity=identity,
        side=side,
        country=country,
        gate=gate(j, side),
        last_at=at,
        author=board.req.member,
        **{k: d[k] for k in ("office", "appointed", "authorization", "instructions", "due")},
    )
    p = service.batch(board.req, c, at, d["authorization"], d["medium"], d["dossier"])
    service.event(
        board.req,
        c,
        "appoint",
        "collect",
        at,
        c.authorization,
        facts=dict(pack=p.number, side=c.side, country=c.country),
    )
    return c
