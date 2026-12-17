# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Optional, isolated training records. All parties and references are fictional."""

import hashlib
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .access import record_event
from .billing import account
from .extraction import MAIL_KEYS, extract
from .files import read_file
from .models import (
    Charge,
    Consol,
    Container,
    Customer,
    Document,
    Enquiry,
    Milestone,
    Payment,
    Quote,
    Rate,
    Remittance,
    Rule,
    Shipment,
    Stage,
    Task,
)
from .transport import STEPS

CUSTOMERS = [
    ("澜木家居", "林渝", "Oak dining furniture"),
    ("旭冉精密科技", "沈遥", "Machine components"),
    ("远枝纺织", "周霖", "Cotton fabric"),
    ("云岛户外用品", "顾溪", "Camping chairs"),
    ("东汐电器", "柳予", "LED desk lamps"),
    ("岭川汽配", "许霁", "Car mirrors"),
    ("熙港贸易", "俞思", "Storage baskets"),
    ("辰序新材料", "杜皓", "Plastic sheets"),
]
LANES = [
    ("CNSHA", "NLRTM", "LUMEN", "LUMEN HORIZON", 31),
    ("CNNGB", "USLAX", "MARIS", "MARIS PACIFIC", 16),
    ("CNYTN", "DEHAM", "NORTHLINE", "NORTH WILLOW", 34),
    ("CNSHA", "SGSIN", "SKY TIDE", "TIDAL MOON", 7),
    ("CNTAO", "AUSYD", "OCEANIC", "OCEANIC STAR", 21),
    ("CNSHA", "USLGB", "MARIS", "MARIS ATLAS", 15),
    ("CNYTN", "AEJEA", "LUMEN", "SILVER BAY", 19),
    ("CNNGB", "GBFXT", "NORTHLINE", "NORTH SKYE", 33),
    ("CNXMN", "JPTYO", "SKY TIDE", "TIDE RIVER", 5),
    ("CNSHA", "BRSSZ", "OCEANIC", "PACIFIC GARDEN", 38),
    ("CNSHA", "ZADUR", "NORTHLINE", "NORTH ROSE", 25),
    ("CNSHA", "DEHAM", "MARIS", "MARIS EUROPA", 35),
]


