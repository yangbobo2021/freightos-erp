# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A late retry must not take space from a replacement shipment or booking."""

from decimal import Decimal
from uuid import uuid4

from ops.air.models import AirBooking, Hop
from ops.contracts.models import Draw
from ops.models import Charge, Shipment

from .air import AirCase
from .contracts import ContractCase


class ContractHistory(ContractCase):
    def test_two_approved_prices_compete_for_the_last_weight_band(self):
        pool = self.pool(
            mode="air",
            equipment="LOOSE",
            origin="CNPVG",
            carrier="Pine Air",
            measure="chargeable",
            increment="0.5",
            divisor=6000,
            total=500,
            segments=[
                dict(
                    mode="air",
                    calendar=self.a["id"],
                    service="PN81",
                    destination="DEFRA",
                    transit=2,
                )
            ],
        )
        quota = self.quota(pool, self.client_org, ceiling=500)
        rate = self.tariff(
            quota,
            basis="chargeable",
            increment="0.5",
            divisor=6000,
            buy=3,
            sell=4,
            breaks=[dict(threshold=300, buy=2, sell=3, higher=True)],
        )

        def approve():
            q = self.offer(rate, weight=60, volume="1.501")
            self.assertEqual(q["contract_snapshot"]["amount"], "250.5")
            self.assertEqual(
                (q["totals"]["USD"]["buy"], q["totals"]["USD"]["sell"]), ("600.00", "900.00")
            )
            path = f"quotes/{q['id']}"
            self.call("post", path + "/review", dict(decision="approved"), version=q["version"])
            return path

        first, second = approve(), approve()
        self.assertEqual(self.extra(quota)["available"], "500")

        def convert(path, key, code=201):
            return self.call(
                "post",
                path + "/accept",
                dict(evidence="Purchase order"),
                code,
                2,
                HTTP_IDEMPOTENCY_KEY=key,
            )

        key1, key2 = str(uuid4()), str(uuid4())

        def estimated(job):
            self.assertCountEqual(
                Charge.objects.filter(shipment_id=job["id"]).values_list(
                    "shipment_id", "currency", "state", "direction", "amount"
                ),
                [
                    (job["id"], "USD", "estimated", "AP", Decimal("600")),
                    (job["id"], "USD", "estimated", "AR", Decimal("900")),
                ],
            )

        old = convert(first, key1)
        estimated(old)
        first_fees = list(Charge.objects.order_by("pk").values())
        self.assertEqual(convert(first, key1), old)
        self.assertEqual(self.extra(quota)["available"], "249.5")
        self.assertIn("协议剩余不足", str(convert(second, key2, 400)))
        self.assertEqual(self.call("get", second)["state"], "approved")
        self.assertEqual(Shipment.objects.count(), 1)
        self.assertEqual(Draw.objects.count(), 1)
        self.assertEqual(Charge.objects.count(), 2)
        estimated(old)
        self.assertEqual(list(Charge.objects.order_by("pk").values()), first_fees)

        path = f"shipments/{old['id']}"
        version = self.call("get", path)["version"]
        release = str(uuid4())

        def cancel():
            return self.call(
                "post",
                path + "/advance",
                dict(evidence="Client withdrew", occurred_on=self.date(), stage="cancelled"),
                200,
                version,
                HTTP_IDEMPOTENCY_KEY=release,
            )

        cancelled = cancel()
        self.assertEqual(self.extra(quota)["available"], "500")
        new = convert(second, key2)
        estimated(new)
        self.assertNotEqual(old["id"], new["id"])
        after_retry = list(Charge.objects.order_by("pk").values())
        self.assertEqual(cancel(), cancelled)
        self.assertEqual(convert(first, key1), old)
        self.assertEqual(convert(second, key2), new)
        self.assertEqual(self.extra(pool)["remaining"], "249.5")
        self.assertEqual(self.extra(quota)["available"], "249.5")
        self.assertEqual(
            list(Draw.objects.order_by("id").values_list("shipment_id", "state", "quantity")),
            [(old["id"], "released", Decimal("250.5")), (new["id"], "held", Decimal("250.5"))],
        )
        self.assertEqual(Shipment.objects.count(), 2)
        estimated(new)
        self.assertEqual(list(Charge.objects.order_by("pk").values()), after_retry)
        self.assertEqual(Charge.objects.count(), 4)


