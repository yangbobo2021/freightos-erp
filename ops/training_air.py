# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Fictional comparison records for newly created training offices on loopback only."""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .access import next_number, record_event
from .billing import service
from .facts.capture import recording
from .models import Charge, Customer, Membership, Role, Shipment


def source(space, title, role):
    # Inert historical identities. No human account is marked as reviewing sample bills.
    user = User.objects.create_user(
        username="practice-" + uuid4().hex,
        first_name="培训 · " + title,
        is_active=False,
    )
    return SimpleNamespace(
        user=user,
        workspace=space,
        member=Membership.objects.create(workspace=space, user=user, role=role, active=False),
        method="TRAINING",
        path="air-ddp",
        data={},
    )


@transaction.atomic
def comparison(space, owner):
    if (
        not settings.SANDBOX
        or not space.training
        or owner.workspace_id != space.pk
        or space.shipment_set.filter(reference__startswith="LAB-").exists()
    ):
        raise ValidationError("Comparison cases require a new sandbox training workspace.")
    preparer = source(space, "虚构制单员", Role.FINANCE)
    reviewer = source(space, "虚构复核员", Role.ACCOUNTANT)
    day = timezone.localdate()
    with recording() as evidence:
        evidence.reason = "隔离试用 · 虚构单票及费用"
        customer = Customer.objects.create(
            workspace=space,
            number=next_number(space, "C"),
            name="镜海设备 · 培训",
            terms_days=75,
            notes="培训资料 · Fictional company",
        )
        record_event(preparer, customer, "create")

        def shipment(ref, origin="CNPVG", destination="USLAX", *, mode="air", direction="export"):
            job = Shipment.objects.create(
                workspace=space,
                number=next_number(space, "S"),
                reference="LAB-" + ref,
                origin=origin,
                destination=destination,
                mode=mode,
                direction=direction,
                customer=customer,
                customer_name=customer.name,
                owner=owner,
                incoterm="DDP" if direction == "export" else "FCA",
                goods="展示设备 · 培训",
                equipment="LOOSE" if mode == "air" else "20GP",
                quantity=1,
                packages=12,
                weight=Decimal("410.5"),
                volume=Decimal("1.6"),
                ready_on=day,
            )
            record_event(preparer, job, "create")
            return job

        shipment("FRA", "DEFRA", "CNPVG", direction="import")
        shipment("HAM", "DEHAM", "CNSHA", mode="ocean", direction="import")
        bills = []
        for ref, estimate, cost, classified in (
            ("A", 700, 980, True),
            ("B", 700, 950, True),
            ("C", 800, 960, True),
            ("D", 700, 960, False),
        ):
            job = shipment(ref)
            for side in ("AR", "AP"):
                expense = side == "AP"
                fee = Charge.objects.create(
                    workspace=space,
                    number=next_number(space, side),
                    shipment=job,
                    direction=side,
                    item="末端服务" if expense else "国际运费",
                    party="泊林联运 · 培训" if expense else customer.name,
                    cost_stage=("destination" if classified else "unclassified")
                    if expense
                    else "carriage",
                    amount=estimate if expense else 1030,
                    currency="USD",
                )
                record_event(preparer, fee, "create")
                bills.append(
                    service.draft(
                        preparer,
                        payload={
                            "issue_on": day.isoformat(),
                            "due_on": (day + timedelta(days=30 if expense else 75)).isoformat(),
                            "reference": f"LAB-{side}-{ref}",
                            "submit": True,
                            "evidence": "虚构训练账单 · " + job.reference,
                            "memo": "培训样本 · Fictional invoice",
                            "lines": [
                                {
                                    "charge": fee.pk,
                                    "version": fee.version,
                                    "amount": cost + 10 if expense else 1030,
                                    "tax": 10 if expense else 30,
                                    "reason": "附加作业超出原预估 · 培训" if expense else "",
                                }
                            ],
                        },
                    )
                )
        evidence.finish(preparer)
    for bill in bills:
        with recording() as evidence:
            evidence.reason = "隔离试用 · 模拟复核 " + bill.reference
            service.review(reviewer, bill)
            evidence.finish(reviewer)
    return 6
