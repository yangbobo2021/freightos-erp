# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Work whose identity is a live condition on an existing business record."""

from django.db.models import Q

from ..foundation.roles import FINANCE
from .catalog import catalogue, model
from .sources import Work


def settlement_changes(ws, ids, before):
    # The latest collector mandate replaces its predecessor, not the owners
    # of every invoice or charge on the account.
    if renewed := ids.get("collectionaction"):
        actions = model("collectionaction").objects.filter(workspace=ws)
        groups = actions.filter(pk__in=renewed).values_list("party", "currency").distinct()
        for party, currency in groups:
            renewed.update(
                actions.filter(party=party, currency=currency).values_list("pk", flat=True)
            )

    jobs = set(ids.get("shipment", ()))
    for resource in ("feebasis", "charge"):
        if changed := ids.get(resource):
            jobs.update(
                model(resource)
                .objects.filter(workspace=ws, pk__in=changed)
                .values_list("shipment_id", flat=True)
            )
            jobs.update(x.shipment_id for x in before.get(resource, {}).values() if x)
    # An explanation can refer to an invoiced line on another job. Reconcile
    # both sides of the reference if the linked evidence is no longer valid.
    if any(ids.get(k) for k in ("freightbill", "charge", "billline", "shipment")):
        related = (
            Q(anchor__bill_id__in=ids.get("freightbill", ()))
            | Q(anchor__charge_id__in=ids.get("charge", ()))
            | Q(anchor_id__in=ids.get("billline", ()))
            | Q(anchor__charge__shipment_id__in=ids.get("shipment", ()))
        )
        jobs.update(
            model("feebasis")
            .objects.filter(related, workspace=ws, state="approved")
            .values_list("shipment_id", flat=True)
        )
    jobs.discard(None)
    ids["fees"].update(jobs)


def delivery_fees(ws, ids):
    from ..billing.feecheck import actionable, assess
    from ..metrics.query import chunks
    from ..models import Shipment, Stage

    jobs = Shipment.objects.filter(workspace=ws, stage__in=(Stage.DELIVERED, *Stage.concluded()))
    if ids is not None:
        jobs = jobs.filter(pk__in=ids)
    for batch in chunks(jobs.defer("notes", "directory").order_by("pk").iterator()):
        checks = assess(ws, batch)
        for job in batch:
            if actionable(job, checks[job.pk]):
                yield Work(
                    "fees",
                    job.pk,
                    job.number,
                    "fee_gap",
                    catalogue()["fees"].path.format(pk=job.pk),
                    job.version,
                    FINANCE,
                    None,
                    None,
                    job.pk,
                    job.number,
                )
