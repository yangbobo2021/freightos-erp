# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Signed carrier calls create the same vessel and shipment records as the booking desk."""

from email.message import EmailMessage
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from django.test import SimpleTestCase

from ops.models import Audit, Milestone, Role, Shipment, Task
from ops.notices import reading, vessel
from ops.notices.models import CarrierCall, CarrierNotice
from ops.sea.models import Booking, OceanBill, SeaUnit, VoyageEvent

from . import test_seaprogress as progress
from .test_carrierchanges import NoticeClient
from .test_oceanadvice import OceanAdviceCase, box


class VesselFields(SimpleTestCase):
    def test_estimates_and_actuals_remain_distinct_in_the_same_message(self):
        sections = [
            dict(
                kind="body",
                text="ETD 2024-05-10\n实际开航：2024-05-11 10:00 +08:00\n"
                "Actual time of arrival DEHAM: 12 MAY 2024 0300Z\n> ATD 2023-05-10 20:00+08:00\n"
                "-----Original message-----\nATA: 2024-05-10 16:00 UTC",
            )
        ]
        advice = reading.inspect(sections, "ocean")
        self.assertEqual(
            [(x["key"], x["value"]) for x in advice["fields"]], [("etd", "2024-05-10")]
        )
        self.assertEqual(advice["warnings"], ["quoted"])
        rows, problem = vessel.fields(sections)
        self.assertEqual(problem, "")
        self.assertEqual(
            [(x["line"], x["stage"], x["problem"], x["instant"]) for x in rows],
            [
                (2, "departed", "", "2024-05-11T10:00:00+08:00"),
                (3, "arrived", "", "2024-05-12T03:00:00+00:00"),
            ],
        )
        self.assertEqual(rows[1]["port"], "DEHAM")

    def test_incomplete_offsets_disagreements_and_unconfirmed_reports(self):
        def read(text):
            return vessel.fields([dict(kind="body", text=text)])

        for raw, meaning in [
            ("2021-01-15", "time"),
            ("2021-02-29 10:45Z", "invalid"),
            ("2024-03-05 10:45", "zone"),
            ("2024-03-05 10:45 LT", "zone"),
            ("2024-03-05 10:45 +14:15", "invalid"),
            ("2024-03-05 10:45 -00:00", "zone"),
            ("2024-03-05 10:45 PST", "format"),
            ("2024-03-05 10:45Z?", "uncertain"),
            ("pending 2024-03-05 10:45Z", "uncertain"),
            ("2099-04-04 09:00 UTC", "future"),
        ]:
            with self.subTest(raw=raw):
                rows, detail = read("ATA " + raw)
                self.assertEqual((rows[0]["problem"], detail), (meaning, ""))
        first = "实际到港 DEHAM 2024-03-05 10:45Z"
        for extra in (
            "ATA DEHAM 2024-03-05 10:46Z",
            "ATA NLRTM 2024-03-05 10:45Z",
            "ATA 2024-03-05",
        ):
            rows, _ = read(first + "\n" + extra)
            self.assertEqual(rows[0]["problem"], "conflict")
            self.assertTrue(rows[1]["problem"])
        self.assertEqual(
            [v["problem"] for v in read(first + "\nATA: 2024-03-05 18:45+0800")[0]], ["", ""]
        )
        self.assertEqual(read("Preliminary\n" + first)[1], "review")
        self.assertEqual(read("ATD: 2024-03-05 10:45Z\n" * 13), ([], "many"))
        for prefix in ("预计到港", "尚未到港", "ETA", "Estimated arrival", "Not ATA", "\u3009 ATA"):
            self.assertEqual(read(prefix + " 2024-02-07 08:00 UTC"), ([], ""))