@transaction.atomic
def populate(space, user):
    if not space.training or space.shipment_set.exists():
        raise ValidationError("Training records require an empty training workspace")
    member = space.membership_set.get(user=user)
    request = SimpleNamespace(user=user, workspace=space, member=member)
    now = timezone.now()
    today = timezone.localdate()

    def day(offset):
        return today + timedelta(days=offset)

    def stamp(obj, days):
        dt = now - timedelta(days=days)
        type(obj).objects.filter(pk=obj.pk).update(created_at=dt, updated_at=dt)
        return obj

    def number(prefix, index):
        return f"{prefix}{today:%y}{80000 + index}"

    customers = [
        Customer.objects.create(
            workspace=space,
            number=number("C", i),
            name=name,
            contact=contact,
            email=f"team{i}@example.org",
            terms_days=30,
            notes="培训资料 · Fictional company",
        )
        for i, (name, contact, _) in enumerate(CUSTOMERS)
    ]
    rates = []
    for i, (origin, dest, carrier, vessel, days) in enumerate(LANES):
        for j, equip in enumerate(["40HQ", "20GP"]):
            buy = Decimal(1100 + days * 38 + i * 5 - j * 360)
            rates.append(
                Rate.objects.create(
                    workspace=space,
                    number=number("R", i * 2 + j),
                    equipment=equip,
                    origin=origin,
                    destination=dest,
                    carrier=carrier,
                    buy=buy,
                    sell=buy + 380,
                    transit_days=days,
                    currency="USD",
                    valid_from=day(-30),
                    valid_until=day(28),
                )
            )
    Rate.objects.create(
        workspace=space,
        number=number("R", 90),
        equipment="40HQ",
        origin="CNSHA",
        destination="DEHAM",
        carrier="LUMEN",
        buy=2090,
        sell=2560,
        transit_days=38,
        currency="USD",
        valid_from=day(-7),
        valid_until=day(21),
    )
    for i, (airline, cost, days) in enumerate(
        [("Meridian Air", "2.20", 4), ("Lumen Cargo", "2.70", 2), ("Orbit Freight", "3.50", 1)]
    ):
        Rate.objects.create(
            workspace=space,
            number=number("R", 91 + i),
            equipment="LOOSE",
            category="electronics",
            mode="air",
            direction="export",
            origin="CNPVG",
            destination="DEFRA",
            carrier=airline,
            basis="chargeable",
            increment=Decimal("0.5"),
            divisor=6000,
            buy=Decimal(cost),
            sell=Decimal(cost) + Decimal("0.65"),
            transit_days=days,
            currency="USD",
            valid_from=day(-8),
            valid_until=day(45),
            notes="培训资料 · Illustrative rate",
        )
    stages = [
        1,
        4,
        2,
        0,
        4,
        3,
        5,
        4,
        6,
        4,
        4,
        4,
        4,
        4,
        1,
        2,
        3,
        5,
        4,
        4,
        1,
        4,
        4,
        4,
        6,
        4,
        4,
        4,
        4,
        2,
        3,
        4,
        4,
        1,
    ]
    jobs = []
    for i, step in enumerate(stages):
        cust = customers[i % len(customers)]
        origin, dest, carrier, vessel, days = LANES[i % len(LANES)]
        departure = (
            (2 + i % 4 if step <= 2 else 0) if step < 4 else -max(1, min(days - 1, 2 + i % 19))
        )
        if step >= 5:
            departure = -days - 4
        if i == 1:
            departure = -days - 1
        booking = f"BK{660033 + i}"
        hbl = f"PFH{508100 + i}"
        index = len(stages) - i
        age = max(6 - departure, 2 + i % 5) if step else 2 + i % 5
        group = None
        if step:
            group = stamp(
                Consol.objects.create(
                    workspace=space,
                    number=number("M", index),
                    origin=origin,
                    destination=dest,
                    carrier=carrier,
                    vessel=vessel,
                    voyage=f"0{40 + i}W",
                    mbl=f"PFML{705600 + i}",
                    etd=day(departure),
                    eta=day(departure + days),
                    cutoff=day(departure - 2),
                ),
                age,
            )
        qty = 1 + (i * 7) % 4
        units = 1280 + i * 10
        job = stamp(
            Shipment.objects.create(
                workspace=space,
                number=number("S", index),
                customer=cust,
                customer_name=cust.name,
                owner=member,
                stage=STEPS[step],
                origin=origin,
                destination=dest,
                consol=group,
                booking=booking if group else "",
                shipper=cust.name,
                consignee=f"Elm Trading {i + 1}",
                hbl=hbl if group else "",
                equipment="40HQ",
                quantity=qty,
                packages=units,
                weight=12600 + 120 * i,
                volume=44 + i,
                incoterm="FOB",
                goods=CUSTOMERS[i % len(CUSTOMERS)][2],
                ready_on=day(departure - 3),
            ),
            age,
        )
        Shipment.objects.filter(pk=job.pk).update(updated_at=now - timedelta(hours=i + 1))
        jobs.append(job)
        record_event(request, job, "create")
        for seq in range(1, step + 1):
            shift = [0, -5, -3, -1, 0, days, days + 2][seq]
            Milestone.objects.create(
                workspace=space,
                shipment=job,
                stage=STEPS[seq],
                actor=member,
                occurred_on=day(min(0, departure + shift)),
                evidence=f"TRN-{i}-{seq}",
            )
        if step >= 2:
            for k in range(qty):
                Container.objects.create(
                    workspace=space,
                    shipment=job,
                    code=f"PFDU{2000000 + i * 10 + k}",
                    seal=f"SL-{40040 + i * 10 + k}",
                    returned=step == 6,
                )
        for side in ("AR", "AP"):
            settled = step >= 5 and i != 6
            billed = step >= 4
            charge = stamp(
                Charge.objects.create(
                    workspace=space,
                    number=number(side, index),
                    direction=side,
                    shipment=job,
                    party=cust.name if side == "AR" else carrier,
                    item="Ocean freight",
                    currency="USD",
                    amount=(rates[2 * (i % len(LANES))].buy + (275 + i * 7 if side == "AR" else 0))
                    * qty,
                    state="paid" if settled else "invoiced" if billed else "estimated",
                    invoice=f"IN-{side}-{i}" if billed else "",
                    due_on=day(-2 if i == 6 else 7 + i) if billed else None,
                ),
                age,
            )
            if billed:
                account.invoice(request, charge, min(day(-age), charge.due_on))
            if settled:
                link = Remittance.objects.create(
                    workspace=space,
                    number=number("TX", 2 * index + (side == "AP")),
                    party=charge.party,
                    direction=side,
                    currency=charge.currency,
                    paid_on=day(-1),
                    amount=charge.amount,
                    reference=f"TR-{side}-{i}",
                    actor=member,
                )
                payment = Payment.objects.create(
                    workspace=space,
                    remittance=link,
                    charge=charge,
                    actor=member,
                    amount=charge.amount,
                    reference=f"TR-{side}-{i}",
                    paid_on=day(-1),
                )
                account.payment(request, payment)
        if i in (0, 1, 2, 3, 5, 7):
            for kind in ["packing", "hbl"]:
                n = units - 72 if i == 2 and kind == "hbl" else units
                text = f"Shipper: {cust.name}\nConsignee: {job.consignee}\nPackages: {n}\nGross weight: {job.weight} kg\nVolume: {job.volume} cbm"
                file = read_file(f"{job.number}-{kind}.txt", text.encode())
                Document.objects.create(
                    workspace=space,
                    shipment=job,
                    kind=kind,
                    fields=extract(text),
                    reviewed_by=member if i in (1, 5) else None,
                    number=number("D", i * 2 + (kind == "hbl")),
                    **file,
                )

    for i, title in enumerate(
        [
            "核对装箱单件数",
            "确认船公司放舱回执",
            "跟进收货人到港安排",
            "补录报关放行凭证",
            "确认目的港代理费用",
            "核对预配舱单",
            "确认拖车提柜时间",
            "核对客户付款凭证",
            "安排签收回访",
        ]
    ):
        Task.objects.create(
            workspace=space,
            number=number("T", i),
            shipment=jobs[(i + 2) % len(jobs)],
            owner=member,
            due_on=day(i // 2 - 1),
            title=title,
            priority="high" if i < 2 else "normal",
        )
    for i in range(4):
        cust = customers[i]
        rate = rates[2 * i]
        Quote.objects.create(
            workspace=space,
            number=number("Q", i),
            customer=cust,
            customer_snapshot={
                "name": cust.name,
                "email": cust.email,
                "contact": cust.contact,
                "terms_days": 30,
            },
            origin=rate.origin,
            destination=rate.destination,
            carrier=rate.carrier,
            quantity=2,
            equipment="40HQ",
            rate=rate,
            currency="USD",
            buy=rate.buy,
            sell=rate.sell,
            valid_until=day(12),
            goods=CUSTOMERS[i][2],
        )
    for i, route in enumerate(["上海 → 汉堡", "宁波 → 洛杉矶", "盐田 → 杰贝阿里"]):
        sender = customers[i].email
        body = f"您好，\n\n请协助安排 {route} 的海运出口，普货 {i + 2} × 40HQ 。\n品名：{CUSTOMERS[i][2]}\n货好时间：{day(8 + i)}\n贸易条款：FOB\n\n烦请提供可用船期和报价，谢谢。\n{customers[i].contact}"
        subject = f"海运询价 | {route} · {i + 2}×40HQ"
        if i == 2:
            subject = "空运出口询价 | PVG → FRA · 电子产品"
            body = f"您好，上海至法兰克福的空运出口，请比较时效和成本。\nPVG → FRA，电子产品，1 × LOOSE\n品名：工业显示模块\n毛重：180 kg，体积：1.501 CBM，件数：12\n货好日期：{day(1)}。最迟 {day(4)} 到。\n请提供方案，谢谢。"
        from .rfq.routing import register

        enquiry = Enquiry.objects.create(
            workspace=space,
            number=number("E", 3 - i),
            subject=subject,
            sender=sender,
            customer=customers[i],
            body=body,
            fields=extract(body, MAIL_KEYS),
            source_hash=hashlib.sha256(body.encode()).hexdigest(),
        )
        register(enquiry)
    Rule.objects.create(
        workspace=space, title="确认提柜时间与装箱计划", stage=Stage.BOOKED, offset_days=1
    )
    Rule.objects.create(
        workspace=space, title="通知客户开船与预计到港时间", stage=Stage.DEPARTED, offset_days=0
    )
    count = len(jobs)
    if settings.SANDBOX:
        from .training_air import comparison

        count += comparison(space, member)
    # First-run setup and the bootstrap command execute outside the staff API.
    from .ownership.sync import bootstrap

    bootstrap(space.pk, force=True)
    record_event(request, space, "training", shipments=count)
