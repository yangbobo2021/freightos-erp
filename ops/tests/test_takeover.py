# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Cut over in-flight shipments through the same steps used at the desk."""

import json
from io import BytesIO

from openpyxl import load_workbook

from ops.air.guards import waybill_code
from ops.models import Audit, Consol, Milestone, Role, Shipment, Task
from ops.opening.models import OpeningClaim, OpeningOrigin
from ops.opening.sheets import FIELDS, SHEETS, template

from .test_opening import OpeningCase


class TransferCase(OpeningCase):
    path = "opening-shipments"
    columns = FIELDS["jobs"]
    totals = dict(jobs="1", masters="1", boxes="0", packages="4", weight="45.750")

    def setUp(self):
        super().setUp()
        self.operator = self.member(Role.OPS)
        self.master = dict(
            master="M1",
            mode="air",
            direction="import",
            origin="PVG",
            destination="LAX",
            carrier="Example Air",
            vessel="Freighter",
            voyage="T100",
            mbl=waybill_code("999", 1234567),
            etd=self.date(-10),
            eta=self.date(-7),
        )
        self.events = [
            dict(external="A1", stage=stage, occurred_on=self.date(day), evidence=ref)
            for stage, day, ref in [
                ("booked", -13, "Pre-alert E-55"),
                ("departed", -10, "Carrier status T100"),
            ]
        ]

    def line(self, **changes):
        return dict(
            dict(
                external="A1",
                opened_on=self.date(-70),
                party_number=self.customer["number"],
                party=self.party,
                mode="air",
                direction="import",
                origin="PVG",
                destination="LAX",
                category="general",
                equipment="LOOSE",
                quantity=1,
                stage="departed",
                master="M1",
                direct="false",
                booking="PRE-77",
                hbl="HAWB010",
                goods="Samples",
                packages=4,
                weight="45.750",
                volume="1.142",
                owner=self.operator.username,
                followup="Verify arrival",
                due_on=self.date(-7),
            ),
            **changes,
        )

    def xlsx(self, en=True, **tables):
        raw = dict(jobs=[self.line()], masters=[self.master], events=self.events)
        raw.update(tables)
        book = load_workbook(BytesIO(template(en).content))
        for tab, rows in raw.items():
            sheet = book[tab if en else SHEETS[tab]]
            for row in rows:
                sheet.append([row.get(k) for k in FIELDS[tab]])
        blob = BytesIO()
        book.save(blob)
        return blob.getvalue()

    def book(self, blob, **kw):
        return self.upload(blob, filename="takeover.xlsx", **kw)

    def submit(self, blob, controls=None, **kw):
        p = self.book(blob)
        self.assertFalse(p["invalid"], p["errors"])
        return self.book(
            blob, ticket=p["ticket"], controls=json.dumps(controls or self.totals), **kw
        )


