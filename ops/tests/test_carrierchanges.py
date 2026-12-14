# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Carrier mail must reach the right occurrence, never a different office or a quoted reply."""

from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from hashlib import sha256
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.utils import timezone

from ops.air.models import Flight
from ops.models import Membership, Task
from ops.notices.models import CarrierNotice
from ops.notices.reading import inspect
from ops.notices.timing import manual, station_time

from .air import AirCase, GroundCase
from .containers import BoxCase
from .test_duties import Coverage


class Clocks(SimpleTestCase):
    def test_civil_time_needs_real_instant(self):
        self.assertEqual(manual("2026-11-01T01:30", "USLAX"), (None, "fold"))
        self.assertEqual(manual("2026-03-08T02:30", "USLAX"), (None, "gap"))
        earlier = manual("2026-11-01T01:30-0700", "USLAX")[0]
        later = manual("2026-11-01T01:30-08:00", "USLAX")[0]
        self.assertEqual(later - earlier, timedelta(hours=1))
        self.assertEqual(later, datetime(2026, 11, 1, 9, 30, tzinfo=UTC))
        self.assertEqual(station_time(later, "CNPVG"), "2026-11-01T17:30:00+08:00")
        for bad in (
            "2026-02-29T12:00",
            "2026-02-28T12:00+0265",
            "2026-04-31",
            "10:20",
            "2026-11-03T09:30+1401",
        ):
            self.assertEqual(manual(bad, "CNPVG"), (None, "invalid"))

    def test_original_revised_provisional_and_quoted_clocks(self):
        text = (
            "Flight PN 201 PVG → FRA\n"
            "ETD from 2026-12-20 08:00 LT to 2026-12-21 09:30 LT\n"
            "新起飞时间：2026年12月21日 18时00分 CST\n"
            "Revised ETA 21DEC2026 1250Z\n"
            "ETA 20261222 1230 +0200 TBC\n"
            "ETA 2027-02-29 08:00\nArrival 19:30\n"
            "> Flight XX919\n-----Original Message-----\nFlight XX112\nETA 2026-12-01 17:00 LT"
        )
        data = inspect([dict(kind="body", text=text)], "air")
        self.assertEqual([x["value"] for x in data["refs"]], ["PN201", "PVG-FRA"])
        rows = data["fields"]
        self.assertEqual(
            [(f["line"], f["problem"]) for f in rows],
            [
                (2, ""),
                (2, ""),
                (3, "zone"),
                (4, ""),
                (5, "uncertain"),
                (6, "invalid"),
                (7, "incomplete"),
            ],
        )
        self.assertTrue(rows[0]["old"])
        self.assertFalse(rows[1]["old"])
        self.assertEqual(rows[3]["time"], "2026-12-21T12:50:00+00:00")
        self.assertEqual(rows[4]["time"], "2026-12-22T12:30:00+02:00")
        self.assertEqual(data["warnings"], ["quoted", "uncertain"])

    def test_replacement_excluded_from_lookup(self):
        data = inspect(
            [
                dict(
                    kind="body",
                    text="原船名：MORNING GLORY\n航次:129N\n新船名: CLOUD BANK\n新航次: 212S\nETA 2027-02-03 → 2027-02-07",
                )
            ],
            "ocean",
        )
        self.assertEqual(
            [x["value"] for x in data["refs"] if not x["replacement"]], ["MORNING GLORY", "129N"]
        )
        self.assertEqual(
            [x.get("value") for x in data["fields"] if not x["old"]],
            ["CLOUD BANK", "212S", "2027-02-07"],
        )


class NoticeClient:
    def receive(self, body, mode="air", status=201, **kw):
        return self.call("post", "carrier-notices", dict(body=body, mode=mode, **kw), status)

    def upload(self, source, name="change.eml", mode="air", status=201):
        return self.call(
            "post",
            "carrier-notices",
            {"mode": mode, "file": SimpleUploadedFile(name, source)},
            status,
            format="multipart",
        )

    def detail(self, row, status=200, **filters):
        return self.call("get", f"carrier-notices/{row['id']}", filters, status)

    def edit(self, row, action, status=200, version=None, **body):
        return self.call(
            "post", f"carrier-notices/{row['id']}/{action}", body, status, version or row["version"]
        )

    def compare(self, msg, r, status=200, **filters):
        return self.call(
            "get", f"carrier-notices/{msg['id']}/compare", dict(target=r["id"], **filters), status
        )

    def instruction(self, msg, r, **filters):
        c = self.compare(msg, r, **filters)
        return dict(
            target=r["id"],
            revision=c["target"]["version"],
            evidence="Carrier reply 713",
            operation="reschedule",
            choices={
                f["key"]: (
                    dict(method="keep")
                    if f["suggested"] is None
                    else dict(method="source", index=f["suggested"])
                )
                for f in c["fields"]
            },
            **filters,
        )

    def apply(self, msg, data, plan, code=201, key=None, **extra):
        return self.call(
            "post",
            f"carrier-notices/{msg['id']}/apply",
            dict({**data, "signature": plan["signature"], "checked": True}, **extra),
            code,
            msg["version"],
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )


