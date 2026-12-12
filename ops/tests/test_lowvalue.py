# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.entries.guards import guard, guard_step
from ops.lowvalue.assessment import COLUMNS, REPLIES
from ops.lowvalue.models import ParcelBatch, ParcelItem, ParcelMessage
from ops.lowvalue.programs import BATCH, LINES, PROG
from ops.models import Role, Shipment, Stage

from .customs import CustomsCase


def line(tracking, **kw):
    x = dict(
        tracking=tracking,
        order="O" + tracking,
        seller="SHOP",
        buyer="BUY-1",
        recipient="College",
        address="Library",
        tax_ref="Tax proof",
        item=1,
        description="Dictionary",
        origin="CN",
        hs="490199",
        units=1,
        gross=1,
        value=25,
        currency="GBP",
        control="standard",
    )
    x.update(kw)
    return ",".join(str(x[k]) for k in COLUMNS.split(","))


class LowValueTests(CustomsCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now().replace(microsecond=0)
        self.n = 0
        self.rule = dict(
            jurisdiction="GB",
            scheme="GB",
            mode="air",
            code="EXPRESS",
            edition="2026-A",
            source="Local conditions",
            authorization="Reviewed",
            channel="Agent A",
            currency="GBP",
            limit=55,
            aggregate="order",
            excluded="2201,9911",
            valid_from=self.date,
            valid_until=self.expiry,
            evidence="Local authority",
        )

    def t(self, h):
        return (self.now + timedelta(hours=h)).isoformat()

    def program(self, **kw):
        self.p = self.add(PROG, {**self.rule, **kw})
        self.review(self.p)

    def plan(self, j, rows, code=200, **kw):
        content = "\n".join([COLUMNS, *rows])
        out = self.add(
            BATCH,
            dict(
                shipment=j["id"],
                program=self.p["id"],
                applicable_on=self.date,
                original=content,
                **kw,
            ),
            code,
            "plan",
        )
        if code == 200:
            self.n += 1
            return dict(
                out["preview"]["options"][0]["values"],
                filer="Agent A",
                office="Office",
                cutoff=self.t(1),
                reference="B" + str(self.n),
                evidence="Manifest",
            )
        return out

    def make(self, j, rows, **kw):
        return self.add(BATCH, self.plan(j, rows, **kw))

    def detail(self, r):
        return ParcelBatch.objects.get(pk=r["id"])

    def event(self, r, action, at=-8, scope="single", tracking="", code=200, **kw):
        self.n += 1
        self.act(
            r,
            "event",
            dict(
                {
                    "action": action,
                    "scope": scope,
                    "tracking": tracking,
                    "reference": "RX",
                    "identifier": "M" + str(self.n),
                    "at": self.t(at),
                    "evidence": "Response 01",
                },
                **kw,
            ),
            code,
        )

    def message(self, r, data, code=200, m="REPLY"):
        self.act(
            r,
            "response",
            dict(original="\n".join([REPLIES, *data]), identifier=m, evidence="System reply"),
            code,
        )

    def verify(self, r, code=200):
        self.use(self.supervisor, self.workspace)
        self.act(r, "confirm", dict(authorized_at=self.t(-1), evidence="Authorized"), code)
        self.use(self.owner, self.workspace)

    def package(self, r, k, code=200):
        resp = self.client.get(f"/api{r['link']}/download/{k}/?version={self.view(r)['version']}")
        self.assertEqual(resp.status_code, code)
        return resp.json() if code == 200 else None

    def test_program_terms_and_full_only(self):
        self.add(PROG, dict(self.rule, jurisdiction="US", scheme="US"), 400)
        self.add(PROG, dict(self.rule, limit="1.001"), 400)
        self.add(PROG, dict(self.rule, excluded="INVALID"), 400)
        p = self.add(PROG, self.rule)
        self.act(p, "review", self.ok, 400)
        self.review(p)
        info = self.add(PROG, dict(jurisdiction="US", mode="air"), 200, "plan")
        self.assertEqual(info["preview"]["options"][0]["values"]["aggregate"], "full")
        self.program(edition="2", aggregate="full", limit=0)
        r = self.make(self.job(weight=1), [line("J")])
        self.assertEqual(self.extra(r)["treatments"], {"full": 1})
        self.use(self.member(Role.SALES), self.workspace)
        self.call("get", r["link"][1:], status=403)
        self.use(self.owner, self.remote)
        self.call("get", r["link"][1:], status=404)

    def test_mixed_currency_grouping_controls_and_rounding(self):
        self.program()
        j = self.job(packages=6, weight=7)
        rows = [
            line("A", value=5),
            line("A", item=2, value=10),
            line("B", value=48, order="OA", currency="USD"),
            line("C", control="excise"),
            line("D", order="OC"),
            line("E", tax_ref="", hs="220188"),
            line("F", value=56),
        ]
        self.plan(j, rows, 400)
        sheet = self.add(
            "exchange-rates",
            dict(
                series="FX",
                edition="T1",
                kind="customs",
                jurisdiction="GB",
                base="GBP",
                source="Verified rates",
                start=self.date,
                end=self.expiry,
                evidence="Official",
                rows=[dict(currency="USD", rate="1.20")],
            ),
        )
        self.review(sheet)
        r = self.make(j, rows, rates=sheet["id"])
        b = self.detail(r)
        self.assertEqual(self.extra(r)["treatments"], {"full": 4, "bulk": 2})
        keyed = {x.tracking: x for x in b.parcels.all()}
        self.assertEqual(keyed["B"].value, 40)
        self.assertEqual(keyed["A"].details["group_value"], "55.00")
        self.assertEqual(keyed["D"].flags, ["group"])
        self.assertEqual(keyed["E"].flags, ["code", "tax"])
        self.assertEqual(keyed["F"].flags, ["value"])
        x = dict(link=f"/work/{LINES}/{keyed['B'].pk}")
        self.use(self.broker, self.workspace)
        self.act(x, "divert", dict(evidence="Agency review"))
        self.assertEqual(self.extra(r)["treatments"], {"full": 6})
        self.review(r)
        self.assertEqual(self.package(r, "full")["count"], 6)
        self.package(r, "bulk", 404)

    def test_cross_batch_and_edited_input(self):
        self.program()
        j = self.job(weight=1)
        self.plan(j, [line("A", gross=2)], 400)
        self.plan(j, [line("A", hs="code")], 400)
        self.plan(j, [line("A"), line("A")], 400)
        self.plan(
            j, [line("A", gross="0.5"), line("A", item=2, recipient="Someone", gross="0.5")], 400
        )
        data = self.plan(j, [line("A")])
        self.add(BATCH, dict(data, original=data["original"].replace(",25,", ",24,")), 409)
        other = self.job(weight=1)
        v = self.plan(other, [line("B", order="OA")])
        r = self.add(BATCH, data)
        self.add(BATCH, v, 409)
        self.plan(other, [line("a")], 400)
        r2 = self.make(other, [line("B", order="OA")])
        self.assertEqual(self.detail(r2).parcels.get().flags, ["related"])
        self.review(r, result="decline")
        self.make(j, [line("A")])
        self.assertFalse(self.detail(r).parcels.get().entered)

    def test_atomic_mixed_receipts_hold_and_recheck(self):
        self.program()
        j = self.job(packages=3, weight=3)
        r = self.make(j, [line("A"), line("B"), line("C", control="unknown")])
        job = Shipment.objects.get(pk=j["id"])
        with self.assertRaises(ValidationError):
            guard_step(job, Stage.CANCELLED, self.today)
        self.package(r, "bulk", 404)
        self.review(r)
        self.assertEqual(self.package(r, "bulk")["count"], 2)
        self.event(r, "sent", scope="bulk")
        self.event(r, "filed", scope="full")
        values = [f"{k},released,R-{k},{self.t(-7)}," for k in "ABC"]
        self.message(r, values + [values[0]], 400)
        self.message(r, values + ["X,held,R-0," + self.t(-6) + ","], 400)
        self.assertEqual(ParcelMessage.objects.count(), 2)
        self.assertEqual(self.extra(r)["counts"], {"sent": 2, "filed": 1})
        self.message(r, values[:2] + ["C,query,QR," + self.t(-6) + ",Check code"])
        self.message(r, values, 400)
        self.event(r, "answered", -5, tracking="C", code=400)
        self.event(r, "answered", -5, tracking="C", note="Provided")
        self.event(r, "released", -4, tracking="C")
        with self.assertRaises(ValidationError):
            guard(job)
        self.act(r, "confirm", dict(authorized_at=self.t(-1), evidence="Own receipts"), 400)
        self.verify(r)
        guard(job)
        with self.assertRaises(ValidationError):
            guard(job, at=self.now - timedelta(hours=3))
        self.event(r, "held", -0.5, tracking="B")
        self.assertEqual(self.extra(r)["state"], "attention")
        with self.assertRaises(ValidationError):
            guard(job)
        self.assertEqual(len(self.package(r, "source")["receipts"]), 6)

    def test_diverted_parcel_must_be_refiled_and_all_prior_checks_held(self):
        self.program()
        j = self.job(weight=1)
        r = self.make(j, [line("A")])
        self.review(r)
        self.event(r, "sent", tracking="A")
        self.event(r, "refused", -6, tracking="A")
        self.event(r, "released", -5, tracking="A", code=400)
        self.event(r, "diverted", -5, tracking="A", note="Formal entry")
        self.assertEqual(self.package(r, "full")["count"], 1)
        self.event(r, "filed", -4, tracking="A")
        self.event(r, "released", -3, tracking="A")
        self.verify(r)
        self.assertEqual(self.extra(r)["state"], "verified")

    def test_five_thousand_parcels_whole_file_rollback(self):
        self.program()
        n = 5000
        j = self.job(packages=n, weight=n)
        rows = [line(str(i)) for i in range(n)]
        self.plan(j, rows + [line("5000")], 400)
        r = self.make(j, rows)
        self.assertEqual(ParcelItem.objects.count(), n)
        self.review(r)
        self.assertEqual(self.package(r, "bulk")["count"], n)
        self.event(r, "sent", scope="bulk")
        responses = [f"{i},released,AUTH-{i},{self.t(-3)}," for i in range(n)]
        self.message(r, responses[:-1] + [responses[0]], 400)
        self.assertEqual(self.extra(r)["counts"], {"sent": n})
        self.message(r, responses)
        self.verify(r)
        self.assertEqual(self.extra(r)["counts"], {"released": n})
        self.assertEqual(
            self.call("get", f"work/{LINES}", dict(batch=r["id"], state="released"))["count"], n
        )

    def test_priority_uses_verified_local_evidence_and_is_internal(self):
        self.program()
        count = 6
        old = self.make(
            self.job(packages=count, weight=count), [line(str(i)) for i in range(count)]
        )
        self.review(old)
        self.event(old, "sent", scope="bulk")
        for i in range(3):
            self.event(old, "query", -7, tracking=str(i))
        self.message(old, [f"{i},released,AUTH-{i},{self.t(-3)}," for i in range(count)])
        before = self.plan(self.job(weight=1), [line("Z", value=2)])
        self.verify(old)
        self.add(BATCH, before, 409)
        r = self.make(
            self.job(packages=2, weight=2), [line("Z", value=2), line("Y", value=2, origin="IT")]
        )
        candidates = self.call("get", "work/" + LINES, {"batch": r["id"], "priority": 1})
        self.assertEqual(candidates["count"], 1)
        x = {"link": f"/work/{LINES}/{candidates['rows'][0]['id']}"}
        hint = self.extra(x)["review"]["hints"][0]
        self.assertEqual(hint["reasons"], ["lower", "exceptions"])
        self.assertEqual(hint["bad"], 3)
        self.assertEqual(hint["median"], "25")
        self.assertEqual(self.extra(x)["treatment"], "bulk")
        self.review(r)
        self.assertNotIn("review", self.package(r, "bulk")["parcels"][0])
