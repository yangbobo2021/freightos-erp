# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import datetime
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.bonded.models import BondLot, BondMove
from ops.bonded.service import guard_step
from ops.models import Role, Shipment, Stage, Task

from .bonded import BondCase, actual, admission_data, product_data, site_data
from .borders import BorderCase


class BondTests(BondCase):
    def test_review_ownership_cap_and_declared_total(self):
        other = self.add("bond-sites", site_data("EAST", "90.47", kind="zone"))
        self.act(other, "review", self.ok, 400)
        self.add("bond-lots", dict(self.adm, site=other["id"]), 400)
        self.review(other)
        self.add("bond-lots", dict(self.adm, site=other["id"]), 400)
        self.add("bond-lots", dict(self.adm, duty="0.001"), 400)
        c = self.create("customers", {"name": "B"})
        p = self.add("products", product_data(c["id"]))
        self.add("bond-lots", dict(self.adm, product=p["id"]), 400)
        first = self.add("bond-lots", dict(self.adm, quantity=4))
        self.act(first, "review", self.ok, 400)
        self.add("bond-lots", dict(self.adm, duty="0", quantity=1), 409)
        self.add("bond-lots", dict(self.adm, line=2, duty="100", quantity=6), 400)
        self.add("bond-lots", dict(self.adm, line=2, duty="95", quantity=7), 400)
        self.add("bond-lots", dict(self.adm, line=2, duty="95", quantity=7, declared=11), 400)
        self.review(first)
        self.stocked(line=2, quantity=6, duty="99.99")
        self.assertEqual(Decimal(self.extra(self.site)["available"]), 0)
        self.act(self.site, "retire", {"evidence": "Shutdown"}, 400)
        self.use(self.member(Role.SALES), self.workspace)
        self.call("get", first["link"][1:], status=403)
        self.use(self.owner, self.remote)
        self.call("get", first["link"][1:], status=404)

    def test_reserve_two_movements_reject_release_and_conserve(self):
        lot = self.stocked()
        a = self.move(lot)
        self.assertEqual(self.extra(lot)["available"], "7")
        self.move(lot, "M2", 8, code=400)
        b = self.move(lot, "M2", 7)
        self.assertEqual(self.extra(lot)["available"], "0")
        self.assertEqual(self.extra(a)["duty"], "30")
        self.assertEqual(self.extra(b)["duty"], "70.01")
        self.act(a, "depart", actual(), 400)
        self.review(a, result="decline")
        self.assertEqual(self.extra(lot)["available"], "3")
        self.review(b)
        self.act(b, "depart", actual())
        self.assertEqual(self.extra(lot)["exposure"], "30")
        c = self.move(lot, "M3", 3, kind="export")
        self.review(c)
        self.act(c, "depart", actual())
        self.assertEqual(self.extra(lot)["state"], "closed")
        self.assertEqual(self.extra(lot)["exposure"], "0")
        self.assertFalse(
            Task.objects.filter(source__startswith="bond-", completed_at=None).exists()
        )
        self.act(self.site, "retire", {"evidence": "Shutdown"})

    def test_two_sided_transfer_temporary_return_and_target_limit(self):
        lot = self.stocked()
        east = self.add("bond-sites", site_data("EAST", "55", kind="zone"))
        self.review(east)
        data = dict(target=east["id"], due=self.expiry, kind="transfer")
        self.move(lot, quantity=6, code=400, **data)
        entered = datetime.fromisoformat(self.adm["admitted"])
        self.use(self.broker, self.workspace)
        start_a = timezone.now()
        a = self.move(lot, **data)
        end_a = timezone.now()
        self.review(a)
        transfer = actual(evidence="West gate scan 418")
        self.act(a, "depart", transfer)
        self.act(a, "cancel", {"evidence": "cancel"}, 400)
        self.assertEqual(self.extra(lot)["away"], "3")
        self.assertEqual(self.extra(lot)["exposure"], "100.01")
        self.assertEqual(Decimal(self.extra(east)["available"]), 25)
        self.move(lot, "M2", code=400, **data)
        received = actual(
            reference="ARR",
            line=1,
            status="STORED",
            expiry=self.expiry,
            evidence="East receiving 420",
        )
        self.use(self.broker, self.workspace)
        child = self.act(a, "receive", received)
        self.use(self.owner, self.workspace)
        self.assertEqual(self.extra(child)["exposure"], "30")
        self.assertEqual(self.extra(lot)["away"], "0")
        self.assertEqual(self.extra(lot)["exposure"], "70.01")
        self.assertEqual(BondLot.objects.get(pk=child["id"]).parent_id, lot["id"])
        self.assertEqual(Decimal(self.extra(east)["available"]), 25)
        start_b = timezone.now()
        b = self.act(
            child,
            "move",
            dict(
                reference="M2",
                line=1,
                kind="temporary",
                quantity=1,
                procedure="DSP",
                recipient="Receiver",
                due=self.expiry,
                evidence="East permit 425",
            ),
        )
        end_b = timezone.now()
        self.review(b)
        self.use(self.broker, self.workspace)
        temporary = actual(evidence="Sample sent 427")
        self.act(b, "depart", temporary)
        self.assertEqual(self.extra(child)["available"], "2")
        self.assertEqual(self.extra(child)["away"], "1")
        self.use(self.owner, self.workspace)
        back = actual(evidence="Sample received back 430")
        self.act(b, "return", back)
        self.assertEqual(self.extra(child)["available"], "3")
        self.assertEqual(self.extra(child)["exposure"], "30")
        self.act(b, "return", actual(), 400)
        self.assertEqual(BondMove.objects.filter(state="closed").count(), 2)

        def receipt(data, actor):
            instant = datetime.fromisoformat(data["at"])
            return (instant, instant, data["evidence"], actor.username)

        expected = {
            "WEST": [
                (entered, entered, self.ok["evidence"], self.supervisor.username),
                (start_a, end_a, "Authority agreement", self.broker.username),
                receipt(transfer, self.owner),
                receipt(received, self.broker),
            ],
            "EAST": [
                receipt(received, self.broker),
                (start_b, end_b, "East permit 425", self.owner.username),
                receipt(temporary, self.broker),
                receipt(back, self.owner),
            ],
        }
        for source, site, reference, parent, rows in (
            (
                lot,
                "WEST",
                "A001",
                None,
                [
                    ("admit", None, "10", "0", "0", "100.01"),
                    ("reserve", a["number"], "10", "3", "0", "100.01"),
                    ("leave", a["number"], "10", "3", "3", "100.01"),
                    ("transfer", a["number"], "7", "0", "0", "70.01"),
                ],
            ),
            (
                child,
                "EAST",
                "ARR",
                lot["number"],
                [
                    ("receive", a["number"], "3", "0", "0", "30"),
                    ("reserve", b["number"], "3", "1", "0", "30"),
                    ("leave", b["number"], "3", "1", "1", "30"),
                    ("return", b["number"], "3", "0", "0", "30"),
                ],
            ),
        ):
            path = source["link"][1:] + "/download/ledger"
            data = self.call("get", path, {"version": self.view(source)["version"]})
            self.assertEqual(
                (data["site"], data["reference"], data["parent"]), (site, reference, parent)
            )
            self.assertEqual(
                (data["number"], data["owner"], data["shipment"], data["currency"]),
                (source["number"], self.customer["number"], self.j["number"], "GBP"),
            )
            transactions = data["transactions"]
            self.assertEqual(
                [
                    (x["kind"], x["movement"], x["stock"], x["reserved"], x["away"], x["exposure"])
                    for x in transactions
                ],
                rows,
            )
            for x, (start, end, proof, actor) in zip(transactions, expected[site], strict=True):
                self.assertEqual((x["evidence"], x["actor"]), (proof, actor))
                self.assertLessEqual(start, datetime.fromisoformat(x["at"]))
                self.assertLessEqual(datetime.fromisoformat(x["at"]), end)

    def test_shortage_freezes_and_requires_approved_loss_and_independent_recount(self):
        lot = self.stocked()
        self.act(lot, "count", actual(counted=9))
        self.assertTrue(self.extra(lot)["hold"])
        self.move(lot, code=400)
        self.move(lot, kind="loss", code=400)
        self.act(lot, "clear", {"evidence": "explain"}, 400)
        move = self.move(lot, quantity=1, kind="loss")
        self.review(move)
        self.act(move, "depart", actual())
        self.assertEqual(self.extra(lot)["stock"], "9")
        self.act(lot, "count", actual(counted=9))
        self.assertTrue(self.extra(lot)["hold"])
        self.act(lot, "clear", {"evidence": "explain"}, 400)
        self.use(self.supervisor, self.workspace)
        self.act(lot, "clear", {"evidence": "matched"})
        self.assertFalse(self.extra(lot)["hold"])
        self.assertFalse(Task.objects.filter(source="bond-count", completed_at=None).exists())

    def test_job_protected_and_ledger_trace_export(self):
        lot = self.stocked()
        job = Shipment.objects.get(pk=self.j["id"])
        with self.assertRaises(ValidationError):
            guard_step(job, Stage.CANCELLED)
        self.call("patch", f"shipments/{job.pk}", {"goods": "Other"}, 400, job.version)
        self.call(
            "patch", f"cargo/{self.line['id']}", {"goods": "Other"}, 400, self.line["version"]
        )
        self.act(lot, "count", actual(counted=10))
        path = lot["link"][1:] + "/download/ledger"
        self.call("get", path, {"version": 1}, 409)
        data = self.call("get", path, {"version": self.view(lot)["version"]})
        self.assertEqual([x["kind"] for x in data["transactions"]], ["admit", "count"])
        self.assertEqual(data["transactions"][-1]["stock"], "10")
        self.assertEqual(data["owner"], self.customer["number"])

    def test_extension_distinguishes_authority_and_lot_changes(self):
        from datetime import timedelta

        lot = self.stocked()
        more = str(self.today + timedelta(days=120))
        d = dict(site=self.site["id"], reference="EXT", valid_until=more, evidence="Facility order")
        self.add("bond-extensions", dict(d, lot=lot["id"]), 400)
        first = self.add("bond-extensions", d)
        self.review(first)
        self.assertEqual(BondLot.objects.get().expiry, self.today + timedelta(days=45))
        self.view(self.site)
        later = self.add("bond-extensions", dict(d, lot=lot["id"], reference="LT"))
        also = self.add("bond-extensions", dict(d, lot=lot["id"], reference="ALT"))
        self.review(later)
        self.review(also, 400)
        self.review(also, result="decline")
        self.assertEqual(str(Task.objects.get(source="bond-term", completed_at=None).due_on), more)
        self.assertEqual(self.extra(lot)["stock"], "10")

    def test_recount_during_pending_loss_invalidates_prior_request(self):
        lot = self.stocked()
        self.act(lot, "count", actual(counted=7))
        move = self.move(lot, kind="loss")
        self.review(move)
        self.act(lot, "count", actual(counted=10))
        self.act(move, "depart", actual(), 400)
        self.assertEqual(self.extra(lot)["stock"], "10")
        self.act(move, "cancel", {"evidence": "No longer missing"})