class Continuation(TransferCase):
    def test_two_import_houses_share_one_real_master_and_continue_to_arrival(self):
        second = self.line(external="A2", hbl="H2", stage="booked", followup="", due_on="")
        blob = self.xlsx(
            False,
            jobs=[
                self.line(
                    mode="空运", direction="进口", direct="否", category="普货", stage="运输中"
                ),
                second,
            ],
            events=[*self.events, dict(self.events[0], external="A2")],
        )
        self.use(self.operator, self.workspace)
        p = self.book(blob)
        self.assertFalse(p["errors"], p["errors"])
        self.assertEqual(p["summary"]["masters"], 1)
        self.assertEqual(p["summary"]["weight"], "91.500")
        self.assertEqual(p["summary"]["events"], 3)
        self.assertEqual(p["rows"][0]["origin"], "CNPVG")
        self.assertEqual(p["rows"][0]["master"]["mbl"], self.master["mbl"])
        self.assertFalse(OpeningClaim.objects.exists())
        self.assertFalse(Consol.objects.exists())
        self.book(blob, ticket=p["ticket"], status=400)
        x = self.submit(blob, dict(self.totals, jobs="2", packages="8", weight="91.5"))
        self.assertTrue(self.detail(x)["can_withdraw"])
        self.assertFalse(OpeningOrigin.objects.exists())
        self.decide(x, actor=self.operator, status=403)
        self.decide(x, actor=self.peer, status=403)
        approved = self.decide(x, actor=self.boss)
        item = self.detail(approved)
        a, b = [item["links"][k] for k in ("2", "3")]
        self.assertEqual(a["stage"], "departed")
        self.assertEqual(b["stage"], "booked")
        self.assertEqual(a["master"], b["master"])
        self.assertEqual(Consol.objects.count(), 1)
        self.assertEqual(OpeningOrigin.objects.count(), 2)
        self.assertEqual(Milestone.objects.count(), 3)
        self.assertEqual(Task.objects.get(pk=a["followup"]).owner.user, self.operator)
        job = Shipment.objects.get(pk=a["shipment"])
        self.assertEqual(job.customer_id, self.customer["id"])
        self.assertEqual(job.owner.user, self.operator)
        self.assertEqual(job.milestones.get(stage="departed").evidence, "Carrier status T100")
        self.assertEqual(job.milestones.get(stage="booked").actor.user, self.boss)
        self.assertEqual(Audit.objects.filter(resource="shipment", action="takeover").count(), 2)
        self.use(self.operator, self.workspace)
        arrived = self.call(
            "post",
            f"shipments/{job.pk}/advance",
            dict(stage="arrived", occurred_on=self.date(-5), evidence="Warehouse receipt"),
            version=job.version,
        )
        self.assertEqual(arrived["stage"], "arrived")
        self.assertEqual(self.detail(x)["links"]["2"]["stage"], "arrived")
        self.assertTrue(self.book(blob)["errors"])

    def test_original_service_dates_followups_and_reference_visibility(self):
        from ops.models import Rule

        Rule.objects.create(workspace=self.workspace, title="Past work", stage="booked")
        Rule.objects.create(
            workspace=self.workspace, title="Check transit", stage="departed", offset_days=1
        )
        data = self.xlsx()
        before = self.call("get", "overview")["new"]
        draft = self.submit(data)

        def reviews(user):
            self.use(user, self.workspace)
            result = self.call("get", "decisions", dict(group="freight", scope="review"))
            self.use(self.owner, self.workspace)
            return [r["path"] for r in result["results"]]

        path = "/" + self.record_path(draft)
        self.assertIn(path, reviews(self.boss))
        self.assertNotIn(path, reviews(self.owner))
        ops = self.member(Role.OPS, "other-assignee")
        self.assertFalse(reviews(ops))
        self.decide(draft, actor=ops, status=403)
        approved = self.decide(draft, actor=self.boss)
        self.assertNotIn(path, reviews(self.boss))
        job = self.detail(approved)["links"]["2"]
        pk = job["shipment"]
        detail = self.call("get", f"shipments/{pk}")
        self.assertEqual(detail["continuation"]["link"], path)
        self.assertEqual(detail["continuation"]["source"], "A1")
        self.assertEqual(detail["continuation"]["opened_on"], self.date(-70))
        self.assertEqual(self.call("get", f"shipments/{pk}/outcome")["created"], self.date(-70))
        self.assertFalse(Task.objects.filter(title="Past work").exists())
        self.assertEqual(str(Task.objects.get(title="Check transit").due_on), self.date(-9))
        self.assertEqual(self.call("get", "overview")["new"], before)
        period = self.call("get", "analytics", dict(start=self.date(-70), end=self.date(-70)))
        self.assertEqual(period["new"], 1)
        self.assertEqual(period["trend"][0]["new"], 1)

        def traffic(n):
            return self.call(
                "get",
                "performance",
                dict(
                    report="volume",
                    by="created",
                    from_on=self.date(n),
                    through=self.date(n),
                    group="mode",
                    f_mode="air",
                ),
            )

        self.assertEqual(traffic(0)["current"]["count"], 0)
        self.assertEqual(traffic(-70)["current"]["count"], 1)
        self.assertEqual(self.call("get", self.path, dict(q="A1"))["count"], 1)
        self.assertEqual(self.call("get", "shipments", dict(q="A1"))["results"][0]["id"], pk)
        self.assertEqual(self.call("get", "search", dict(q="A1", kind=self.path))[0]["path"], path)
        self.use(self.peer, self.workspace)
        self.call("get", self.record_path(draft), status=403)
        self.assertFalse(self.call("get", "search", dict(q="A1", kind=self.path)))
        self.assertNotIn("link", self.call("get", f"shipments/{pk}")["continuation"])
        self.use(self.owner, self.remote)
        self.call("get", self.record_path(draft), status=404)
        self.call("get", self.record_path(draft) + "/source", status=404)
        self.assertFalse(self.call("get", "search", dict(q="A1", kind=self.path)))

    def test_ocean_cold_box_and_multiple_items_need_a_valid_source(self):
        from ops.models import Container

        lane = dict(mode="ocean", origin="CNSHA", destination="USLAX", direction="export")
        job = self.line(**lane, category="cold", equipment="40RF", hbl="HS1")
        master = dict(self.master, **lane, mbl="MBL-334")
        cargo = dict(
            external="A1",
            goods="Frozen berries",
            category="cold",
            country="CN",
            packages=2,
            package_type="cartons",
            weight="22.875",
            volume="0.571",
            temp_min="-24",
            temp_max="-18",
            clearance_ref="Review N9",
            planned_unit=1,
        )
        box = dict(external="A1", code="CSQU3054383", seal="S888")
        events = [
            dict(external="A1", stage=k, occurred_on=self.date(n), evidence=f"ref {k}")
            for n, k in enumerate(("booked", "loaded", "cleared", "departed"), -14)
        ]
        tables = dict(
            jobs=[job],
            masters=[master],
            cargo=[cargo, dict(cargo, lot="B2")],
            boxes=[box],
            events=events,
        )
        for part, bad in (
            ("boxes", [dict(box, code="CSQU3054380")]),
            ("boxes", []),
            ("boxes", [box, box]),
            ("cargo", [cargo]),
            ("cargo", [dict(cargo, temp_min="-16"), cargo]),
            ("cargo", [dict(cargo, temp_min="-273.16"), cargo]),
            ("cargo", [dict(cargo, clearance_ref=""), cargo]),
            ("events", events[1:]),
            ("events", [events[0], dict(events[1], occurred_on=self.date(-15)), *events[2:]]),
            ("events", [events[0], dict(events[1], evidence=""), *events[2:]]),
            ("events", [*events[:-1], dict(events[-1], occurred_on=self.date(-6))]),
        ):
            p = self.book(self.xlsx(**{**tables, part: bad}))
            self.assertFalse(p["ticket"], part)
            self.assertTrue(p["errors"])
            self.assertTrue(all({"sheet", "row", "message"} <= e.keys() for e in p["errors"]))
        self.assertFalse(Consol.objects.exists())
        blob = self.xlsx(**tables)
        draft = self.submit(blob, dict(self.totals, boxes="1"))
        self.assertTrue(OpeningClaim.objects.filter(active=True, kind="code").exists())
        self.call("post", "containers", dict(shipment=self.jobs[0]["id"], code=box["code"]), 409)
        self.call("post", "consols", master, 409)
        self.call(
            "post", "shipments", dict(job, customer=self.customer["id"], master="", owner=None), 409
        )
        self.decide(draft, actor=self.boss)
        shipped = Shipment.objects.get(hbl="HS1")
        self.assertEqual(shipped.stage, "departed")
        self.assertEqual(shipped.cargo_lines.count(), 2)
        self.assertEqual(Container.objects.get(shipment=shipped).seal, "S888")
        self.assertEqual(shipped.cargo_lines.get(lot="B2").clearance_ref, "Review N9")
        self.assertEqual(
            set(OpeningClaim.objects.filter(active=True).values_list("kind", flat=True)),
            {"job", "master"},
        )
        report = self.call(
            "get",
            "performance",
            dict(report="volume", by="created", from_on=self.date(-70), through=self.date(-70)),
        )
        self.assertEqual(report["current"]["measures"]["actual"]["value"], "1")

    def test_draft_csv_existing_master_and_late_changes(self):
        from ops.models import Customer

        blank = self.line(
            external="blank",
            direct="true",
            stage="draft",
            booking="",
            hbl="",
            master="",
            owner="",
            followup="",
            due_on="",
        )
        csv = self.table(blank)
        data = self.upload(csv)
        self.assertEqual(data["summary"]["unassigned"], 1)
        row = self.upload(
            csv, ticket=data["ticket"], controls=json.dumps(dict(self.totals, masters="0"))
        )
        self.decide(row, actor=self.boss)
        job = OpeningOrigin.objects.get().shipment
        self.assertFalse(job.consol_id)
        self.assertEqual(job.stage, "draft")
        self.assertFalse(job.milestones.exists())
        self.assertTrue(self.upload(csv)["errors"])
        master = self.create("consols", self.master)
        new = self.line(master="", consol=master["number"])
        blob = self.xlsx(jobs=[new], masters=[])
        controls = dict(self.totals, masters="0")
        draft = self.submit(blob, controls)
        self.call(
            "patch", f"consols/{master['id']}", dict(notes="Rechecking with airline"), version=1
        )
        self.decide(draft, status=409, actor=self.boss)
        self.decide(draft, "reject", actor=self.boss)
        retry = self.submit(blob, controls)
        Customer.objects.filter(pk=self.customer["id"]).update(active=False)
        self.decide(retry, status=409, actor=self.boss)
        self.decide(retry, "withdraw", actor=self.owner)
        Customer.objects.filter(pk=self.customer["id"]).update(active=True)
        approved = self.decide(self.submit(blob, controls), actor=self.boss)
        self.assertEqual(self.detail(approved)["links"]["2"]["master"], master["id"])
        self.assertEqual(Consol.objects.count(), 1)

    def test_approval_rechecks_for_changes_and_rolls_back_all_if_one_guard_fails(self):
        from unittest.mock import patch

        from rest_framework.exceptions import ValidationError

        second = self.line(external="A2", hbl="H2")
        blob = self.xlsx(
            jobs=[self.line(), second],
            events=[*self.events, *[dict(r, external="A2") for r in self.events]],
        )
        draft = self.submit(blob, dict(self.totals, jobs="2", packages="8", weight="91.500"))

        from ops.transport import sea

        prior = sea.guard_step

        def stop(job, target, day, *, pending_call=None):
            self.assertIsNone(pending_call)
            prior(job, target, day, pending_call=pending_call)
            if job.hbl == "H2" and target == "departed":
                raise ValidationError("Carrier response pending")

        with patch("ops.transport.sea.guard_step", side_effect=stop):
            error = self.decide(draft, status=409, actor=self.boss)
            self.assertIn("Carrier response pending", str(error))
        self.assertEqual(Shipment.objects.count(), 2)
        self.assertEqual(self.detail(draft)["state"], "pending")
        self.assertFalse(Consol.objects.exists())
        self.assertFalse(Milestone.objects.exists())
        self.assertFalse(OpeningOrigin.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertEqual(OpeningClaim.objects.filter(kind="hbl", active=True).count(), 2)
        self.decide(draft, actor=self.boss)
        self.assertEqual(OpeningOrigin.objects.count(), 2)

    def test_does_not_infer_mandatory_filing_or_release_from_status(self):
        from ops.advance.models import AdvancePolicy
        from ops.models import Membership

        blob = self.xlsx()
        draft = self.submit(blob)
        AdvancePolicy.objects.create(
            workspace=self.workspace,
            number="POL-1",
            code="Desk",
            edition="1",
            scheme="local",
            authority="Operations",
            source="Operations review",
            evidence="Office direction",
            zone="America/Los_Angeles",
            lead=120,
            reporting="multiple",
            jurisdiction="US",
            flow="import",
            mode="air",
            stage="depart",
            mandatory=True,
            state="active",
            author=Membership.objects.get(user=self.owner, workspace=self.workspace),
            valid_from=self.date(-21),
            valid_until=self.date(30),
        )
        self.decide(draft, actor=self.boss, status=409)
        self.decide(draft, "reject", actor=self.boss)
        res = self.book(blob)
        self.assertIn("需要预报回执", str(res["errors"]))
        earlier = self.xlsx(jobs=[self.line(stage="booked")], events=self.events[:1])
        self.decide(self.submit(earlier), actor=self.boss)
        self.assertEqual(OpeningOrigin.objects.get().shipment.stage, "booked")
        self.assertEqual(Milestone.objects.count(), 1)


class ConnectedTransport(TransferCase):
    def legs(self, external, destination):
        def at(n, t):
            return self.date(n) + "T" + t + ":00+08:00"

        return [
            dict(
                external=external,
                sequence=1,
                mode="road",
                carrier="First mile",
                service="Pickup",
                origin="CNPVG",
                destination="CNSHA",
                depart_at=at(-10, "06:00"),
                arrive_at=at(-10, "11:00"),
                departed_at=at(-10, "06:15"),
                arrived_at=at(-10, "10:34"),
                dispatch_evidence="Pickup receipt",
                arrival_evidence="Gate transfer",
            ),
            dict(
                external=external,
                sequence=2,
                mode="ocean",
                carrier="Main line",
                service="S100",
                origin="CNSHA",
                destination=destination,
                depart_at=at(-9, "14:00"),
                arrive_at=at(-3, "06:00"),
                departed_at=at(-9, "15:00"),
                dispatch_evidence="Sailing receipt",
            ),
        ]

    def test_all_mode_direction_pairs_keep_actual_evidence_and_continue_a_leg(self):
        from .test_movement import ROUTES, UNITS

        jobs = []
        masters = []
        events = []
        legs = []
        for mode, unit in UNITS.items():
            for direction, sequence in ROUTES.items():
                n = len(jobs) + 1
                id_code = f"JOB-{n}"
                destination = "CNTAO" if direction == "domestic" else "USLAX"
                origin = "CNPVG"
                if mode in ("rail", "road", "river"):
                    origin = "NLRTM"
                    destination = "NLAMS" if direction == "domestic" else "DEDUS"
                lane = dict(mode=mode, direction=direction, origin=origin, destination=destination)
                master = f"GROUP-{n}"
                mbl = waybill_code("999", 1234600 + n) if mode == "air" else f"MASTER-{n}"
                jobs.append(
                    self.line(
                        **lane,
                        equipment=unit,
                        master=master,
                        external=id_code,
                        hbl="",
                        direct="true",
                        followup="",
                        due_on="",
                    )
                )
                masters.append(dict(self.master, **lane, master=master, mbl=mbl))
                steps = sequence.split()
                steps = steps[: steps.index("departed") + 1]
                for index, step in enumerate(steps, 1):
                    events.append(
                        dict(
                            external=id_code,
                            stage=step,
                            occurred_on=self.date(-10 - len(steps) + index),
                            evidence=f"{id_code} / {step}",
                        )
                    )
                if mode == "multimodal":
                    legs += self.legs(id_code, destination)
        self.assertEqual(len(jobs), 35)
        blob = self.xlsx(jobs=jobs, masters=masters, events=events, legs=legs)
        draft = self.submit(
            blob, dict(self.totals, jobs="35", masters="35", packages="140", weight="1601.25")
        )
        self.assertEqual(len(draft["summary"]["totals"]), 35)
        self.assertEqual(draft["summary"]["legs"], 10)
        item = self.decide(draft, actor=self.boss)
        self.assertEqual(len(self.detail(item)["links"]), 35)
        self.assertEqual(OpeningOrigin.objects.filter(shipment__stage="departed").count(), 35)
        self.assertEqual(Milestone.objects.count(), len(events))
        self.assertEqual(Consol.objects.count(), 35)
        job = Shipment.objects.get(mode="multimodal", direction="import")
        first, tail = job.legs.order_by("sequence")
        self.assertEqual(first.arrival_evidence, "Gate transfer")
        self.assertEqual(first.arrived_by.user, self.boss)
        self.assertFalse(tail.arrived_at)
        path = f"shipments/{job.pk}/advance"
        change = dict(stage="arrived", occurred_on=self.date(-1), evidence="All packages confirmed")
        self.call("post", path, change, 400, job.version)
        self.call(
            "post",
            f"legs/{tail.pk}/event",
            dict(
                kind="arrive",
                when=self.date(-3) + "T05:13:00-07:00",
                evidence="Destination receipt",
            ),
            version=tail.version,
        )
        job.refresh_from_db()
        later = self.call("post", path, change, version=job.version)
        self.assertEqual(later["stage"], "arrived")
        self.assertEqual(later["continuation"]["number"], item["number"])

    def test_sheet_links_times_and_direct_shipment_cross_checks(self):
        job = self.line(mode="multimodal", equipment="PALLET")
        master = dict(self.master, mode="multimodal", mbl="Mixed")
        one, two = self.legs("A1", "USLAX")
        for pair in [
            [dict(one, external="A9"), two],
            [dict(one, arrive_at=self.date(-9) + "T22:20:00+08:00"), two],
            [dict(one, depart_at=self.date(-10) + "T06:10:00"), two],
            [dict(one, arrival_evidence=""), two],
            [dict(one, arrived_at="", arrival_evidence=""), two],
            [one, dict(two, departed_at=self.date(-10) + "T02:01:00+00:00")],
            [one, dict(two, origin="CNPVG")],
            [one, dict(two, sequence=1)],
            [one, dict(two, departed_at=self.date(-3) + "T00:00:00+00:00")],
            [one],
        ]:
            review = self.book(self.xlsx(jobs=[job], masters=[master], legs=pair))
            self.assertTrue(review["errors"], pair)
        for bad in [
            dict(jobs=[self.line(master="missing")]),
            dict(jobs=[self.line(owner="external-user")]),
            dict(jobs=[self.line(party_number="UNKNOWN")]),
            dict(jobs=[self.line(opened_on=self.date(-7))]),
            dict(jobs=[self.line(stage="closed")]),
            dict(jobs=[self.line(destination="FRA")]),
            dict(jobs=[self.line(direct="true")]),
            dict(
                jobs=[
                    self.line(direct="true", hbl=""),
                    self.line(external="Q2", hbl="Test", stage="booked"),
                ],
                events=[*self.events, dict(self.events[0], external="Q2")],
            ),
            dict(masters=[dict(self.master, mbl="999-12345678")]),
            dict(masters=[self.master, self.master]),
            dict(
                masters=[
                    self.master,
                    dict(self.master, master="Z2", mbl=waybill_code("999", 9089876)),
                ]
            ),
            dict(jobs=[self.line(), self.line(external="a1", hbl="Q2")]),
        ]:
            data = self.book(self.xlsx(**bad))
            self.assertTrue(data["errors"], bad)
        self.assertFalse(OpeningClaim.objects.exists())
        self.assertEqual(Shipment.objects.count(), 2)

    def test_templates_and_reviewer_controls_have_no_side_effects(self):
        res = self.client.get("/api/opening-shipments/template/?lang=en")
        self.assertEqual(res.status_code, 200)
        book = load_workbook(BytesIO(res.content))
        self.assertEqual(book.sheetnames, list(FIELDS))
        for sheet in book.worksheets:
            self.assertEqual([c.value for c in sheet[1]], list(FIELDS[sheet.title]))
        orig = self.xlsx()
        for action in ("hidden", "formula", "unknown"):
            book = load_workbook(BytesIO(orig))
            if action == "hidden":
                book["events"].sheet_state = "hidden"
            elif action == "unknown":
                book.create_sheet("Wrong")
            else:
                book["jobs"]["L2"] = "=TODAY()"
            file = BytesIO()
            book.save(file)
            self.book(file.getvalue(), status=400)
        proposal = self.book(orig)
        for change in dict(jobs="2", masters="2", boxes="1", weight="45.751", packages="2").items():
            bad = dict(self.totals)
            bad[change[0]] = change[1]
            self.book(orig, controls=json.dumps(bad), ticket=proposal["ticket"], status=400)
        self.assertFalse(OpeningClaim.objects.exists())
        visitor = self.member(Role.AUDITOR)
        self.use(visitor, self.workspace)
        self.book(orig, status=403)
        self.use(self.owner, self.workspace)
        batch = self.submit(orig)
        self.use(visitor, self.workspace)
        visible = self.detail(batch)
        self.assertFalse(visible["can_decide"] or visible["can_withdraw"])
        self.decide(batch, actor=visitor, status=403)
        self.decide(batch, actor=self.owner, status=403)
        self.decide(batch, actor=self.boss, digest="e" * 64, status=409)