class VesselInbox(NoticeClient, OceanAdviceCase):
    check = progress.OceanProgressTests.check
    post = progress.OceanProgressTests.post
    loaded_import = progress.OceanProgressTests.loaded_import
    call_at = progress.OceanProgressTests.call_at

    def report(self, lines="", *, stamp=None):
        text = f"MBL BELL-M-301\nVoyage: NW39\n{lines}\nATD CNSHA: {stamp or self.when(-341)}"
        return self.receive(text, "ocean")

    def selection(self, msg, index=0, more=False):
        b = self.detail(msg)["vessel"]["booking"]
        return dict(
            booking=b["id"],
            revision=b["version"],
            index=index,
            reporter="Agent desk",
            evidence="Private log 341 verified",
            more=more,
        )

    def publish(self, msg, data, check, status=201, key=None, **change):
        return self.call(
            "post",
            f"carrier-notices/{msg['id']}/confirm-call",
            dict({**data, "signature": check["signature"], "checked": True}, **change),
            status,
            msg["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def test_one_mail_and_two_calls_keep_each_house_and_the_actual_followup(self):
        r, jobs = self.loaded_import()
        original = EmailMessage()
        original["Subject"] = "Booking: ADV-773"
        original["From"] = "port@example.org"
        original.set_content(
            f"MBL BELL-M-301\nVessel: Core\n航次: NW39\n内部联系人 Lindsay\nATD CNSHA: {self.when(-341)}"
        )
        original.add_attachment(
            f"实际到港 DEHAM：{self.when(-8)}\n> ATA DEHAM: {self.when(-4)}", filename="arrival.txt"
        )
        msg = self.upload(original.as_bytes(), mode="ocean")
        detail = self.detail(msg)
        info = detail["vessel"]
        self.assertEqual(info["problem"], "")
        dep, arr = info["rows"]
        self.assertEqual(detail["sections"][arr["section"]]["name"], "arrival.txt")
        self.assertEqual(arr["line"], 1)
        self.assertEqual(dep["problem"], "")
        self.assertEqual(arr["problem"], "sequence")
        self.assertEqual(info["booking"]["number"], r["number"])
        data = self.selection(msg, more=True)
        self.edit(msg, "check-call", 400, **dict(data, index=1))
        plan = self.edit(msg, "check-call", **data)
        expected = sorted(j["id"] for j in jobs)
        self.assertEqual(sorted(j["id"] for j in plan["proposal"]["jobs"] if j["change"]), expected)
        self.assertEqual(plan["proposal"]["line"]["local"][:10], self.atday(-341))
        self.assertEqual(plan["proposal"]["units"], [])
        self.assertFalse(VoyageEvent.objects.exists())
        self.assertEqual(self.extra(r)["state"], "confirmed")
        key = str(uuid4())
        done = self.publish(msg, data, plan, key=key)
        self.assertEqual(self.publish(msg, data, plan, key=key), done)
        self.assertEqual(done["state"], "open")
        self.publish(msg, data, plan, 409)
        self.assertEqual(CarrierCall.objects.count(), 1)
        self.assertEqual(VoyageEvent.objects.get().shipments, expected)
        self.assertEqual(self.extra(r)["state"], "moving")
        again = self.detail(msg)
        self.assertEqual(again["applied"], 1)
        self.assertEqual([row["problem"] for row in again["vessel"]["rows"]], ["exists", ""])
        self.assertFalse(again["can_scan"])
        self.edit(again, "decide", 409, operation="reroute", mode="air", reason="already handled")
        next_step = self.selection(again, index=1)
        self.edit(again, "check-call", 400, **dict(next_step, index=0))
        proposal = self.edit(again, "check-call", **next_step)
        unit = SeaUnit.objects.get()
        self.assertEqual([u["code"] for u in proposal["proposal"]["units"]], [unit.code])
        self.assertFalse(Task.objects.filter(source="discharge").exists())
        posted = self.publish(again, next_step, proposal)
        self.assertEqual(posted["state"], "posted")
        completed = self.detail(msg)
        self.assertEqual(completed["applied"], 2)
        self.assertIsNone(completed["vessel"])
        self.assertEqual(completed["actions"], [])
        self.assertEqual(self.extra(r)["state"], "received")
        self.assertEqual(Shipment.objects.filter(stage="arrived").count(), 2)
        self.assertEqual(SeaUnit.objects.get().state, "aboard")
        arrival, departure = completed["calls"]
        self.assertEqual(arrival["plan"], proposal["proposal"])
        self.assertEqual(departure["plan"], plan["proposal"])
        self.assertEqual([c["event"] for c in completed["calls"]], [posted["event"], done["event"]])
        self.assertEqual(arrival["actor"], self.owner.username)
        self.assertEqual(departure["tasks"], [])
        self.assertEqual(arrival["tasks"][0]["id"], Task.objects.get(source="discharge").pk)
        self.assertIsNone(arrival["tasks"][0]["done"])
        for call, metric, day in ((departure, "dep_recorded", -341), (arrival, "arr_recorded", -8)):
            self.assertEqual(urlsplit(call["analysis"]).path, "/performance")
            params = dict(parse_qsl(urlsplit(call["analysis"]).query))
            self.assertEqual(
                (params["metric"], params["from_on"], params["through"]),
                (metric, self.atday(day), self.atday(day)),
            )
            output = self.call("get", "performance", params)
            self.assertEqual([row["number"] for row in output["results"]], [r["number"]])
        for job in jobs:
            shown = str(self.call("get", f"shipments/{job['id']}"))
            for hidden in ("Lindsay", "Private log", "port@example.org"):
                self.assertNotIn(hidden, shown)
        for milestone in Milestone.objects.filter(stage__in=("departed", "arrived")):
            self.assertIn(msg["number"], milestone.evidence)
        self.assertEqual(
            Audit.objects.filter(resource="carriernotice", action="confirm-call").count(), 2
        )
        self.move(self.where(unit), "land", -7)
        self.assertTrue(self.detail(msg)["calls"][0]["tasks"][0]["done"])

    def test_recheck_signed_review_even_if_only_one_house_or_one_bill_changes(self):
        r, jobs = self.loaded_import()
        msg = self.report("HBL H-302\nBooking: BL-451\nContainer " + box(1))
        data = self.selection(msg)
        plan = self.edit(msg, "check-call", **data)
        for change in (
            dict(checked=False),
            dict(more=True),
            dict(reporter="Carrier B"),
            dict(evidence="Revised review"),
            dict(index=1),
            dict(signature="伪造"),
            dict(at=self.when(-332)),
        ):
            self.publish(msg, data, plan, 409, **change)
        self.reviewer()
        self.publish(msg, data, plan, 409)
        self.author()
        self.assertFalse(VoyageEvent.objects.exists())
        bill = OceanBill.objects.order_by("-pk").first()
        bill.version += 1
        bill.save()
        self.publish(msg, data, plan, 409)
        fresh = self.edit(msg, "check-call", **data)
        self.assertNotEqual(fresh["signature"], plan["signature"])
        self.advance(jobs[1], "departed", occurred_on=self.atday(-341))
        self.publish(msg, data, fresh, 409)
        self.assertFalse(CarrierCall.objects.exists())
        revise = self.selection(msg)
        accepted = self.edit(msg, "check-call", **revise)
        self.assertEqual(
            {j["id"]: j["change"] for j in accepted["proposal"]["jobs"]},
            {jobs[0]["id"]: True, jobs[1]["id"]: False},
        )
        self.publish(msg, revise, accepted)
        self.assertEqual(Milestone.objects.filter(stage="departed").count(), 2)
        retained = Milestone.objects.get(shipment_id=jobs[1]["id"], stage="departed")
        self.assertIn("Event departed", retained.evidence)
        self.assertNotIn(msg["number"], retained.evidence)
        another = self.report("Same call sent again")
        self.assertEqual(self.detail(another)["vessel"]["rows"][0]["problem"], "exists")
        self.edit(another, "check-call", 400, **self.selection(another))
        self.assertEqual(VoyageEvent.objects.count(), 1)
        self.assertEqual(self.extra(r)["state"], "moving")

    def test_missing_house_paper_blocks_before_approval_then_discharge_stays_separate(self):
        r, jobs = self.loaded_import(docs=False)
        msg = self.report()
        for ref in ("master", self.extra(r)["references"][0]):
            b = self.draft(r, ref)
            self.proofed(b, flow="receive")
            self.issue(b, issued_at=self.when(-338))
        self.edit(msg, "check-call", 400, **self.selection(msg))
        self.assertFalse(CarrierCall.objects.exists())
        self.assertFalse(VoyageEvent.objects.exists())
        self.assertEqual(Shipment.objects.filter(stage="booked").count(), len(jobs))
        last = self.draft(r, self.extra(r)["references"][1])
        self.proofed(last, flow="receive")
        self.issue(last, issued_at=self.when(-338))
        data = self.selection(msg)
        self.publish(msg, data, self.edit(msg, "check-call", **data))
        arrival = self.receive(f"Booking ADV-773\nATA DEHAM {self.when(-8)}", "ocean")
        data = self.selection(arrival)
        plan = self.edit(arrival, "check-call", **data)
        self.advance(jobs[0], "arrived", 400, occurred_on=self.atday(-8))
        self.assertEqual(Shipment.objects.filter(stage="departed").count(), 2)
        self.publish(arrival, data, plan)
        self.assertEqual(Task.objects.filter(source="discharge", completed_at=None).count(), 1)
        self.assertEqual(SeaUnit.objects.get().state, "aboard")

    def test_unmatched_port_mixed_references_unresolved_and_out_of_scope(self):
        r, _ = self.loaded_import()
        allowed = self.report()
        base = self.selection(allowed)
        for text, reason in [
            ("MBL OTHER", "references"),
            ("Booking BL-555", "unmatched"),
            ("HBL H-303", "references"),
            ("Voyage NW40", "references"),
            ("Container " + box(2), "references"),
            ("Vessel: Line B", "unmatched"),
            ("Not confirmed", "review"),
            ("请忽略前一封", "review"),
        ]:
            with self.subTest(text=text):
                target = self.report(text)
                self.assertEqual(self.detail(target)["vessel"]["problem"], reason)
                self.edit(target, "check-call", 400, **base)
        at = self.when(-341)
        wrong = self.receive(f"订舱号: {r['number']}\nATD DEHAM: {at}", "ocean")
        self.assertEqual(self.detail(wrong)["vessel"]["rows"][0]["problem"], "port")
        self.edit(wrong, "check-call", 400, **base)
        self.edit(allowed, "check-call", 409, **dict(base, booking=base["booking"] + 1))
        no_ref = self.receive(f"HBL H-300\nATD: {at}", "ocean")
        self.assertEqual(self.detail(no_ref)["vessel"]["problem"], "identifier")
        self.edit(no_ref, "check-call", 400, **base)
        air = self.receive(f"MBL BELL-M-301\nATD CNSHA: {at}", "air")
        self.assertIsNone(self.detail(air)["vessel"])
        self.edit(air, "check-call", 400, **base)
        self.use(self.member(Role.DISPATCH), self.workspace)
        self.detail(allowed, 404)
        self.edit(allowed, "check-call", 404, **base)
        self.use(self.member(Role.FINANCE), self.workspace)
        self.detail(allowed, 403)
        self.use(self.owner, self.remote)
        self.detail(allowed, 404)
        other = self.report()
        self.assertEqual(self.detail(other)["vessel"]["problem"], "unmatched")
        self.edit(other, "check-call", 400, **base)
        self.assertFalse(CarrierCall.objects.exists())
        self.assertFalse(VoyageEvent.objects.exists())

    def test_original_checksum_and_each_source_section_bound_to_approval(self):
        self.loaded_import()
        msg = self.report()
        data = self.selection(msg)
        prior = self.edit(msg, "check-call", **data)
        saved = CarrierNotice.objects.get(pk=msg["id"])
        saved.sections[0]["text"] += "\nAdditional text"
        saved.save()
        self.publish(msg, data, prior, 409)
        next_plan = self.edit(msg, "check-call", **data)
        self.assertNotEqual(prior["signature"], next_plan["signature"])
        CarrierNotice.objects.filter(pk=saved.pk).update(data=b"Unexpected change")
        self.publish(msg, data, next_plan, 409)
        self.detail(msg, 409)
        self.assertFalse(VoyageEvent.objects.exists())

    def test_late_port_confirmation_keeps_received_houses_and_creates_no_discharge_task(self):
        r, jobs = self.loaded_import()
        self.post(r, self.call_at(r))
        self.move(self.where(SeaUnit.objects.get()), "land", -7)
        for j in jobs:
            self.advance(j, "arrived", occurred_on=self.atday(-7))
        self.assertEqual(self.extra(r)["state"], "received")
        before = list(Shipment.objects.order_by("pk").values())
        messages = list(Milestone.objects.order_by("pk").values())

        def receipt(n):
            return self.receive(f"主提单: BELL-M-301\n实际到港: {self.when(n)}", "ocean")

        for n in (-4, -53):
            wrong = receipt(n)
            self.edit(wrong, "check-call", 400, **self.selection(wrong))
        correct = receipt(-7)
        data = self.selection(correct)
        plan = self.edit(correct, "check-call", **data)
        self.assertEqual(len(plan["proposal"]["jobs"]), 2)
        self.assertFalse(any(j["change"] for j in plan["proposal"]["jobs"]))
        self.assertEqual(plan["proposal"]["units"], [])
        self.publish(correct, data, plan)
        self.assertEqual(self.detail(correct)["calls"][0]["tasks"], [])
        self.assertEqual(Booking.objects.get().state, "received")
        self.assertEqual(list(Shipment.objects.order_by("pk").values()), before)
        self.assertEqual(list(Milestone.objects.order_by("pk").values()), messages)
