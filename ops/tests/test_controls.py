# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
from datetime import timedelta
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.controls.models import PotentialMatch, Screening, ScreeningList
from ops.controls.service import guard
from ops.controls.sources import CSL_KEYS, index
from ops.models import Role, Shipment, Task
from ops.ownership.models import DutySpan

from .air import AirCase


class TradeTests(AirCase):
    def setUp(self):
        super().setUp()
        self.supervisor = self.member(Role.MANAGER)
        self.agent = self.member(Role.CUSTOMS)
        self.day = timezone.localdate()
        self.expiry = str(self.day + timedelta(days=7))
        self.ok = {"decision": "accept", "evidence": "Publication and identity checked"}
        self.data = "agency,id,name,aliases,addresses,programs,reference\nNorth,5,River Labs,Lúce;Acme Ships,Port 8,Alpha,V1\nEast,5,North Coast,,Port 22,Beta,V2\n"
        self.job0 = self.job(self.master(), booking="Carrier note")

    def apply(self, r, code=200, decision="accept"):
        self.use(self.supervisor, self.workspace)
        res = self.act(r, "review", dict(self.ok, decision=decision), code)
        self.use(self.owner, self.workspace)
        return res

    def register(self, edition="L1", data=None, code=201):
        d = dict(
            code="regional",
            edition=edition,
            publisher="Training authority",
            as_of=str(self.day),
            review_by=self.expiry,
            data=data or self.data,
            evidence="Authority",
        )
        t = self.add("screening-lists", d, code)
        if code == 201:
            self.act(t, "review", self.ok, 400)
            self.apply(t)
        return t

    def policy(self, t=None, **changes):
        d = dict(
            code="AIR",
            name="Review EU",
            jurisdiction="DE",
            mode="air",
            destination="DE",
            measure="screen",
            sources=[dict(release=t["id"])] if t else [],
            through=self.expiry,
            evidence="Company policy",
        )
        r = self.add("trade-controls", {**d, **changes})
        self.apply(r)
        return r

    def find(self, **kw):
        d = self.add("screenings", dict(shipment=self.job0["id"], **kw), 200, "find")
        return d["preview"]["options"][0]["values"]

    def case(self, **kw):
        return self.add("screenings", dict(self.find(**kw), evidence="Ownership"))

    def resolve(self, r, finding="different"):
        self.act(
            r,
            "investigate",
            dict(
                match=str(PotentialMatch.objects.get(screening_id=r["id"]).pk),
                finding=finding,
                evidence="Different registration",
            ),
        )

    def approve(self, r):
        self.act(r, "submit", {"evidence": "Reviewed"})
        self.apply(r)

    def test_authorities_aliases_fuzzy_and_review_gate(self):
        self.register(data=self.data + self.data.splitlines()[-1], code=400)
        self.register(data=self.data.replace("North,5,River Labs", "North,5"), code=400)
        t = self.register()
        self.assertEqual(ScreeningList.objects.get().rows, 2)
        fuzzy = self.act(t, "check", dict(name="Labz River", threshold=80))["preview"]["options"]
        self.assertEqual(len(fuzzy), 1)
        self.policy(t)
        self.advance("booked", self.job0)
        self.advance("loaded", self.job0, 400)
        path = f"shipments/{self.job0['id']}/readiness"
        self.use(self.member(Role.SERVICE), self.workspace)
        blocked = self.call("get", path)
        row = next(x for x in blocked["issues"] if x["key"] == "controls")
        self.assertEqual(row["to"], "")
        self.assertNotIn("River Labs", str(blocked))
        self.use(self.agent, self.workspace)
        row = next(x for x in self.call("get", path)["issues"] if x["key"] == "controls")
        self.assertTrue(row["to"].startswith("/work/screenings?shipment="))
        r = self.case(extra=[dict(role="owner", name="Extra party", address="Port 9")])
        self.assertEqual(
            self.extra(r)["candidates"], [dict(position=1, kind="alias", score=100, decision="")]
        )
        self.act(r, "submit", {"evidence": "not yet"}, 400)
        self.resolve(r)
        self.act(r, "submit", {"evidence": "checked"})
        self.act(r, "review", self.ok, 403)
        self.apply(r)
        self.advance("loaded", self.job0)
        self.assertFalse(Task.objects.filter(source="screen", completed_at=None).exists())
        guard(Shipment.objects.get(), recipient="Extra party")
        with self.assertRaises(ValidationError):
            guard(Shipment.objects.get(), recipient="Unknown party")
        self.use(self.member(Role.OPS), self.workspace)
        self.call("get", r["link"][1:], status=403)
        self.call("get", t["link"][1:], status=403)
        self.assertNotIn("River Labs", str(self.call("get", f"shipments/{self.job0['id']}")))
        self.use(self.owner, self.remote)
        self.call("get", r["link"][1:], status=404)

    def test_stale_name_list_and_expiry_are_rechecked(self):
        t = self.register()
        self.policy(t, measure="permit")
        r = self.case()
        self.resolve(r, "authorized")
        self.act(r, "submit", {"evidence": "No permit"}, 400)
        self.act(r, "submit", dict(permit="Permit 1", evidence="License"))
        self.act(r, "review", self.ok, 400)
        self.apply(r)
        job = Shipment.objects.get()
        guard(job)
        job.consignee = "Changed entity"
        job.save()
        self.assertFalse(self.extra(r)["fresh"])
        with self.assertRaises(ValidationError):
            guard(job)
        d = self.act(r, "rerun")["preview"]["options"][0]["values"]
        newer = self.register("L2", self.data.replace("Lúce", "Changed entity"))
        self.act(r, "renew", dict(d, evidence="Refresh"), 409)
        self.assertIn("历史", str(self.view(t)))
        self.assertEqual(self.extra(r)["state"], "recheck")
        self.assertEqual(Task.objects.filter(source="screen", completed_at=None).count(), 1)
        r2 = self.case()
        self.assertEqual(self.extra(r)["state"], "superseded")
        self.resolve(r2)
        self.act(r2, "submit", {"permit": "Independent authorization", "evidence": "Reviewed"})
        self.apply(r2)
        guard(job)
        self.act(newer, "withdraw", {"evidence": "Recalled"})
        with self.assertRaises(ValidationError):
            guard(job)
        self.add("screenings", {"shipment": job.pk}, 400, "find")

    def test_escalation_requires_disposition_and_new_review(self):
        self.policy(self.register())
        r = self.case()
        self.resolve(r, "likely")
        self.act(r, "submit", {"evidence": "Hold required"})
        self.apply(r, 400)
        self.apply(r, decision="block")
        self.add("screenings", {"shipment": self.job0["id"]}, 400, "find")
        self.assertEqual(self.extra(r)["state"], "blocked")
        self.use(self.supervisor, self.workspace)
        self.act(r, "reopen", {"evidence": "not independent"}, 400)
        self.use(self.owner, self.workspace)
        self.act(r, "reopen", {"evidence": "Disposition from original source"})
        self.advance("booked", self.job0)
        self.advance("loaded", self.job0, 400)
        renewed = self.case()
        self.resolve(renewed)
        self.approve(renewed)
        self.advance("loaded", self.job0)
        self.assertEqual(Screening.objects.count(), 2)

    def test_no_match_by_itself_cannot_clear_stop(self):
        self.policy(measure="stop")
        r = self.case()
        self.assertEqual(self.extra(r)["count"], 0)
        self.act(r, "submit", {"evidence": "Check"})
        self.apply(r, 400)
        self.advance("booked", self.job0)
        self.advance("loaded", self.job0, 400)

    def test_air_qualification_before_acceptance_and_uplift(self):
        self.setup_file()
        self.job0 = self.jobs[0]
        self.policy(air_proof=True)
        self.add("screenings", {"shipment": self.job0["id"]}, 400, "find")
        c = self.add(
            "air-credentials",
            dict(
                customer=self.customer["id"],
                shipper="Sail",
                issuer="Office",
                reference="K42",
                origin="PVG",
                valid_from=str(self.day - timedelta(days=5)),
                valid_until=self.expiry,
            ),
        )
        self.act(c, "verify", {"evidence": "Verified"})
        self.add("screenings", {"shipment": self.job0["id"], "credential": c["id"]}, 400, "find")
        self.act(
            self.file,
            "review",
            {"house": self.allocations[0]["house"], "credential": c["id"], "evidence": "Signed"},
        )
        order = self.book(
            [self.flight(at=-10, eta=-2)], recorded=True, confirmation="Carrier signed"
        )
        self.act(order, "pack", {"receipt": "Tally"})
        self.act(order, "receive", dict(at=self.t(-12), evidence="Gate"), 400)
        r = self.case(credential=c["id"])
        self.approve(r)
        self.act(order, "receive", dict(at=self.t(-12), evidence="Gate"))
        self.act(c, "withdraw", {"evidence": "Invalidated"})
        self.assertEqual(self.extra(r)["state"], "recheck")
        self.act(order, "depart", dict(at=self.t(-10), evidence="Lift"), 400)
        self.assertFalse(self.extra(r)["fresh"])

    def test_official_download_contract_and_corrupt_response(self):
        csv = (
            ",".join(CSL_KEYS)
            + "\nAgency,1,Marina,Harbor;Pier,Port,Test,https://example.test/agency\n"
        ).encode()

        def run(content, edition):
            with patch("ops.management.commands.sync_screening.fetch_csl", return_value=content):
                call_command(
                    "sync_screening",
                    "--workspace",
                    str(self.workspace.pk),
                    "--actor",
                    self.owner.username,
                    "--us-csl",
                    "--as-of",
                    str(self.day),
                    "--review-by",
                    self.expiry,
                    "--edition",
                    edition,
                    "--evidence",
                    "Test",
                    stdout=io.StringIO(),
                )

        run(csv, "1")
        release = ScreeningList.objects.get()
        self.assertTrue(release.fetched)
        duty = DutySpan.objects.get(
            workspace=self.workspace, resource="screeninglist", target=release.pk, until=None
        )
        self.assertIn(duty.capacity, ("review", "dispatch"))
        if duty.capacity == "review":
            self.assertNotEqual(duty.owner_id, release.author_id)
        self.assertEqual(release.state, "draft")
        self.assertEqual(len(index(self.workspace.pk, release.pk, release.checksum, "csl")[1]), 3)
        with self.assertRaises(CommandError):
            run(csv[:-12], "2")
        with self.assertRaises(CommandError):
            run(csv.replace(b"https://example.test/agency", b""), "3")
        self.assertEqual(ScreeningList.objects.count(), 1)

    def test_hs_scope_unknown_expiry_and_release(self):
        rule = self.policy(measure="permit", hs="4901")
        self.advance("booked", self.job0)
        self.advance("loaded", self.job0, 400)
        self.add("screenings", {"shipment": self.job0["id"]}, 400, "find")
        line = self.create(
            "cargo",
            dict(
                shipment=self.job0["id"],
                goods="Books",
                country="CN",
                packages=12,
                package_type="Carton",
                weight=120,
                volume="1.2",
            ),
        )
        self.advance("loaded", self.job0, 400)
        self.call("patch", f"cargo/{line['id']}", dict(hs_code="4901.99"), version=line["version"])
        r = self.case()
        self.act(r, "submit", dict(permit="Review ref", evidence="Owner"))
        self.apply(r)
        self.advance("loaded", self.job0)
        with patch(
            "ops.controls.service.timezone.localdate", return_value=self.day + timedelta(days=8)
        ):
            with self.assertRaises(ValidationError):
                guard(Shipment.objects.get())
        self.act(rule, "withdraw", {"evidence": "Superseded scope"})
        self.advance("cleared", self.job0, 400)
        self.use(self.supervisor, self.workspace)
        self.act(r, "dismiss", {"evidence": "No active scope"})
        self.advance("cleared", self.job0)
