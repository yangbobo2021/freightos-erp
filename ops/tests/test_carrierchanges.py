# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Carrier mail must reach the right occurrence, never a different office or a quoted reply."""

from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from hashlib import sha256
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.utils import timezone

from ops.air.models import Flight
from ops.models import Membership, Task
from ops.notices.models import CarrierNotice
from ops.notices.reading import inspect
from ops.notices.timing import manual, station_time

from .air import AirCase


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


class ChangeCase(AirCase):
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