class ChangeCase(NoticeClient, AirCase):
    def stamp(self, n):
        return (self.base + timedelta(hours=n)).strftime("%Y-%m-%d %H:%M:%SZ")

    def day(self, n):
        return str(timezone.localdate() + timedelta(days=n))

    def sea(self, ref="GLL-301", **fields):
        lane = dict(origin="CNSHA", destination="NLRTM")
        c = self.create(
            "consols",
            dict(
                dict(
                    **lane,
                    carrier="Cloud",
                    vessel="Pacific Glory",
                    voyage="996E",
                    mbl=ref,
                    etd=self.day(5),
                    eta=self.day(30),
                    cutoff=self.day(3),
                ),
                **fields,
            ),
        )
        job = self.create(
            "shipments",
            dict(
                **lane,
                customer=self.customer["id"],
                consol=c["id"],
                quantity=1,
                equipment="20GP",
                hbl="HOUSE-" + ref,
                booking="BK-" + ref,
            ),
        )
        return c, job


class Intake(ChangeCase):
    def test_eml_original_duplicate_quoted_replies_and_exact_document_identifiers(self):
        self.setup_file(2)
        flight = self.flight()
        self.book([flight], "AIR-567")
        raw = EmailMessage()
        raw["From"] = "Updates <notice@carrier.example>"
        raw["Subject"] = "Revised schedule PN001 PVG-FRA"
        raw.set_content("Booking: AIR-567\n> MAWB 992-22334455\nETD 04FEB2028 1630 LT\n")
        mbl = self.master_row["mbl"].replace("-", "")
        raw.add_attachment(
            ("MAWB: " + mbl + "\nHAWB " + self.jobs[0]["hbl"] + "\nETA 05FEB2028 0900 LT").encode(),
            maintype="text",
            subtype="plain",
            filename="master.txt",
        )
        source = raw.as_bytes()
        row = self.upload(source)
        repeat = self.upload(source, "forwarded.eml", status=200)
        self.assertTrue(repeat["duplicate"])
        self.assertEqual(repeat["id"], row["id"])
        self.assertEqual(CarrierNotice.objects.count(), 1)
        item = self.detail(row)
        self.assertEqual(item["sender"], "notice@carrier.example")
        self.assertEqual(item["checksum"], sha256(source).hexdigest())
        self.assertEqual(len(item["sections"]), 3)
        self.assertEqual(item["facts"]["warnings"], ["quoted"])
        (r,) = item["options"]["results"]
        self.assertEqual(r["id"], flight["id"])
        self.assertEqual(set(r["match"]), {"flight", "route", "master", "booking", "house"})
        self.assertFalse(r["disabled"])
        download = self.client.get(f"/api/carrier-notices/{row['id']}/original/")
        self.assertEqual(b"".join(download.streaming_content), source)
        self.assertEqual(CarrierNotice.objects.get().version, 1)
        self.assertFalse(Task.objects.exists())
        CarrierNotice.objects.update(data=b"Changed original")
        self.detail(row, 409)
        self.call("get", f"carrier-notices/{row['id']}/original", status=409)

    def test_repeated_flight_code_resolves_existing_occurrence_before_new_dates(self):
        a = self.flight("PN888", at=28, eta=39)
        b = self.flight("PN888", at=52, eta=63)
        old, new = (
            station_time(Flight.objects.get(pk=x["id"]).depart, "CNPVG")[:10] for x in (a, b)
        )
        case = self.receive(f"Flight PN888 PVG-FRA\nRevised ETD {new} 19:45")
        both = self.detail(case)["options"]
        self.assertEqual(both["count"], 2)
        self.assertTrue(all(not x["conflict"] for x in both["results"]))
        case = self.receive(f"Flight PN888 PVG-FRA\n原定起飞: {old}\n新起飞: {new} 19:45")
        options = self.detail(case)["options"]
        self.assertEqual(options["results"][0]["id"], a["id"])
        self.assertIn("old_depart", options["results"][0]["match"])
        self.assertIn("old_depart", options["results"][1]["conflict"])
        narrowed = self.detail(case, service_on=old)["options"]
        self.assertEqual(narrowed["count"], 1)
        self.assertEqual(narrowed["results"][0]["id"], a["id"])
        self.assertEqual(self.detail(case, hint="NONE")["options"]["count"], 0)

    def test_conflicts_block_partial_matches_and_unknowns_need_explicit_search(self):
        self.setup_file()
        a = self.flight("PN101")
        self.book([a])
        self.flight("PN110")
        bad = self.receive("Flight: PN110 PVG-FRA\nMAWB: " + self.master_row["mbl"])
        rows = self.detail(bad)["options"]["results"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(x["disabled"] for x in rows))
        missing = self.receive("Time changed per phone call\nETA 18:00")
        self.assertFalse(self.detail(missing)["options"]["results"])
        (result,) = self.detail(missing, hint="pn101")["options"]["results"]
        self.assertEqual(result["id"], a["id"])
        self.assertEqual(result["match"], ["hint"])
        incomplete = self.receive("Flight PN101\nHAWB: UNKNOWN")
        unavailable = self.detail(incomplete)["options"]
        self.assertEqual(unavailable["unmatched"], ["house"])
        self.assertTrue(unavailable["results"][0]["disabled"])

    def test_ocean_master_priority_booking_ownership_archive_and_reopen(self):
        a, _ = self.sea()
        self.sea("GLL-302")
        msg = self.receive(
            "Vessel: PACIFIC GLORY\nVoyage: 996E\nNew voyage: 10W\nMBL: GLL-301\nHBL: HOUSE-GLL-301\nBooking: BK-GLL-301",
            "ocean",
        )
        records = self.detail(msg)["options"]["results"]
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["id"], a["id"])
        self.assertEqual(records[0]["match"], ["booking", "house", "master", "vessel", "voyage"])
        self.assertTrue(records[1]["disabled"])
        self.edit(msg, "decide", 409, operation="finish", reason="No result yet")
        closed = self.edit(msg, "decide", operation="dismiss", reason="Duplicate channel")
        self.edit(msg, "decide", 409, operation="reopen", reason="Verify again")
        self.assertEqual(closed["state"], "dismissed")
        reopened = self.edit(closed, "decide", operation="reopen", reason="Asked to confirm")
        self.assertEqual(
            [x["action"] for x in self.detail(reopened)["history"]],
            ["reopen", "dismiss", "receive"],
        )

    def test_access_limits_ownership_and_duplicate_detection_are_office_local(self):
        sea = self.receive("MBL: GL01", "ocean")
        air = self.receive("Flight PN200")
        desk = self.member("dispatch")
        who = Membership.objects.get(user=desk)
        self.edit(
            sea,
            "decide",
            409,
            operation="assign",
            owner=who.pk,
            due_on=self.day(1),
            reason="Not allowed",
        )
        assigned = self.edit(
            air,
            "decide",
            operation="assign",
            owner=who.pk,
            due_on=self.day(1),
            reason="Recheck clocks",
        )
        self.use(desk, self.workspace)
        self.detail(sea, 404)
        self.receive("MBL 1234", mode="ocean", status=403)
        self.assertEqual(self.detail(assigned)["owner"], who.pk)
        self.assertEqual(self.call("get", "carrier-notices")["count"], 1)
        for role in ("sales", "finance", "viewer", "service", "warehouse"):
            self.use(self.member(role), self.workspace)
            self.detail(air, 403)
            self.call("get", "carrier-notices", status=403)
            self.call("get", f"carrier-notices/{air['id']}/original", status=403)
        self.use(self.owner, self.remote)
        self.detail(air, 404)
        other = self.receive("Flight PN200")
        self.assertNotEqual(air["id"], other["id"])

    def test_repeated_text_idempotency_unread_origins_and_notice_limits(self):
        key = str(uuid4())
        d = dict(mode="air", body="Delayed PN1234")
        a = self.call("post", "carrier-notices", d, 201, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(a, self.call("post", "carrier-notices", d, 201, HTTP_IDEMPOTENCY_KEY=key))
        self.assertEqual(self.receive("Delayed   PN1234", status=200)["id"], a["id"])
        self.receive(" ", status=400)
        self.receive("a" * 60001, status=400)
        self.upload(b"not a PDF", "bad.pdf", status=400)
        attached = self.upload(b"\x89PNG\r\n\x1a\nbody", "air.png")
        self.assertIn("unread", self.detail(attached)["facts"]["warnings"])
        too_many = self.receive("\n".join(f"Flight PN{n}" for n in range(180)))
        item = self.detail(too_many)
        self.assertTrue(item["options"]["overflow"])
        self.assertFalse(item["options"]["results"])


class Flights(ChangeCase, GroundCase):
    def connect(self):
        self.setup_file(2)
        p = self.flight("PN301", "PVG", "DOH", 4, 12)
        q = self.flight("PN302", "DOH", "FRA", 15, 23)
        order = self.book([p, q])
        self.act(order, "accept", dict(evidence="PN approved"))
        return p, q, order

    def test_changed_inbound_connection_rechecks_all_houses_then_replans_and_traces_follow_up(self):
        p, q, order = self.connect()
        alt = self.flight("PN303", "DOH", "FRA", 20, 30)
        msg = self.receive(
            f"Flight PN301 PVG-DOH\nMAWB: {self.master_row['mbl']}\nUpdated ETA: {self.stamp(14)}\nInternal carrier only"
        )
        d = self.instruction(msg, p)
        self.assertEqual(d["choices"]["arrive"]["method"], "source")
        preview = self.edit(msg, "preview", **d)
        impact = preview["proposal"]["effect"]
        self.assertEqual(impact["task_count"], 2)
        self.assertEqual({x["house"] for x in impact["jobs"]}, {x["hbl"] for x in self.jobs})
        (route,) = impact["bookings"]
        (link,) = route["connections"]
        self.assertEqual(link["minutes"], 60)
        self.assertTrue(link["too_short"])
        self.assertTrue(route["rebook"])
        self.assertFalse(Task.objects.exists())
        self.apply(msg, d, preview, 409, checked=False)
        self.apply(msg, d, preview, 409, evidence="unreviewed change")
        key = str(uuid4())
        answer = self.apply(msg, d, preview, key=key)
        self.assertEqual(answer, self.apply(msg, d, preview, key=key))
        self.apply(msg, d, preview, 409)
        self.assertEqual(len(answer["result"]["tasks"]), 2)
        self.assertEqual(Task.objects.count(), 2)
        for task in Task.objects.all():
            self.assertTrue(task.managed)
            self.assertIn(msg["number"], task.notes)
            self.assertNotIn("Internal carrier only", task.notes)
            self.assertNotIn(d["evidence"], task.notes)
        self.assertTrue(self.extra(order)["review"])
        first = self.detail(msg)["actions"][0]
        self.assertEqual(first["proposal"], preview["proposal"])
        self.assertEqual(first["proposal"]["decisions"][-1]["source"]["line"], 3)
        self.assertFalse(first["result"]["tasks"][0]["completed_at"])
        self.act(order, "check", dict(evidence="No longer viable"), 400)
        options = self.act(order, "replan", dict(earliest=self.t(1), latest=self.t(32)))["preview"][
            "options"
        ]
        self.act(order, "replace", {**options[0]["values"], "evidence": "Confirmed connection"})
        self.assertEqual(self.extra(order)["segments"][1]["flight"], alt["id"])
        current = self.detail(msg)["actions"][0]
        self.assertTrue(all(t["completed_at"] for t in current["result"]["tasks"]))
        self.assertEqual(current["proposal"], first["proposal"])
        self.assertEqual(self.extra(q)["remaining"]["pieces"], 24)

    def test_local_airport_and_business_days_agree_across_the_change_and_recovery(self):
        from ops.supply.models import Dispatch

        self.base = (timezone.now() + timedelta(days=2)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        self.setup_file()
        flight = self.flight("RG015", at=5, eta=14)
        booking = self.book([flight])
        self.act(booking, "accept", dict(evidence="Original confirmation"))
        due = self.base.date()
        Dispatch.objects.create(
            workspace=self.workspace,
            shipment_id=self.jobs[0]["id"],
            owner_id=self.customer["id"],
            number="DP-10",
            deadline=due,
            evidence="Customer request",
        )

        def signals():
            return [
                i
                for i in self.call("get", "decisions", dict(group="air"))["results"]
                if i["kind"] == "air_target"
            ]

        self.assertFalse(signals())
        msg = self.receive(f"Flight RG015 PVG-FRA\nRevised ETA {self.stamp(18)}")
        data = self.instruction(msg, flight)
        plan = self.edit(msg, "preview", **data)
        impact = plan["proposal"]["effect"]
        (line,) = impact["jobs"]
        self.assertEqual(impact["bookings"][0]["legs"][0]["arrive"][:10], str(due))
        self.assertEqual(line["office_zone"], "Asia/Shanghai")
        self.assertEqual(line["last_arrival"], str(due + timedelta(days=1)))
        self.assertEqual(line["deadline"], str(due))
        self.apply(msg, data, plan)
        path = f"flight-recovery/{flight['id']}"

        def propose():
            version = self.call("get", path)["flight"]["version"]
            return self.call("post", path + "/preview", dict(ids=[booking["id"]]), 200, version)

        def confirm(review, status):
            approval = dict(
                booking=booking["id"],
                operation="check",
                accept_late=True,
                evidence="Customer agreed to next day",
            )
            self.call(
                "post",
                path,
                dict(ticket=review["ticket"], checked=True, approvals=[approval]),
                status,
                review["proposal"]["flight"]["version"],
            )

        preview = propose()
        choice = preview["proposal"]["rows"][0]["choice"]
        self.assertEqual(choice["late_days"], 1)
        self.assertEqual(choice["arrival"], line["last_arrival"])
        self.workspace.time_zone = "Asia/Tokyo"
        self.workspace.save(update_fields=["time_zone"])
        confirm(preview, 409)
        confirm(propose(), 201)
        self.assertEqual(len(signals()), 1)
        Dispatch.objects.update(state="void")
        self.assertFalse(signals())

    def test_split_consignments_confirm_only_actual_loads_and_keep_customer_deadline(self):
        from ops.models import Shipment

        self.setup_file(2)
        a = self.flight("PN444")
        b = self.flight("PN445")
        order = self.book([a], ref="A-07", allocations=self.allocations[:1])
        other = self.book([b], ref="B-08", allocations=self.allocations[1:])
        from ops.supply.models import Dispatch

        Dispatch.objects.create(
            workspace=self.workspace,
            number="DSP-176",
            shipment_id=self.jobs[0]["id"],
            owner_id=self.customer["id"],
            evidence="Order 55",
            deadline=self.day(2),
        )
        msg = self.receive(f"Flight PN444 PVG-FRA\nRevised ETA {self.stamp(82)}")
        data = self.instruction(msg, a)
        plan = self.edit(msg, "preview", **data)
        (line,) = plan["proposal"]["effect"]["jobs"]
        self.assertEqual(line["id"], self.jobs[0]["id"])
        self.assertEqual(line["pieces"], 12)
        self.assertEqual(line["deadline"], self.day(2))
        Shipment.objects.filter(pk=line["id"]).update(version=line["version"] + 1)
        self.apply(msg, data, plan, 409)
        self.assertFalse(Task.objects.exists())
        newer = self.edit(msg, "preview", **data)
        self.apply(msg, data, newer)
        self.assertTrue(self.extra(order)["review"])
        self.assertFalse(self.extra(other)["review"])
        self.assertEqual(Task.objects.get().shipment_id, line["id"])

    def test_cancellation_must_be_explicit_and_cannot_be_mixed_with_a_reschedule(self):
        p, _, order = self.connect()
        msg = self.receive("Flight PN301 PVG-DOH cancelled")
        d = self.instruction(msg, p)
        d.update(operation="cancel")
        self.edit(msg, "preview", 400, **d)
        d["choices"] = {}
        self.edit(msg, "preview", 400, **d)
        d["reason"] = "Checked cancellation with carrier"
        plan = self.edit(msg, "preview", **d)
        self.assertTrue(plan["proposal"]["effect"]["bookings"][0]["rebook"])
        self.apply(msg, d, plan, 400)
        self.assertEqual(Flight.objects.get(pk=p["id"]).state, "scheduled")
        self.apply(msg, d, plan, confirmed_cancellation=True)
        self.assertEqual(Flight.objects.get(pk=p["id"]).state, "cancelled")
        self.assertTrue(self.extra(order)["review"])

    def test_deliberate_manual_choice_required_for_mixed_clock_evidence(self):
        p, _, _ = self.connect()
        msg = self.receive(
            f"航班 PN301 PVG-DOH\n原到达 {self.stamp(12)}\n新到达 {self.stamp(13)}\n新到达 {self.stamp(14)}"
        )
        rows = self.compare(msg, p)["fields"][-1]
        self.assertTrue(rows["ambiguous"])
        self.assertIsNone(rows["suggested"])
        d = self.instruction(msg, p)
        d["choices"]["arrive"] = dict(method="source", index=0)
        d["reason"] = "Latest evidence"
        self.edit(msg, "preview", 400, **d)
        d["choices"]["arrive"] = dict(method="source", index=1)
        plan = self.edit(msg, "preview", **d)
        self.assertFalse(plan["proposal"]["effect"]["bookings"][0]["rebook"])
        d["choices"]["arrive"] = dict(method="source", index=2)
        self.apply(msg, d, plan, 409)
        d["choices"]["arrive"] = dict(method="manual", value=self.stamp(14))
        self.edit(msg, "preview", 400, **dict(d, reason=""))
        replacement = self.edit(msg, "preview", **d)
        self.assertIn("manual", replacement["proposal"]["warnings"])
        self.apply(msg, d, replacement)
        self.assertEqual(Flight.objects.get(pk=p["id"]).arrive, self.base + timedelta(hours=14))

    def test_active_authority_occurrence_and_changed_review_signature(self):
        p, _, _ = self.connect()
        msg = self.receive(f"Flight PN301 PVG-DOH\nArrival {self.stamp(13)}")
        data = self.instruction(msg, p)
        proposal = self.edit(msg, "preview", **data)
        self.use(self.member("dispatch"), self.workspace)
        self.apply(msg, data, proposal, 409)
        self.use(self.member("sales"), self.workspace)
        self.edit(msg, "preview", 403, **data)
        self.use(self.owner, self.workspace)
        Flight.objects.filter(pk=p["id"]).update(version=data["revision"] + 1)
        self.apply(msg, data, proposal, 409)
        self.assertFalse(Task.objects.exists())
        self.assertFalse(CarrierNotice.objects.get().actions.exists())

    def test_remaining_transfer_uses_actual_arrival_and_protects_flown_segments(self):
        self.setup_file(direct=True)
        self.review()
        inbound = self.flight("PN91", "PVG", "DOH", -32, -24)
        onward = self.flight("PN92", "DOH", "FRA", -20, -13)
        order = self.history([inbound, onward])
        self.finish(order, -32, -21)
        past = self.extra(order)["segments"][0]
        past_msg = self.receive(f"航班 PN91 PVG-DOH\n新到达 {self.stamp(-22)}")
        self.edit(past_msg, "preview", 400, **self.instruction(past_msg, inbound))
        msg = self.receive(f"航班 PN92 DOH-FRA\n新到达 {self.stamp(-12)}")
        data = self.instruction(msg, onward)
        plan = self.edit(msg, "preview", **data)
        (route,) = plan["proposal"]["effect"]["bookings"]
        self.assertTrue(route["legs"][0]["arrived"])
        self.assertEqual(route["connections"][0]["minutes"], 60)
        self.assertTrue(route["rebook"])
        self.apply(msg, data, plan)
        self.assertEqual(self.extra(order)["segments"][0], past)

    def test_correspondence_hidden_from_dispatch_still_invalidates_its_unapplied_review(self):
        from ops.dispatches.models import DispatchNotice

        p, _, _ = self.connect()
        msg = self.receive(f"Flight PN301 PVG-DOH\nArrival {self.stamp(13)}")
        data = self.instruction(msg, p)
        item = DispatchNotice.objects.create(
            workspace=self.workspace,
            number="N-DELIVERY-A",
            shipment_id=self.jobs[0]["id"],
            recipient_id=self.customer["id"],
            audience="customer",
            topic="alert",
            state="sent",
            due=self.day(1),
            owner=Membership.objects.get(workspace=self.workspace, user=self.owner),
        )
        official = self.edit(msg, "preview", **data)
        self.assertIn(item.number, str(official))
        dispatch = self.member("dispatch")
        self.use(dispatch, self.workspace)
        plan = self.edit(msg, "preview", **data)
        self.assertNotIn(item.number, str(plan))
        DispatchNotice.objects.filter(pk=item.pk).update(version=2, state="confirmed")
        self.apply(msg, data, plan, 409)
        self.apply(msg, data, self.edit(msg, "preview", **data))
        self.assertNotIn(item.number, str(self.detail(msg)["actions"]))
        self.use(self.owner, self.workspace)
        self.assertIn(item.number, str(self.detail(msg)["actions"]))


class Sailings(ChangeCase):
    def test_approved_sailing_changes_link_each_affected_job_and_keep_private_mail_internal(self):
        from ops.models import Consol, Shipment

        c, j = self.sea()
        k = self.create(
            "shipments",
            dict(
                origin=c["origin"],
                destination=c["destination"],
                consol=c["id"],
                customer=self.customer["id"],
                hbl="SECOND-04",
                equipment="40GP",
                quantity=1,
                ready_on=self.day(3),
            ),
        )
        msg = self.receive(
            f"MBL: GLL-301\nNew vessel: Harbor Comet\nNew voyage: 04N\nETD {self.day(6)}\nETA {self.day(32)}\nCutoff {self.day(2)}\nFor our agents only",
            "ocean",
        )
        d = self.instruction(msg, c)
        self.assertEqual([v["method"] for v in d["choices"].values()], ["source"] * 5)
        preview = self.edit(msg, "preview", **d)
        effect = preview["proposal"]["effect"]
        self.assertEqual({row["id"] for row in effect["jobs"]}, {j["id"], k["id"]})
        self.assertEqual(effect["jobs"][1]["ready"], self.day(3))
        self.assertFalse(Task.objects.exists())
        Shipment.objects.filter(pk=k["id"]).update(version=7)
        self.apply(msg, d, preview, 409)
        self.assertEqual(Consol.objects.get().voyage, "996E")
        self.assertFalse(Task.objects.exists())
        answer = self.apply(msg, d, self.edit(msg, "preview", **d))
        self.assertEqual(len(answer["result"]["tasks"]), 2)
        actual = Consol.objects.get()
        self.assertEqual(actual.vessel.upper(), "HARBOR COMET")
        self.assertEqual(actual.voyage, "04N")
        self.assertEqual(str(actual.etd), self.day(6))
        self.assertEqual(str(actual.eta), self.day(32))
        self.assertEqual(str(actual.cutoff), self.day(2))
        for follow in Task.objects.all():
            for letter in follow.customer_draft.values():
                self.assertNotIn("For our agents only", letter)
                self.assertNotIn(d["evidence"], letter)
                self.assertNotIn(msg["number"], letter)
                self.assertIn("04N", letter)
        (entry,) = self.call("get", "schedule", dict(consol=c["id"]))
        self.assertIn(msg["number"], entry["notice"])
        self.assertNotIn("agents only", entry["notice"])
        followup = self.receive(f"主单号 GLL-301\n预计到港 {self.day(34)}", "ocean")
        correction = self.instruction(followup, c)
        again = self.edit(followup, "preview", **correction)
        self.assertEqual(len(again["proposal"]["effect"]["replaces"]), 2)
        self.apply(followup, correction, again)
        previous = self.detail(msg)["actions"][0]["result"]["tasks"]
        self.assertTrue(all(x["completed_at"] for x in previous))
        self.assertEqual(Task.objects.filter(completed_at=None).count(), 2)

    def test_voyage_roll_processes_each_master_once_and_cannot_delete_prior_changes(self):
        from ops.models import Consol

        c, _ = self.sea()
        other, _ = self.sea("GLL-302")
        msg = self.receive(
            f"Vessel Pacific Glory\nVoyage 996E\nRevised ETA {self.day(33)}", "ocean"
        )
        picks = self.detail(msg)["options"]["results"]
        self.assertEqual({r["id"] for r in picks}, {c["id"], other["id"]})

        def choose(row, target, cont):
            fields = self.compare(row, target)["fields"]
            data = self.instruction(row, target)
            data["choices"]["eta"] = dict(method="source", index=fields[2]["options"][0]["index"])
            data.update(reason="Confirmed both bookings", more=cont)
            return data

        data = choose(msg, c, True)
        self.edit(msg, "preview", 400, **dict(data, reason=""))
        first = self.apply(msg, data, self.edit(msg, "preview", **data))
        self.assertEqual(first["state"], "open")
        self.assertEqual(str(Consol.objects.get(pk=other["id"]).eta), self.day(30))
        self.edit(first, "decide", 409, operation="dismiss", reason="No further impact")
        self.compare(first, c, 409)
        data = choose(first, other, False)
        second = self.apply(first, data, self.edit(first, "preview", **data))
        self.assertEqual(second["state"], "posted")
        self.assertEqual(self.detail(msg)["applied"], 2)
        reopened = self.edit(second, "decide", operation="reopen", reason="Review all updates")
        self.compare(reopened, other, 409)
        self.edit(reopened, "decide", operation="finish", reason="All jobs covered")
        self.assertEqual(Task.objects.count(), 2)

    def test_sailing_milestones_and_manual_match_rechecked_before_post(self):
        from ops.models import Shipment, Stage

        c, j = self.sea()
        msg = self.receive(f"ETD {self.day(7)}\nETA {self.day(31)}", "ocean")
        self.compare(msg, c, 409)
        data = self.instruction(msg, c, hint="GLL-301")
        data["choices"]["etd"] = dict(method="manual", value=self.day(8))
        self.edit(msg, "preview", 400, **data)
        data.update(reason="Operator verified a correction by telephone")
        preview = self.edit(msg, "preview", **data)
        self.assertIn("manual_match", preview["proposal"]["warnings"])
        Shipment.objects.filter(pk=j["id"]).update(stage=Stage.DEPARTED)
        self.apply(msg, data, preview, 400)
        data["choices"]["etd"] = dict(method="keep")
        data["choices"]["eta"] = dict(method="manual", value=self.day(31))
        self.edit(msg, "preview", **data)
        Shipment.objects.filter(pk=j["id"]).update(stage=Stage.ARRIVED)
        self.edit(msg, "preview", 400, **data)
        self.assertFalse(Task.objects.exists())


class ProtectedBills(NoticeClient, BoxCase):
    def test_changed_bill_invalidates_mail_preview_and_approval_prevents_vessel_switch(self):
        booking = self.confirmed(self.job())
        self.ready_unit(booking)
        msg = self.receive(f"MBL: {self.service['mbl']}\nNew vessel: Lantern Bay", "ocean")
        data = self.instruction(msg, self.service)
        before = self.edit(msg, "preview", **data)
        bill = self.draft(booking)
        self.apply(msg, data, before, 409)
        after = self.edit(msg, "preview", **data)
        paperwork = after["proposal"]["effect"]["affected"]["papers"]
        self.assertEqual([b["id"] for b in paperwork], [bill["id"]])
        self.proofed(bill)
        self.apply(msg, data, after, 400)
        self.edit(msg, "preview", 400, **data)
        self.assertFalse(self.detail(msg)["actions"])


class Handling(Coverage, ChangeCase):
    def test_reroute_keeps_original_and_prevents_duplicate_or_posted_work_from_switching(self):
        c, _ = self.sea()
        body = f"MBL GLL-301\nETA {self.day(34)}"
        m = self.receive(body)
        before = self.detail(m)
        self.assertFalse(before["options"]["results"])
        self.use(self.member("dispatch"), self.workspace)
        form = dict(operation="reroute", mode="ocean", reason="Ocean team to review")
        self.edit(m, "decide", 403, **form)
        self.use(self.owner, self.workspace)
        changed = self.edit(m, "decide", **form)
        self.edit(changed, "decide", 409, **form)
        details = self.detail(m)
        self.assertEqual(details["history"][0]["action"], "reroute")
        self.assertEqual(details["mode"], "ocean")
        self.assertEqual(details["checksum"], before["checksum"])
        self.assertEqual(self.receive(body, "ocean", status=200)["id"], m["id"])
        data = self.instruction(changed, c)
        data.update(more=True)
        posted = self.apply(changed, data, self.edit(changed, "preview", **data))
        self.edit(posted, "decide", 409, **dict(form, mode="air"))
        self.assertEqual(self.detail(m)["mode"], "ocean")

    def test_air_and_ocean_follow_their_own_duty_roles_and_unowned_actions(self):
        origin = self.member("ops")
        cover = self.member("ops", "daytime")
        air = self.member("dispatch")
        first = self.mid(origin)
        self.use(origin, self.workspace)
        flight = self.receive("Flight PN2614 move", due_on=self.day(-1))
        voyage = self.receive("MBL 12345 change", "ocean", due_on=self.day(5))

        def queue(**filters):
            return [
                x
                for x in self.call("get", "decisions", filters)["results"]
                if x["kind"] == "carrier-notice"
            ]

        self.assertEqual(len(queue(scope="mine")), 2)
        self.use(air, self.workspace)
        (source,) = queue()
        self.assertEqual(source["number"], flight["number"])
        self.assertEqual(source["window"], "late")
        self.assertEqual(source["path"], "/carrier-notices/" + str(flight["id"]))
        self.use(self.owner, self.workspace)
        self.change(first, "ops", False)
        self.assertEqual(len(queue(scope="unowned")), 2)
        rows = self.duty(first, missing="1")
        self.assertEqual({r["kind"] for r in rows}, {"notice-air", "notice-ocean"})
        plan = self.preview(first, rows, self.mid(cover))
        self.assertNotIn(self.mid(air), [r["id"] for r in plan["candidates"]])
        self.complete(plan)
        self.assertEqual(queue(scope="unowned"), [])
        self.use(cover, self.workspace)
        self.assertEqual(len(queue(scope="mine")), 2)
        item = self.detail(voyage)
        self.assertEqual(item["due_on"], self.day(5))
        self.assertEqual(item["owner"], self.mid(cover))
        self.assertEqual(item["author"], origin.username)
        self.edit(item, "decide", operation="dismiss", reason="Already received")
        self.assertEqual(queue(group="sea"), [])
        self.assertEqual(queue(group="air")[0]["number"], flight["number"])

    def test_scanned_mail_requires_recheck_and_retains_positions_and_unread_traces(self):
        from ops.vision import decode

        a = self.flight("PN2614")
        eml = EmailMessage()
        eml["Subject"] = "Schedule update"
        eml.set_content("See attached")
        image = b"\x89PNG\r\n\x1a\nfixture"
        eml.add_attachment(image, maintype="image", subtype="png", filename="new.png")
        msg = self.upload(eml.as_bytes())
        first = self.detail(msg)
        scan = decode(
            dict(
                pages=3,
                scanned=2,
                lines=[
                    dict(page=1, text="Flight PN2614", confidence=0.94),
                    dict(page=1, text="New ETA " + self.stamp(30), confidence=0.25),
                ],
            ),
            "tesseract",
        )
        with patch("ops.vision.recognize", return_value=scan) as reader:
            self.edit(msg, "scan", 409, section=0)
            result = self.edit(msg, "scan", section=2)
            self.assertEqual(reader.call_args[0][0].data, image)
            self.edit(msg, "scan", 409, section=2)
            self.edit(result, "scan", 409, section=2)
            reader.assert_called_once()
        updated = self.detail(msg)
        self.assertEqual(updated["checksum"], first["checksum"])
        self.assertEqual(updated["sections"][2]["positions"][1]["page"], 1)
        self.assertEqual(updated["sections"][2]["uncertain"], [2])
        self.assertEqual(updated["sections"][2]["blank"], [2])
        self.assertEqual(updated["facts"]["warnings"], ["scan", "truncated"])
        info = self.compare(msg, a)
        eta = info["fields"][-1]
        self.assertIsNone(eta["suggested"])
        d = self.instruction(msg, a)
        d["choices"]["arrive"] = dict(method="source", index=eta["options"][0]["index"])
        self.edit(updated, "preview", 400, **d)
        d["reason"] = "Checked original scan with carrier on first page"
        self.edit(updated, "preview", **d)

    def test_scan_completion_rechecks_current_version(self):
        msg = self.upload(b"\x89PNG\r\n\x1a\nimage", "notice.png")

        def delayed(*args, **kwargs):
            CarrierNotice.objects.filter(pk=msg["id"]).update(version=2)
            return dict(text="Flight PN500", engine="tesseract")

        with patch("ops.vision.recognize", side_effect=delayed):
            self.edit(msg, "scan", 409, section=0)
        self.assertEqual(self.detail(msg)["sections"][0]["kind"], "unread")
