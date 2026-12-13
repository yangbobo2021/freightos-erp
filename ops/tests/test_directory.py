# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Audit, Charge, Shipment

from .base import BusinessCase


def ref(org, site=None):
    return dict(
        id=org["id"],
        version=org["version"],
        **(dict(site=site["id"], site_version=site["version"]) if site else {}),
    )


class DirectoryTests(BusinessCase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate()
        self.org = self.create(
            "customers",
            dict(
                name="Harbour Light Co., Ltd.",
                country="GB",
                local_name="港灯实业",
                aliases=["Beacon Importers", "港灯集团"],
                segments=["Lamps", "Asia"],
                relations=["customer", "shipper"],
                registration="GB272",
                phone="020 7946 0018",
                locale="en-GB",
                address="London head office",
            ),
        )
        self.other = self.create(
            "customers",
            dict(
                name="Harbour Light Ltd",
                country="GB",
                segments=["lamps"],
                relations=["vendor", "carrier"],
            ),
        )
        self.site_data = dict(
            party=self.org["id"],
            label="London Dock",
            country="GB",
            place="GBLON",
            city="London",
            time_zone="Europe/London",
            address="Warehouse B",
            uses=["pickup", "invoice"],
            email="orders@example.org",
            postal="E1",
        )
        self.lane = dict(
            origin="GBLON", destination="CNSHA", equipment="40HQ", mode="ocean", direction="import"
        )
        self.job_data = dict(self.lane, customer=self.org["id"], quantity=1)
        self.product = dict(
            sku="LM-204",
            goods="Luminaire",
            translation="灯具",
            country="GB",
            category="general",
            hs_code="9405",
            package_type="CTN",
            length_cm="50",
            width_cm="40",
            height_cm="10",
        )
        self.cid = self.org["id"]
        self.path = f"customers/{self.cid}"

    def org_detail(self, o):
        return self.call("get", f"customers/{o['id']}/directory")

    def patch_org(self, o, status=200, **v):
        return self.call("patch", f"customers/{o['id']}", v, status, o["version"])

    def identify(self, source, keeper, status=200, decision="duplicate"):
        return self.call(
            "post",
            f"customers/{source['id']}/identify",
            dict(
                keeper=keeper["id"],
                keeper_version=keeper["version"],
                decision=decision,
                evidence="Registry and local desk checked",
            ),
            status,
            source["version"],
        )

    def test_group_hierarchy_aliases_international_phone_and_scope(self):
        self.assertEqual(self.org["international"], "+442079460018")
        self.assertEqual(sorted(self.org["relations"]), ["customer", "shipper"])
        self.assertEqual(self.call("get", "customers", dict(q="港灯集团"))["count"], 1)
        self.assertEqual(self.org_detail(self.org)["peers"][0]["id"], self.other["id"])
        self.assertEqual(self.org_detail(self.other)["peers"][0]["id"], self.cid)
        branch = self.patch_org(self.other, parent=self.cid)
        unit = self.create("customers", dict(name="Bright sales", parent=branch["id"]))
        self.assertEqual(self.org_detail(self.org)["children"][0]["id"], branch["id"])
        self.patch_org(self.org, 400, parent=unit["id"])
        self.patch_org(self.org, 400, active=False)
        self.patch_org(self.org, 400, phone="1234")
        self.patch_org(self.org, 400, country="ZZ")
        self.patch_org(self.org, 400, aliases=["灯", "灯"])
        self.patch_org(self.org, 400, relations=["owner"])
        self.patch_org(self.org, 400, relations=[])
        self.assertEqual(
            self.patch_org(self.org, phone="(202) 555-0109", phone_country="US")["international"],
            "+12025550109",
        )
        self.use(self.owner, self.remote)
        self.assertEqual(
            self.call("post", "directory/compare", dict(name=self.org["name"]))["results"], []
        )
        self.call("post", "customers", dict(name="Overseas", parent=self.cid), 400)
        self.call("get", self.path + "/directory", status=404)

    def test_identity_evidence_distinct_is_not_permanent_after_correction(self):
        compare = self.call(
            "post",
            "directory/compare",
            dict(
                name="ＨＡＲＢＯＵＲ LIGHT LIMITED",
                country="GB",
                registration="gb 272",
                phone="+44 20 7946 0018",
            ),
        )
        self.assertEqual(compare["results"][0]["id"], self.cid)
        self.assertEqual(
            set(compare["results"][0]["signals"]), {"similar", "registration", "phone"}
        )
        self.assertEqual(
            self.call("post", "directory/compare", dict(name="港灯集团"))["results"][0]["signals"],
            {"name": 100},
        )
        self.assertEqual(self.org_detail(self.org)["matches"][0]["id"], self.other["id"])
        self.identify(self.org, self.other, decision="distinct")
        self.assertFalse(self.org_detail(self.other)["matches"])
        self.assertEqual(self.call("get", self.path)["active"], True)
        self.identify(self.org, self.other, 409)
        current = self.call("get", self.path)
        self.patch_org(current, registration="GB-191")
        new = self.org_detail(self.other)
        self.assertFalse(new["decisions"][0]["current"])
        self.assertEqual(new["matches"][0]["id"], self.cid)

    def test_reversible_duplicate_preserves_history_and_prevents_chains(self):
        job = self.create("shipments", self.job_data)
        self.identify(self.org, self.other, 400)
        self.call(
            "post",
            f"shipments/{job['id']}/advance",
            dict(stage="cancelled", occurred_on=str(self.day), evidence="No space"),
            version=job["version"],
        )
        third = self.create("customers", dict(name="Lamps Worldwide"))
        self.use(self.member("ops"), self.workspace)
        self.identify(self.org, self.other, 403)
        self.use(self.owner, self.workspace)
        note = self.identify(self.org, self.other)
        stale = self.call("get", self.path)
        self.assertFalse(stale["active"])
        self.assertEqual(stale["duplicate_of"], self.other["id"])
        self.patch_org(stale, 400, active=True)
        self.call("post", "shipments", self.job_data, 400)
        current = self.call("get", f"customers/{self.other['id']}")
        self.identify(current, third, 400)
        self.identify(third, stale, 400)
        self.assertEqual(Shipment.objects.get().customer_id, self.cid)
        self.assertEqual(
            self.org_detail(self.org)["decisions"][0]["basis"]["left"]["name"], self.org["name"]
        )
        self.call(
            "post",
            self.path + "/revoke",
            dict(check=note["id"], check_version=1, evidence="Separate legal person"),
            version=stale["version"],
        )
        self.assertTrue(self.call("get", self.path)["active"])
        self.assertTrue(self.org_detail(self.org)["decisions"][0]["revoked"])
        self.assertEqual(Audit.objects.filter(action="revoke_identity").count(), 2)

    def test_distinct_registration_and_outstanding_account_are_not_merged(self):
        rival = self.patch_org(self.other, registration="GB-223")
        self.identify(self.org, rival, 400)
        vendor = self.create("customers", dict(name="Vendor"))
        job = self.create("shipments", self.job_data)
        charge = self.create(
            "charges",
            dict(
                shipment=job["id"],
                party="Vendor",
                references=dict(party=ref(vendor)),
                item="Service",
                amount="12",
                currency="EUR",
                direction="AP",
            ),
        )
        revised = self.patch_org(vendor, name="Vendor Ltd")
        self.identify(revised, rival, 400)
        self.assertEqual(self.call("get", f"charges/{charge['id']}")["party"], "Vendor")

    def test_lookup_retains_contact_snapshot_and_rejects_foreign_and_stale_choices(self):
        self.call("post", "sites", dict(self.site_data, place="CNSHA"), 400)
        self.call("post", "sites", dict(self.site_data, time_zone="Asia/Shanghai"), 400)
        self.call("post", "sites", dict(self.site_data, phone="882"), 400)
        site = self.create("sites", self.site_data)
        lookup = self.call("get", "directory/lookup", dict(key="shipper", q="London Dock"))
        choice = next(o for o in lookup if o.get("site"))["ref"]
        self.assertEqual(choice, ref(self.org, site))
        data = dict(self.job_data, references=dict(shipper=choice))
        job = self.create("shipments", data)
        self.assertEqual(job["shipper"], self.org["name"])
        self.call("post", "shipments", dict(data, shipper="Incorrect"), 400)
        self.call(
            "post", "shipments", dict(data, references=dict(consignee=ref(self.other, site))), 409
        )
        self.call("patch", f"sites/{site['id']}", dict(address="Changed"), version=1)
        self.call("post", "shipments", data, 409)
        old = self.call("get", f"shipments/{job['id']}")
        self.assertEqual(old["directory"]["shipper"]["site"]["address"], "Warehouse B")
        self.assertEqual(old["directory"]["shipper"]["site"]["version"], 1)
        self.use(self.owner, self.remote)
        self.assertEqual(self.call("get", "directory/lookup", dict(key="shipper", q="Harbour")), [])
        self.call("post", "shipments", data, 404)

    def test_product_scope_dimensions_and_per_job_review(self):
        common = self.create("products", self.product)
        self.call("post", "products", dict(self.product, sku="lm-204"), 409)
        self.call("post", "products", dict(self.product, sku="bad", length_cm="-1"), 400)
        item = self.create(
            "products",
            dict(self.product, customer=self.cid, category="cold", temp_min=0, temp_max=5),
        )
        self.assertEqual(len(self.call("get", "directory/lookup", dict(key="goods", q="灯具"))), 1)
        self.assertEqual(
            len(
                self.call("get", "directory/lookup", dict(key="goods", q="灯具", customer=self.cid))
            ),
            2,
        )
        self.call(
            "post",
            "shipments",
            dict(self.job_data, customer=self.other["id"], references=dict(goods=ref(item))),
            400,
        )
        job = self.create("shipments", dict(self.job_data, references=dict(goods=ref(item))))
        cargo = dict(
            shipment=job["id"], references=dict(goods=ref(item)), packages=10, weight="35.00"
        )
        self.call("post", "cargo", cargo, 400)
        line = self.create("cargo", dict(cargo, clearance_ref="Reviewed certificate"))
        self.assertEqual(
            (line["goods"], line["category"], line["volume"]), ("Luminaire", "cold", "0.200")
        )
        self.call("patch", f"products/{item['id']}", dict(active=False), version=1)
        self.call("post", "cargo", dict(cargo, clearance_ref="Certificate"), 409)
        self.assertEqual(
            self.call("get", f"cargo/{line['id']}")["directory"]["goods"]["id"], item["id"]
        )
        self.assertTrue(common["active"])

    def test_customer_change_cannot_carry_a_private_cargo_line_to_another_account(self):
        item = self.create("products", dict(self.product, customer=self.cid))
        job = self.create("shipments", self.job_data)
        self.create(
            "cargo",
            dict(shipment=job["id"], references=dict(goods=ref(item)), packages=2, weight="2.5"),
        )
        path = f"shipments/{job['id']}"
        version = self.call("get", path)["version"]
        problem = self.call("patch", path, dict(customer=self.other["id"]), 400, version)
        self.assertIn("专属货品", str(problem))
        self.assertEqual(self.call("get", path)["customer"], self.cid)

    def test_quote_rate_job_charge_and_bill_share_original_party_and_goods(self):
        site = self.create("sites", self.site_data)
        item = self.create("products", dict(self.product, customer=self.cid))
        base = dict(
            self.lane,
            buy="100",
            sell="140",
            valid_until=str(self.day + timedelta(days=10)),
            currency="GBP",
        )
        rate = self.create(
            "rates",
            dict(
                base,
                references=dict(carrier=ref(self.other)),
                valid_from=str(self.day),
                transit_days=9,
            ),
        )
        quote = self.create(
            "quotes",
            dict(
                base,
                rate=rate["id"],
                quantity=1,
                carrier=self.other["name"],
                references=dict(customer=ref(self.org, site), goods=ref(item)),
            ),
        )
        self.assertEqual(quote["directory"]["carrier"]["number"], self.other["number"])
        self.patch_org(
            self.org, name="Harbour International", terms_days=60, address="Another office"
        )
        self.call("patch", f"sites/{site['id']}", dict(address="Second"), version=1)
        key = f"quotes/{quote['id']}"
        amended = self.call("patch", key, dict(notes="Amended wording"), version=1)
        self.assertEqual(amended["customer_snapshot"]["name"], self.org["name"])
        self.call("post", key + "/review", dict(decision="approved"), version=2)
        job = self.create(key + "/accept", dict(evidence="Q mail"), version=3)
        fresh = self.call("get", f"shipments/{job['id']}")
        self.assertEqual(fresh["directory"]["consignee"]["site"]["address"], "Warehouse B")
        self.assertEqual(fresh["directory"]["goods"]["sku"], self.product["sku"])
        self.assertEqual(
            Charge.objects.get(direction="AP").directory["party"]["id"], self.other["id"]
        )
        ar = self.call("get", "bills/candidates", dict(direction="AR"))["results"][0]
        self.assertEqual(ar["party"], self.org["name"])
        self.assertIn("Warehouse B", ar["address"])
        self.assertEqual(ar["terms"], 30)
        self.assertEqual(self.call("get", key)["customer_snapshot"]["name"], self.org["name"])

    def test_consol_and_leg_with_carrier_snapshot_and_manual_detachment(self):
        carrier = ref(self.other)
        group = self.create(
            "consols",
            dict(
                origin="GBLON",
                destination="CNSHA",
                references=dict(carrier=carrier),
                voyage="Orchid",
                vessel="Coast",
                etd=str(self.day),
                eta=str(self.day),
            ),
        )
        self.assertEqual(group["carrier"], self.other["name"])
        job = self.create("shipments", self.job_data)
        instant = timezone.now()
        leg = self.create(
            "legs",
            dict(
                shipment=job["id"],
                sequence=1,
                mode="ocean",
                service="Primary",
                origin="GBLON",
                destination="CNSHA",
                references=dict(carrier=carrier),
                depart_at=instant.isoformat(),
                arrive_at=(instant + timedelta(days=1)).isoformat(),
            ),
        )
        self.assertEqual(leg["directory"]["carrier"]["id"], self.other["id"])
        updated = self.call("patch", f"legs/{leg['id']}", dict(carrier="Manual"), version=1)
        self.assertEqual(updated["directory"], {})

    def test_intake_identifies_exact_alias_or_site_and_keeps_ambiguous_work_unlinked(self):
        site = self.create("sites", self.site_data)
        msg = "空运进口 PVG 到 FRA，1 件"
        mail = self.create("inbox", dict(sender=site["email"], subject="Arrivals", body=msg))
        mail = self.call("get", f"inbox/{mail['id']}")
        self.assertEqual(mail["customer_matches"][0]["id"], self.cid)
        plan = self.create("briefs", dict(text="Beacon Importers " + msg))
        self.assertEqual(plan["brief"]["customer"]["id"], self.cid)
        self.create(
            "customers",
            dict(name="Another Importer", email=site["email"], aliases=["Beacon Importers"]),
        )
        plan = self.create("briefs", dict(text="Beacon Importers " + msg))
        self.assertFalse(plan["brief"]["customer"])
        plan = self.create("briefs", dict(source=mail["id"]))
        self.assertFalse(plan["brief"]["customer"])
