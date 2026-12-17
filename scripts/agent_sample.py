# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Disposable synthetic business data and independent before/after checks for GLM journeys."""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .check_glm import PROVIDER, ROOT, CheckFailed


def isolated_db(connection, sandbox):
    """Also check the actual database in use before any setup write."""
    parent = Path(sandbox.name).resolve()
    target = parent / "synthetic.sqlite3"
    if not (
        connection.vendor == "sqlite"
        and parent.parent == (ROOT / ".local").resolve()
        and parent.name.startswith("agent-training-")
        and not target.is_symlink()
        and Path(connection.settings_dict["NAME"]).resolve() == target
        and (not target.exists() or target.stat().st_nlink == 1)
    ):
        raise CheckFailed("A fresh temporary training database is required.")
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA database_list")
        actual = [row[2] for row in cursor.fetchall() if row[1] == "main"]
    if actual != [str(target)]:
        raise CheckFailed("The database connection is outside the temporary directory.")


def populate(operator, office, sandbox, *, live=False, ownership=False):
    from django.db import connection
    from django.utils import timezone
    from rest_framework.test import APIClient

    isolated_db(connection, sandbox)
    if not office.training or office.extensions or office.retained_extensions:
        raise CheckFailed("The sample is restricted to forwarding-only training.")
    client = APIClient()
    client.force_login(operator)
    today = timezone.localdate()

    def post(path, data, row=None, status=200):
        headers = {
            "HTTP_X_WORKSPACE": str(office.pk),
            "HTTP_X_PORTFOLD_PROVIDER": PROVIDER,
            "HTTP_IDEMPOTENCY_KEY": str(uuid4()),
        }
        if row:
            headers["HTTP_IF_MATCH"] = str(row["version"])
        reply = client.post("/api/" + path + "/", data, format="json", **headers)
        if reply.status_code != status:
            raise CheckFailed(f"Synthetic fixture {path} HTTP {reply.status_code}")
        return reply.json()

    def create(path, **kw):
        return post(path, kw, status=201)

    if live:
        post("team", {"action": "ai", "active": True, "provider": PROVIDER})
    buyer = create("customers", name="星桥样品贸易（虚构）", email="client@training.example")
    mail = create(
        "inbox",
        sender="client@training.example",
        subject="展示样品 · 空运出口 PVG - FRA",
        body="普货 1 x LOOSE\n品名：展示样品\n毛重：100 kg",
    )
    cargo = dict(
        mail["fields"],
        ready_on=str(today + timedelta(days=1)),
        deliver_by=str(today + timedelta(days=5)),
    )
    post(f"inbox/{mail['id']}/review", dict(customer=buyer["id"], fields=cargo), mail)
    create(
        "rates",
        mode="air",
        direction="export",
        origin="CNPVG",
        destination="DEFRA",
        category="general",
        equipment="LOOSE",
        currency="USD",
        basis="chargeable",
        carrier="Sample Air",
        valid_from=str(today),
        valid_until=str(today + timedelta(days=21)),
        buy="2.30",
        sell="4.20",
        transit_days=3,
    )

    def operate(cmd, **data):
        url = f"rfqs/{mail['id']}"
        row = client.get(f"/api/{url}/", HTTP_X_WORKSPACE=str(office.pk)).json()
        return post(url + "/" + cmd, dict(basis=row["basis"], **data), row)

    for name, cost, extra, days in [
        ("蓝帆样品航运", "550.00", "12.50", 4),
        ("蒲公英航空", "600.00", "27.60", 2),
    ]:
        bid = operate(
            "source",
            supplier=name,
            service="机场到机场",
            due_at=(timezone.now() + timedelta(hours=3)).isoformat(),
            channel="email",
            evidence="Synthetic request",
        )["bid"]
        operate(
            "bid",
            bid=bid,
            status="priced",
            evidence="Synthetic supplier response",
            terms=dict(
                currency="USD",
                carrier="Fictional",
                rate_basis="job",
                buy=cost,
                extras=[dict(item="Handling", basis="job", buy=extra)],
                valid_until=str(today + timedelta(days=12)),
                transit_days=days,
            ),
        )

    job = create(
        "shipments",
        customer=buyer["id"],
        origin="CNSHA",
        destination="DEHAM",
        equipment="20GP",
        quantity=1,
    )
    allocations = []
    for name, total, applied in [("送货", "85.08", "35.08"), ("检验", "70.01", "70.01")]:
        row = create(
            "charges",
            shipment=job["id"],
            direction="AR",
            party=buyer["name"],
            item=name,
            currency="USD",
            amount=total,
        )
        bill = post(
            f"charges/{row['id']}/invoice",
            dict(invoice=row["number"] + "-B", due_on=str(today)),
            row,
        )
        allocations.append(dict(charge=row["id"], version=bill["version"], amount=applied))
    bank = create(
        "remittances",
        items=allocations,
        amount="105.09",
        paid_on=str(today),
        reference="SYNTHETIC-RECEIPT",
    )
    from ops.models import Membership, Task

    task = Task.objects.create(
        workspace=office,
        owner=Membership.objects.get(user=operator, workspace=office),
        title="核对出口运单与托运要求",
        due_on=today,
        number="T9715602",
    )
    duties = {}
    if ownership:
        create(
            "inbox",
            sender="buyer@training.example",
            subject="海运进口 待补件",
            body="CIF，需要核对箱量。",
        )
        new = create(
            "inbox",
            sender="buyer@training.example",
            subject="空运出口 PVG - FRA 补充批次",
            body="普货 1 x LOOSE\n品名：虚构量具样品\n毛重：80 kg",
        )
        post(f"inbox/{new['id']}/review", dict(customer=buyer["id"], fields=new["fields"]), new)

        def detail(record):
            return client.get(f"/api/rfqs/{record['id']}/", HTTP_X_WORKSPACE=str(office.pk)).json()

        if not detail(mail)["owner"]:
            operate("assign", owner=task.owner_id, evidence="I accept the reviewed sample enquiry")
        desk = client.get("/api/rfqs/", HTTP_X_WORKSPACE=str(office.pk)).json()
        if desk["count"] != 3 or [r["id"] for r in desk["results"] if r["stage"] == "source"] != [
            new["id"]
        ]:
            raise CheckFailed("The synthetic desk must have exactly one source-stage row in three.")
        for record, capacity in [(mail, "handle"), (new, "dispatch")]:
            item = detail(record)
            info = item["responsibility"]
            if (
                info["capacity"] != capacity
                or info["member"] != task.owner_id
                or not info["id"]
                or not info["name"]
                or not info["due"]
                or (capacity == "dispatch" and (item["owner"] or not info["dispatch_by"]))
            ):
                raise CheckFailed("Synthetic duty does not match the expected handoff state.")
            duties[capacity] = dict(
                id=record["id"],
                number=item["number"],
                name=info["name"],
                member=info["member"],
                span=info["id"],
                stage=item["stage"],
                capacity=capacity,
            )
    return dict(
        duties=duties,
        rfq=dict(id=mail["id"], number=mail["number"]),
        bank=dict(id=bank["id"], number=bank["number"]),
        today=str(today),
        deliver_by=cargo["deliver_by"],
        task=task.title,
    )


