# SPDX-FileCopyrightText: 2026 yangbobo2021
from uuid import uuid4

from ops.models import Enquiry, Role
from ops.portal.models import ClientRate

from .contracts import ContractCase
from .portal import ClientTools, PortalCase
from .test_correspondence import upload


class PortalInquiry(PortalCase):
    def setUp(self):
        super().setUp()
        self.enter(permissions=["quotes"])
        self.data = dict(
            subject="空运出口 PVG - FRA",
            body="普货 1 x LOOSE\n品名：展示样品\n毛重：100 kg",
            sender="staff@example.org",
        )

    def mail(self, data=None):
        reply = self.post("inquiries", data or self.data, format="multipart")
        return "inquiries/" + str(reply["id"]), "inbox/" + str(reply["id"])

    def ask(self, office, message="Confirm the weight", code=200):
        item = self.call("get", office)
        return self.call("post", office + "/ask", dict(message=message), code, item["version"])

    def test_client_packing_totals_before_submission_and_desk_review(self):
        def contents():
            return dict(
                self.data,
                file=[
                    upload(
                        "packing.csv",
                        "Goods,Packages,Gross weight per package kg,CBM\nA,3,20,.450\nB,2,20,.300\nTotal,5,100,.750",
                    )
                ],
            )

        preview = self.post("inquiries/preview", contents(), 200, format="multipart")
        self.assertEqual(preview["fields"]["packages"], "5")
        self.assertEqual(preview["fields"]["volume"], "0.750")
        self.assertFalse(preview["conflicts"])
        self.assertFalse(Enquiry.objects.exists())
        client, desk = self.mail(contents())
        item = self.call("get", desk)
        grid = item["attachments"][0]["loadsheet"]
        self.assertTrue(grid["usable"])
        payload = dict(fields=item["fields"], sheet_note="Verified directly with the sender")
        self.call("post", desk + "/review", payload, 400, item["version"])
        self.call(
            "post",
            desk + "/review",
            dict(payload, checked_sheets=[grid["digest"]]),
            200,
            item["version"],
        )
        customer = self.retrieve(client)
        self.assertEqual(customer["status"], "reviewed")
        self.assertNotIn(payload["sheet_note"], str(customer))

    def test_preflight_without_persisting_and_separation_of_internal_mail(self):
        def contents():
            return dict(self.data, file=[upload("update.txt", "Weight: 90 kg")])

        data = self.post("inquiries/preview", contents(), 200, format="multipart")
        self.assertEqual(data["fields"]["origin"], "CNPVG")
        self.assertIn("weight", data["conflicts"])
        self.assertIn("volume", data["missing"])
        self.assertFalse(Enquiry.objects.exists())
        portal, office = self.mail(contents())
        first = self.call("get", office)
        self.assertEqual(first["sender"], "")
        self.assertEqual(first["state"], "new")
        self.assertEqual(first["customer"], self.owner_org["id"])
        self.assertIn("毛重", first["client"]["suggestion"]["zh"])
        self.post("inquiries", contents(), 409, format="multipart")
        self.assertEqual(self.retrieve("inquiries?q=FRA")["count"], 1)
        for customer in (None, self.other["id"]):
            self.call(
                "post",
                office + "/review",
                dict(customer=customer, fields=first["fields"], confirmed=["weight"]),
                400,
                first["version"],
            )
        self.call(
            "post",
            office + "/reply",
            dict(
                evidence="Internal note",
                subject="Agent transcript",
                body="Do not share",
                file=[upload("staff.txt", "Internal")],
            ),
            200,
            first["version"],
            format="multipart",
        )
        current = self.retrieve(portal)
        self.assertEqual(len(current["files"]), 1)
        self.assertEqual(current["replies"], [])
        self.assertNotIn("Internal", str(current))
        hidden = Enquiry.objects.get().attachments.get(filename="staff.txt")
        self.retrieve(f"{portal}/files/{hidden.pk}", 404)
        self.post(
            portal,
            dict(self.data, replaces=[hidden.pk], file=[upload("new.txt", "revised")]),
            400,
            version=current["version"],
            format="multipart",
        )
        self.enter(username="second@example.org", permissions=["quotes"])
        self.retrieve(portal, 404)
        self.assertEqual(self.retrieve("inquiries")["count"], 0)

    def test_staff_questions_corrections_replacement_and_quote_staleness(self):
        portal, office = self.mail(dict(self.data, file=[upload("old.txt", "Volume: 1.2")]))
        first = self.call("get", office)
        review = self.call(
            "post",
            office + "/review",
            dict(customer=self.owner_org["id"], fields=first["fields"]),
            200,
            first["version"],
        )
        quote = self.create(
            "quotes",
            dict(
                mode="air",
                direction="export",
                origin="CNPVG",
                destination="DEFRA",
                category="general",
                equipment="LOOSE",
                currency="USD",
                basis="chargeable",
                valid_until=self.date(14),
                sell="4.2",
                buy="2.3",
                carrier="Sun",
                quantity=1,
                customer=self.owner_org["id"],
                enquiry=first["id"],
                enquiry_version=review["version"],
            ),
        )
        old = self.retrieve(portal)
        self.assertNotIn(quote["number"], str(old))
        self.ask(office)
        self.ask(office, code=400)
        self.ask(office, "Please confirm the volume")
        self.post(portal, dict(self.data), 409, version=old["version"])
        row = self.retrieve(portal)
        self.assertEqual(row["status"], "action")
        self.assertEqual(len(row["questions"]), 2)
        key = str(uuid4())

        def new():
            return dict(
                subject="Volume correction",
                body="Volume: 3.8",
                file=[upload("new.txt", "Volume: 3.8")],
                replaces=[row["files"][0]["id"]],
                answers=[row["questions"][0]["id"]],
            )

        self.post(
            portal, dict(new(), answers=[999999]), 400, version=row["version"], format="multipart"
        )
        self.post(portal, new(), 200, version=row["version"], format="multipart", key=key)
        self.post(portal, new(), 200, version=row["version"], format="multipart", key=key)
        latest = self.retrieve(portal)
        self.assertEqual(latest["status"], "action")
        self.assertEqual([bool(x["answered"]) for x in latest["questions"]], [True, False])
        self.assertEqual([x["current"] for x in latest["files"]], [False, True])
        self.assertEqual(
            self.retrieve(portal + "/files/" + str(row["files"][0]["id"])), b"Volume: 1.2"
        )
        staff = self.call("get", office)
        self.assertEqual(staff["state"], "new")
        self.assertIsNone(staff["reviewed_by"])
        self.assertEqual(staff["replies"][0]["portal"], self.access["id"])
        self.assertIsNone(staff["replies"][0]["received_by"])
        self.assertEqual(staff["outdated"][0]["id"], quote["id"])
        self.post(
            portal,
            dict(subject="Confirmed", body="100 kg", answers=[row["questions"][1]["id"]]),
            200,
            version=latest["version"],
        )
        self.assertEqual(self.retrieve("inquiries?view=action")["count"], 0)
        self.call(
            "post", f"quotes/{quote['id']}/review", dict(decision="approved"), 409, quote["version"]
        )

    def test_deactivated_grant_and_archive_block_new_replies(self):
        portal, office = self.mail()
        self.login(self.member(Role.FINANCE))
        self.ask(office, code=403)
        self.login()
        self.call("post", office + "/archive", dict(reason="Private archive detail"), 200, 1)
        item = self.retrieve(portal)
        self.assertEqual(item["status"], "archived")
        self.assertNotIn("Private archive", str(item))
        self.post(portal, self.data, 400, version=item["version"])
        self.ask(office, code=400)
        self.grant(self.access, "revoke")
        self.retrieve(portal, 403)


class LinkedInquiry(ClientTools, ContractCase):
    def test_quote_request_checks_current_tariff_and_carries_selected_route(self):
        self.enter(self.client_org, permissions=["quotes"])
        quota = self.quota(self.pool(), self.client_org)
        self.tariff(quota)
        self.act(
            quota,
            "share",
            dict(
                contact=self.access["id"],
                until=self.date(20),
                terms="Port to port",
                evidence="Signed",
            ),
        )
        r = ClientRate.objects.get()
        data = dict(subject="Customer cargo", body="4 units of stock", price=r.pk)
        result = self.post("inquiries/preview", data, 200)
        self.assertEqual(result["fields"]["destination"], "DEHAM")
        row = self.post("inquiries", data)
        self.assertEqual(
            self.call("get", f"inbox/{row['id']}")["client"]["price"], r.tariff.rate.number
        )
        self.act(quota, "unshare", dict(grant=r.pk, evidence="Withdrawn"))
        self.post("inquiries", dict(data, subject="Other cargo"), 404)
