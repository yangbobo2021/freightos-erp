# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Retain receiving links for prior warehouse transfers and propagate live notices."""

from django.db import migrations
from django.db.models import F


def link_existing(apps, schema_editor):
    receipts = apps.get_model("ops", "GoodsReceipt")
    stock = apps.get_model("ops", "StockLot")
    links = apps.get_model("ops", "LotLink")
    held = apps.get_model("ops", "RestrictedLot")
    for receipt in (
        receipts.objects.filter(line__transfer_item__isnull=False)
        .select_related("line__transfer_item__position", "line__transfer_item__transfer", "lot")
        .order_by("lot_id")
        .iterator(chunk_size=200)
    ):
        item = receipt.line.transfer_item
        origin = item.position.lot_id
        links.objects.create(
            workspace_id=receipt.workspace_id,
            origin_id=origin,
            result_id=receipt.lot_id,
            source="stock-transfers",
            related=item.transfer_id,
            reference=item.transfer.number,
        )
        for parent in held.objects.filter(lot_id=origin, restriction__state="active"):
            _, created = held.objects.get_or_create(
                workspace_id=receipt.workspace_id,
                restriction_id=parent.restriction_id,
                lot_id=receipt.lot_id,
                defaults={"quantity": receipt.lot.on_hand},
            )
            if created and receipt.lot.on_hand:
                stock.objects.filter(pk=receipt.lot_id).update(
                    state="hold", version=F("version") + 1, reason=parent.restriction.reference
                )


class Migration(migrations.Migration):
    dependencies = [("ops", "0060_kit_provenance")]
    operations = [migrations.RunPython(link_existing)]