def snapshot(sandbox):
    """Watch the underlying business tables, independently of rendered response flags."""
    from django.db import connection

    from ops.air.models import AirBooking, AirFile
    from ops.billing.models import AccountEntry, FreightBill
    from ops.models import (
        Attachment,
        Charge,
        Consol,
        Customer,
        Document,
        Enquiry,
        EnquiryReply,
        Leg,
        Payment,
        Quote,
        Rate,
        Remittance,
        Shipment,
        Task,
    )
    from ops.ownership.models import DutyOffer, DutyRoster, DutySpan
    from ops.rfq.models import BidSelection, RfqEvent, RfqFile, SupplierBid
    from ops.sales.models import QuoteContact, QuoteRelease
    from ops.sea.models import Booking

    isolated_db(connection, sandbox)
    result = {}
    with connection.cursor() as db:
        for model in (
            DutyRoster,
            DutyOffer,
            DutySpan,
            Customer,
            Enquiry,
            Attachment,
            EnquiryReply,
            RfqFile,
            RfqEvent,
            Rate,
            SupplierBid,
            BidSelection,
            Quote,
            QuoteContact,
            QuoteRelease,
            Shipment,
            Consol,
            AirBooking,
            AirFile,
            Booking,
            Leg,
            Document,
            Task,
            Remittance,
            Payment,
            Charge,
            FreightBill,
            AccountEntry,
        ):
            table = model._meta.db_table
            db.execute("SELECT * FROM " + connection.ops.quote_name(table) + " ORDER BY 1")
            records = db.fetchall()
            result[table] = dict(
                rows=len(records), sha256=sha256(repr(records).encode("utf-8")).hexdigest()
            )
    return result