class FlightHistory(AirCase):
    def test_cancel_and_rebook_a_confirmed_connection_then_replay_out_of_order(self):
        file = self.setup_file(2)
        first = self.flight("PN501", "PVG", "DOH", 4, 12)
        last = self.flight("PN502", "DOH", "FRA", 16, 25)

        def check_both(expected):
            for flight in (first, last):
                left = self.extra(flight)["remaining"]
                self.assertEqual(
                    (left["pieces"], Decimal(left["weight"]), Decimal(left["volume"])), expected
                )

        data = self.book_data([first, last], "Hold A")
        args = dict(version=self.view(file)["version"], HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        held = self.act(file, "request", data, **args)
        self.act(held, "accept", dict(evidence="Carrier OK"))
        self.assertEqual(self.act(file, "request", data, **args), held)
        check_both((0, 0, 0))
        cancel_args = dict(version=self.view(held)["version"], HTTP_IDEMPOTENCY_KEY=str(uuid4()))

        def cancel():
            return self.act(held, "cancel", dict(evidence="Carrier cancellation A"), **cancel_args)

        receipt = cancel()
        check_both((24, 240, Decimal("2.400")))
        self.assertFalse(Hop.objects.filter(active=True).exists())
        replacement = self.book([first, last], "Hold B")
        self.act(replacement, "accept", dict(evidence="Carrier reconfirmed"))
        self.assertEqual(cancel(), receipt)
        self.assertEqual(self.act(file, "request", data, **args), held)
        check_both((0, 0, 0))
        self.assertEqual(
            list(AirBooking.objects.order_by("id").values_list("id", "state")),
            [(held["id"], "cancelled"), (replacement["id"], "confirmed")],
        )
        for booking, active in ((held, False), (replacement, True)):
            self.assertEqual(
                list(
                    Hop.objects.filter(booking_id=booking["id"])
                    .order_by("id")
                    .values_list("flight_id", "active")
                ),
                [(first["id"], active), (last["id"], active)],
            )

        common = [
            self.flight("PN503", "PVG", "DOH", 4, 12, pieces=48, weight=480, volume="4.8"),
            self.flight("PN504", "DOH", "FRA", 16, 25, pieces=48, weight=480, volume="4.8"),
        ]

        def balance(expected):
            for flight in common:
                left = self.extra(flight)["remaining"]
                self.assertEqual(
                    (left["pieces"], Decimal(left["weight"]), Decimal(left["volume"])), expected
                )

        self.setup_file()
        keeper = self.book(common, "Hold C")
        self.act(keeper, "accept", dict(evidence="Keep C"))
        balance((36, 360, Decimal("3.6")))
        self.setup_file(2)
        released = self.book(common, "Hold D")
        self.act(released, "accept", dict(evidence="Confirmed D"))
        balance((12, 120, Decimal("1.2")))
        key = dict(version=self.view(released)["version"], HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        evidence = dict(evidence="Only D cancelled")
        for attempt in range(2):
            result = self.act(released, "cancel", evidence, **key)
            if attempt == 0:
                first_receipt = result
            else:
                self.assertEqual(result, first_receipt)
            balance((36, 360, Decimal("3.6")))
            for booking, state in [(keeper, "confirmed"), (released, "cancelled")]:
                self.assertEqual(AirBooking.objects.get(pk=booking["id"]).state, state)
                self.assertCountEqual(
                    list(
                        Hop.objects.filter(booking_id=booking["id"]).values_list(
                            "flight_id", "active"
                        )
                    ),
                    [(flight["id"], state == "confirmed") for flight in common],
                )