class BondReleaseTests(BorderCase):
    def test_limit_by_released_import_invoice_items(self):
        item = self.add("products", product_data(self.customer["id"]))
        site = self.add("bond-sites", site_data())
        self.review(site)
        lot = self.add("bond-lots", admission_data(site["id"], self.cargo0["id"], item["id"]))
        self.review(lot)
        e = self.approved()
        data = dict(
            reference="RELEASE",
            kind="domestic",
            quantity=3,
            procedure="IMP",
            recipient="School",
            evidence="Disposal",
        )
        m = self.act(lot, "move", data)
        self.review(m, 400)
        self.review(m, result="decline")
        f = self.dispatch(e)
        self.notify(f, "accepted", "AA")
        self.notify(f, "released", "AB")
        self.act(lot, "move", dict(data, entry=e["id"]), 400)
        self.verified(f)
        r = self.act(lot, "move", dict(data, entry=e["id"]))

        def balance(stock, reserved, exposure, state):
            batch = BondLot.objects.get(pk=lot["id"])
            action = BondMove.objects.get(pk=r["id"])
            self.assertEqual(
                (batch.stock, batch.reserved, batch.available, batch.exposure),
                (stock, reserved, stock - reserved, Decimal(exposure)),
            )
            self.assertEqual(action.state, state)
            if state != "closed":
                self.assertIsNone(action.left_at)
                self.assertIsNone(action.finished_at)

        balance(10, 3, "100.01", "draft")
        self.notify(f, "held", "STOP-REVIEW")
        self.review(r, 400)
        balance(10, 3, "100.01", "draft")
        self.notify(f, "released", "RESTORE-REVIEW")
        self.review(r, 400)
        balance(10, 3, "100.01", "draft")
        self.verified(f)
        self.review(r)
        balance(10, 3, "100.01", "approved")
        self.notify(f, "query", "STOP-EXIT")
        self.act(r, "depart", actual(), 400)
        balance(10, 3, "100.01", "approved")
        self.notify(f, "released", "RESTORE-EXIT")
        self.act(r, "depart", actual(), 400)
        balance(10, 3, "100.01", "approved")
        self.verified(f)
        self.act(r, "depart", actual())
        balance(7, 0, "70.01", "closed")
        self.act(lot, "move", dict(data, entry=e["id"], line=2, quantity=2), 400)
        balance(7, 0, "70.01", "closed")
        self.act(lot, "move", dict(data, entry=e["id"], line=2, quantity=1))
        balance(7, 1, "70.01", "closed")
