# SPDX-FileCopyrightText: 2026 yangbobo2021
from email import policy
from email.parser import BytesParser

from django.utils import timezone

from ops.dispatches.models import DispatchEdition
from ops.models import Document, Role, Task
from ops.teamwork.access import requirements

from .boundary import watch_operations
from .test_station import StationCase
from .trade import TradeCase

SLUG = "dispatch-notices"


class DispatchCase(TradeCase):
    def setUp(self):
        super().setUp()
        self.client_org = self.create(
            "customers",
            dict(
                name="Ever Lamps", email="buyer@example.org", country="DE", notes="PRIVATE CONTACT"
            ),
        )
        self.agent = self.create(
            "customers",
            dict(
                name="North Sea Agent",
                relations=["agent"],
                email="agent@example.org",
                locale="en-GB",
            ),
        )
        self.desk = self.member(Role.SERVICE)

    def booked(self):
        j = self.job(
            customer=self.client_org["id"],
            consol=self.service["id"],
            booking="NOT A PUBLIC CODE",
            reference="CLIENT-PO",
            notes="COST CONFIDENTIAL",
        )
        self.advance(j, "booked")
        return j

    def prepare(self, j, code=200, **kw):
        return self.add(SLUG, dict(shipment=j["id"], **kw), code, op="prepare")

    def plan(self, j, **kw):
        return self.prepare(j, **kw)["preview"]["options"][0]["values"]

    def draft(self, p, code=201, **kw):
        return self.add(
            SLUG, dict({**p, "authority": "Written permission", "due": self.date(1)}, **kw), code
        )

    def review(self, n, code=200, *, as_user=None, result="approve"):
        version = self.view(n)["version"]
        self.login(as_user or self.manager)
        self.act(
            n,
            "review",
            dict(decision=result, evidence="Verified identity, scope and content"),
            code,
            version,
        )
        self.login()

    def sent(self, n, code=200, **kw):
        self.act(
            n,
            "send",
            dict(
                {
                    "channel": "email",
                    "at": timezone.now().isoformat(),
                    "reference": "MSG" + self.serial(),
                    "evidence": "Mailbox trace",
                },
                **kw,
            ),
            code,
        )

    def confirm(self, n, kind="confirm", code=200):
        self.act(
            n,
            "answer",
            dict(kind=kind, at=timezone.now().isoformat(), evidence="Ack by desk"),
            code,
        )

    def copy(self, n, code=200):
        response = self.client.get(
            "/api" + n["link"] + "/download/email/", dict(version=self.view(n)["version"])
        )
        self.assertEqual(response.status_code, code)
        if code == 200:
            return BytesParser(policy=policy.default).parsebytes(response.content)

    def documents(self, j, kind="invoice"):
        p = self.packet(j, recipient=self.client_org["name"], medium="electronic", purpose="trade")
        doc = self.document(j, kind)
        self.act(
            p,
            "list",
            dict(
                items=[dict(name="PRIVATE LABEL", kind=kind, document=doc["id"])],
                evidence="Authorized file",
            ),
        )
        self.submit(p)
        return p, doc

    def edition(self, n):
        return DispatchEdition.objects.filter(notice_id=n["id"]).first()


