# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Join the existing transaction journal; do not run on page reads or previews."""

from django.db.models.signals import post_migrate

from ..facts.capture import subscribe
from .boards import LIFECYCLES
from .catalog import CORE

WATCH = {
    "RfqFile",
    "ClientQuestion",
    "QuoteRelease",
    "PlanAssignment",
    "TaskAllocation",
    "SupplierLink",
    "BillContact",
    "Payment",
    "BillLine",
    "Membership",
    "DutyRoster",
    "PortInvoice",
    "OfficeLink",
}


def project(request, operation, changes, events):
    from .sync import record

    return record(request, operation, changes, events)


def after_upgrade(sender, using, **kwargs):
    from django.db import connections

    db = connections[using]
    if using != "default" or not {"ops_dutyroster", "ops_dutyspan", "ops_dutyoffer"}.issubset(
        db.introspection.table_names()
    ):
        return
    from .sync import provision

    provision()


def install(app):
    sources = set(CORE) | {k for k, (a, _) in LIFECYCLES.items() if a} | WATCH
    subscribe({app.get_model(k) for k in sources}, project)
    post_migrate.connect(
        after_upgrade, sender=app, dispatch_uid="portfold.provision_responsibilities"
    )