class NoticeTests(DispatchCase):
    def test_intent_and_one_recipient_only(self):
        j = self.booked()
        second = self.create(
            "customers", dict(name="Siena Books", country="DE", email="books@example.org")
        )
        partner = self.create(
            "customers",
            dict(
                name="South desk", relations=["agent"], email="partner@example.org", locale="en-GB"
            ),
        )
        other = self.job(
            customer=second["id"],
            consol=self.service["id"],
            booking="SECRET",
            notes="STAFF ONLY",
            reference="BOOKS-94",
            shipper="Siena Source",
            goods="Books",
        )
        self.advance(other, "booked")
        suggestion = self.plan(j, instruction="请准备运输预报，内部利润 PRIVATE")
        n = self.draft(suggestion, reply=True, addition="Please call us.")
        self.assertEqual(self.extra(n)["topic"], "alert")
        self.assertEqual(self.extra(n)["lang"], "en")
        self.assertEqual(
            requirements(Task.objects.get(work_link=n["link"], completed_at=None)).operation,
            "review",
        )
        self.copy(n, 404)
        self.review(n, 403, as_user=self.owner)
        self.review(n, 403, as_user=self.member(Role.FINANCE))
        self.review(n, as_user=self.desk)
        m = self.copy(n)
        self.assertEqual(str(m["To"]), self.client_org["email"])
        self.assertEqual(m["X-Unsent"], "1")
        body = m.get_content()
        for text in [
            other["hbl"],
            self.service["mbl"],
            "COST",
            "NOT A PUBLIC",
            "PRIVATE",
            "Written permission",
            j["shipper"],
        ]:
            self.assertNotIn(text, body)
        for text in [j["hbl"], "CLIENT-PO", "Pre-alert", "Please call us."]:
            self.assertIn(text, str(m["Subject"]) + body)
        self.assertIsNone(self.edition(n).sent_at)
        self.sent(n, 400, at=self.when(-1))
        self.sent(n)
        self.confirm(n)
        self.assertEqual(self.extra(n)["state"], "confirmed")
        self.copy(n, 404)
        self.assertFalse(Task.objects.filter(work_link=n["link"], completed_at=None).exists())
        n2 = self.draft(self.plan(j, agent=self.agent["id"]))
        body = self.edition(n2).text
        for text in [j["hbl"], self.service["mbl"], j["shipper"], j["goods"]]:
            self.assertIn(text, body)
        self.assertNotIn("CLIENT-PO", body)
        self.assertNotIn(other["hbl"], body)
        self.assertEqual(self.prepare(j, topic="arrival")["preview"]["options"], [])
        suggestion = self.plan(other, instruction="请准备运输预报，内部利润 STAFF ONLY")
        second_notice = self.draft(suggestion, reply=True, addition="Call the bookstore.")
        other_agent = self.draft(self.plan(other, agent=partner["id"]))
        for notice in (second_notice, n2, other_agent):
            self.copy(notice, 404)
            self.review(notice, as_user=self.desk)
        for shipment, customer, agency, client_mail, agent_mail, extra, sibling in [
            (j, self.client_org, self.agent, m, self.copy(n2), "Please call us.", other),
            (
                other,
                second,
                partner,
                self.copy(second_notice),
                self.copy(other_agent),
                "Call the bookstore.",
                j,
            ),
        ]:
            for mail, party in ((client_mail, customer), (agent_mail, agency)):
                self.assertEqual([a.addr_spec for a in mail["To"].addresses], [party["email"]])
                self.assertIsNone(mail["Cc"])
                self.assertIsNone(mail["Bcc"])
                self.assertEqual(mail["X-Unsent"], "1")
                public = str(mail["Subject"]) + mail.get_content()
                self.assertIn(shipment["hbl"], public)
                for private in (
                    sibling["hbl"],
                    sibling["reference"],
                    sibling["shipper"],
                    "NOT A PUBLIC CODE",
                    "COST CONFIDENTIAL",
                    "SECRET",
                    "STAFF ONLY",
                    "PRIVATE",
                    "Written permission",
                ):
                    self.assertNotIn(private, public)
            client_body = client_mail.get_content()
            self.assertIn(shipment["reference"], client_body)
            self.assertIn(extra, client_body)
            self.assertNotIn(self.service["mbl"], client_body)
            self.assertNotIn(shipment["shipper"], client_body)
            agent_body = agent_mail.get_content()
            for field in (self.service["mbl"], shipment["shipper"], shipment["goods"]):
                self.assertIn(field, agent_body)
            self.assertNotIn(shipment["reference"], agent_body)
            self.assertNotIn(extra, agent_body)
        self.assertTrue(
            all(self.edition(note).sent_at is None for note in (second_notice, n2, other_agent))
        )

    def test_pack_requires_scope_and_tracks_each_item_separately(self):
        j = self.booked()
        p, doc = self.documents(j)
        self.prepare(j, 400, agent=self.agent["id"], pack=p["id"])
        self.prepare(self.booked(), 400, pack=p["id"])
        self.prepare(j, 400, agent=self.owner_org["id"])
        n = self.draft(self.plan(j, topic="documents", pack=p["id"]), reply=True)
        self.review(n)
        message = self.copy(n)
        f = list(message.iter_attachments())
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].get_filename(), "invoice-01.txt")
        self.assertNotIn("PRIVATE", message.as_string())
        self.assertEqual(
            f[0].get_payload(decode=True), bytes(Document.objects.get(pk=doc["id"]).data)
        )
        self.sent(n)
        self.confirm(n)
        self.assertEqual(self.extra(p)["state"], "sent")
        item = str(self.extra(p)["items"][0]["id"])
        self.act(
            p,
            "receive",
            dict(
                at=timezone.now().isoformat(),
                items=[dict(item=item, state="accepted", receipt="Matched file")],
            ),
        )
        self.assertEqual(self.extra(p)["state"], "complete")
        p2, _ = self.documents(j, "mbl")
        self.prepare(j, 400, pack=p2["id"])

    def test_changed_address_invalidates_review_and_delivery_is_a_new_edition(self):
        j = self.booked()
        request = self.plan(j, topic="confirm")
        n = self.draft(request)
        self.draft(request, 409)
        self.review(n)
        o = self.client_org
        self.call(
            "patch",
            f"customers/{o['id']}",
            dict(email="replacement@example.org"),
            200,
            o["version"],
        )
        self.copy(n, 404)
        self.assertEqual(self.extra(n)["state"], "change")
        data = self.act(n, "replan")["preview"]["options"][0]["values"]
        self.act(n, "amend", dict(data, due=self.date(), authority="Verified updated address"))
        self.review(n)
        self.assertEqual(str(self.copy(n)["To"]), "replacement@example.org")
        self.sent(n)
        self.confirm(n, "bounce")
        self.assertEqual(self.extra(n)["state"], "change")
        self.assertEqual(self.extra(n)["revision"], 2)
        self.assertEqual(
            DispatchEdition.objects.get(revision=1).basis["recipient"]["email"], o["email"]
        )
        self.act(n, "void", dict(evidence="Customer moved to another contact"))

    def test_replaced_pack_obsolete_text_and_corrupt_attachment_cannot_be_used(self):
        j = self.booked()
        p, doc = self.documents(j)
        n = self.draft(self.plan(j, pack=p["id"]))
        self.review(n)
        Document.objects.filter(pk=doc["id"]).update(
            data=b"x" * len(Document.objects.get(pk=doc["id"]).data)
        )
        self.copy(n, 409)
        self.sent(n, 409)
        self.assertIsNone(self.edition(n).sent_at)
        self.assertEqual(self.extra(p)["state"], "ready")
        self.call(
            "post", f"documents/{doc['id']}/archive", dict(reason="Superseded"), 200, doc["version"]
        )
        self.copy(n, 404)
        self.assertEqual(self.extra(n)["state"], "change")
        n2 = self.draft(self.plan(j, topic="progress"))
        self.review(n2)
        self.advance(j, "loaded")
        self.copy(n2, 404)
        self.assertEqual(self.extra(n2)["state"], "change")

    def test_change_task_and_delivery_receipt_are_distinct(self):
        self.assertFalse(self.workspace.extensions or self.workspace.retained_extensions)
        touched, operators = watch_operations(self)
        jobs = [self.booked()]
        partner = self.create(
            "customers", dict(name="Harbor Parts", email="parts@example.org", country="DE")
        )
        other = self.job(
            customer=partner["id"],
            consol=self.service["id"],
            booking="OTHER BOOKING",
            reference="PARTS-PO",
        )
        self.advance(other, "booked")
        jobs.append(other)
        self.assertNotEqual(jobs[0]["hbl"], other["hbl"])
        parties = [self.client_org, partner]

        def message(i, n, eta, old):
            mail = self.copy(n)
            self.assertEqual(str(mail["To"]), parties[i]["email"])
            body = mail.get_content()
            self.assertIn(jobs[i]["hbl"], body)
            self.assertIn(self.date(eta), body)
            self.assertNotIn(self.date(old), body)
            self.assertNotIn("Private", body)
            self.assertNotIn(jobs[1 - i]["hbl"], body)
            self.assertNotIn(parties[1 - i]["email"], str(mail))
            self.assertNotIn(parties[1 - i]["name"], body)
            self.assertNotIn(jobs[1 - i]["reference"], body)

        def change(eta, version):
            payload = dict(
                consol=self.service["id"],
                notice=f"MBL: {self.service['mbl']}\nRevised ETA: {self.date(eta)}\nPrivate reason",
            )
            plan = self.call("post", "schedule/preview", payload, version=version)
            updates = self.create(
                "schedule", dict(payload, signature=plan["signature"]), version=version
            )["tasks"]
            self.assertCountEqual([t["shipment"] for t in updates], [j["number"] for j in jobs])
            keys = {t["shipment"]: t["id"] for t in updates}
            for job in jobs:
                task = Task.objects.get(pk=keys[job["number"]])
                self.assertEqual(task.shipment_id, job["id"])
                self.assertIsNone(task.completed_at)
            return [keys[j["number"]] for j in jobs]

        initial = change(15, 1)
        notices = []
        for i, j in enumerate(jobs):
            n = self.draft(self.plan(j))
            self.assertEqual(self.extra(n)["topic"], "change")
            self.review(n)
            message(i, n, 15, 17)
            notices.append(n)
        current = change(17, 2)
        self.assertEqual(len(set(initial + current)), 4)
        for t in initial:
            superseded = Task.objects.get(pk=t)
            self.assertIsNotNone(superseded.completed_at)
            self.assertIn("Superseded", superseded.resolution)
        for i, n in enumerate(notices):
            self.assertEqual(self.extra(n)["state"], "change")
            values = self.act(n, "replan")["preview"]["options"][0]["values"]
            self.act(
                n, "amend", dict(values, due=self.date(1), authority="Revised schedule", reply=True)
            )
            self.review(n)
            message(i, n, 17, 15)
        for i, n in enumerate(notices):
            self.assertEqual(self.extra(n)["state"], "ready")
            self.assertIsNone(Task.objects.get(pk=current[i]).completed_at)
            self.sent(n, finish=True)
            task = Task.objects.get(pk=current[i])
            self.assertIsNotNone(task.completed_at)
            self.assertIn(n["number"], task.resolution)
            self.assertEqual(self.extra(n)["state"], "sent")
            if i == 0:
                self.assertIsNone(Task.objects.get(pk=current[1]).completed_at)
                self.assertEqual(self.extra(notices[1])["state"], "ready")
            self.confirm(n)
            self.assertEqual(self.extra(n)["state"], "confirmed")
        self.assertTrue({"ops_shipment", "ops_dispatchnotice"} <= touched)
        self.assertFalse(touched & operators, touched & operators)

    def test_scoped_intent_address_and_confirmed_language_history(self):
        j = self.booked()
        site = self.create(
            "sites",
            dict(
                party=self.client_org["id"],
                label="Dock",
                country="DE",
                place="DEHAM",
                city="Hamburg",
                time_zone="Europe/Berlin",
                uses=["pickup"],
                address="22 North",
                email="dock@example.org",
            ),
        )
        self.prepare(j, 400, agent=self.agent["id"], site=site["id"])
        p = self.plan(j, site=site["id"], language="zh")
        self.login(self.desk)
        self.draft(p, 400)
        self.login()
        n = self.draft(p)
        self.review(n)
        self.assertEqual(str(self.copy(n)["To"]), site["email"])
        self.sent(n)
        second = self.booked()
        opt = self.plan(second, topic="progress")
        n2 = self.draft(opt)
        self.assertEqual(self.extra(n2)["lang"], "en")
        self.confirm(n)
        n3 = self.draft(self.plan(self.booked(), topic="progress"))
        self.assertEqual(self.extra(n3)["lang"], "zh")
        self.assertEqual(self.edition(n3).suggestion["history_count"], 1)
        self.assertFalse(self.prepare(j, topic="arrival")["preview"]["options"])
        self.assertFalse(self.prepare(j, topic="delivery")["preview"]["options"])

    def test_draft_is_bound_to_edition_and_delivery_requires_evidence(self):
        j = self.booked()
        p = self.plan(j, topic="progress")
        self.patch(j, reference="NewPO")
        self.draft(p, 409)
        n = self.draft(self.plan(j, topic="confirm"))
        self.review(n, result="reject")
        self.copy(n, 404)
        self.sent(n, 400)
        self.act(n, "void", dict(evidence="Obsolete"))
        self.advance(j, "loaded")
        self.advance(j, "cleared")
        self.advance(j, "departed")
        self.advance(j, "arrived")
        n = self.draft(self.plan(j))
        self.assertEqual(self.extra(n)["topic"], "arrival")
        self.assertIn("separately", self.edition(n).text)
        self.advance(j, "delivered")
        self.act(n, "void", dict(evidence="Outdated"))
        n = self.draft(self.plan(j), reply=True)
        self.assertEqual(self.extra(n)["topic"], "delivery")
        self.review(n)
        self.sent(n)
        self.advance(j, "closed", 400)
        self.confirm(n)
        self.advance(j, "closed")


class AirNotices(StationCase):
    def test_only_confirmed_sectors_for_this_house_enter_an_air_prealert(self):
        self.inbound(pair=True)
        self.review()
        j = self.jobs[0]
        self.advance("booked", j, at=-19)
        option = self.add(
            SLUG, dict(shipment=j["id"], topic="alert", language="en"), 200, op="prepare"
        )["preview"]["options"][0]
        preview = str(option["sections"])
        self.assertIn("12 pcs", preview)
        self.assertIn("PA-770", preview)
        self.assertIn("+0800", preview)
        self.assertNotIn("PA-771", preview)
        self.assertNotIn("24 pcs", preview)
