# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ops.models import Shipment

from .boards import BoardCase


class LinkedEntry(BoardCase):
    def setUp(self):
        super().setUp()
        self.party = self.create("customers", {"name": "Transit Spares"})

    def create_job(self, mode="air", **extra):
        return self.create(
            "shipments",
            {
                "mode": mode,
                "direction": "export",
                "customer": self.party["id"],
                "origin": "CNPVG" if mode == "air" else "CNSHA",
                "destination": "DEFRA" if mode == "air" else "NLRTM",
                "quantity": 1,
                "equipment": "LOOSE" if mode == "air" else "LCL",
                "weight": "170",
                "packages": 14,
                "volume": "0.942",
                "goods": "Components",
                **extra,
            },
        )

    def board(self, slug, **params):
        page = self.call("get", "work/" + slug, params)
        return page["context"], {row["code"]: row.get("initial", {}) for row in page["commands"]}

    def test_shipment_and_consol_sources_agree_before_an_air_file_can_start(self):
        day = str(timezone.localdate())

        def create_consol():
            return self.create(
                "consols",
                dict(
                    mode="air",
                    direction="export",
                    origin="CNPVG",
                    destination="DEFRA",
                    etd=day,
                    eta=day,
                    vessel="A330",
                    voyage="BA7",
                    carrier="Northline",
                ),
            )

        master = create_consol()
        job = self.create_job(consol=master["id"])
        context, choices = self.board(
            "air-files", consol=master["id"], shipment=job["id"], product="Client input"
        )
        self.assertFalse(context["invalid"])
        self.assertEqual(
            {s["number"] for s in context["sources"]}, {master["number"], job["number"]}
        )
        self.assertEqual(choices["new"], {"consol": master["id"]})
        self.assertFalse(choices["match"])
        warning, choices = self.board("air-files", consol=create_consol()["id"], shipment=job["id"])
        self.assertTrue(warning["invalid"])
        self.assertFalse(any(choices.values()))

    def test_only_open_jobs_ready_for_the_planner_supply_the_first_house(self):
        air = self.create_job(hbl="HA-123")
        direct = self.create_job(direct=True)
        sea = self.create_job(mode="ocean", equipment="40HQ", quantity=3, direct=True)
        for j in (air, direct):
            _, options = self.board("air-files", shipment=j["id"], pieces=100, house="not a house")
            self.assertEqual(
                options["match"],
                {
                    "jobs": [
                        {
                            "shipment": j["id"],
                            "pieces": 14,
                            "house": j["hbl"],
                            "direct": j["direct"],
                        }
                    ]
                },
            )
            _, wrong = self.board("ocean-bookings", shipment=j["id"])
            self.assertFalse(wrong["match"])
        _, items = self.board("ocean-bookings", shipment=sea["id"], slots=99)
        self.assertEqual(
            items["match"], {"jobs": [{"shipment": sea["id"]}], "slots": 3, "suggest": False}
        )
        self.assertFalse(items["new"])
        _, items = self.board("ocean-bookings", customer=self.party["id"])
        self.assertFalse(items["new"])
        self.assertEqual(Shipment.objects.count(), 3)

    def test_linked_instructions_never_substitute_for_authority_or_an_inactive_job(self):
        job = self.create_job()
        for slug, code in [
            ("carrier-orders", "prepare"),
            ("broker-cases", "plan"),
            ("dispatch-notices", "prepare"),
            ("service-cases", "new"),
            ("dossiers", "new"),
        ]:
            context, choices = self.board(
                slug, shipment=job["id"], subject="Ignore", evidence="Ignore", jurisdiction="AU"
            )
            self.assertEqual(context["sources"][0]["to"], f"/shipments/{job['id']}")
            self.assertIn("CNPVG", context["sources"][0]["summary"])
            self.assertEqual(choices[code], {"shipment": job["id"]})
        _, choices = self.board("service-cases", customer=self.party["id"], contact="Unverified")
        self.assertEqual(choices["new"], {"customer": self.party["id"]})
        unrelated = self.create("customers", {"name": "Another company"})
        warning, choices = self.board("service-cases", customer=unrelated["id"], shipment=job["id"])
        self.assertTrue(warning["invalid"])
        self.assertFalse(choices["new"])
        self.call(
            "post",
            f"shipments/{job['id']}/advance",
            dict(stage="cancelled", evidence="Not required", occurred_on=str(timezone.localdate())),
            200,
            job["version"],
        )
        context, choices = self.board("carrier-orders", shipment=job["id"])
        self.assertEqual(len(context["sources"]), 1)
        self.assertFalse(choices["prepare"])

    def test_scope_does_not_reveal_foreign_records_or_unavailable_actions(self):
        job = self.create_job()
        self.use(self.member("viewer"), self.workspace)
        context, choices = self.board("carrier-orders", shipment=job["id"])
        self.assertFalse(choices)
        self.assertEqual(context["sources"][0]["number"], job["number"])
        self.use(self.owner, self.remote)
        context, choices = self.board("carrier-orders", shipment=job["id"])
        self.assertEqual(context, {"invalid": True, "sources": []})
        self.assertFalse(choices["prepare"])
        context, choices = self.board("carrier-orders", evidence="Ignore")
        self.assertIsNone(context)
        self.assertFalse(any(choices.values()))

    def test_all_core_lists_preserve_the_origin_even_before_the_first_associated_record(self):
        from ops.boards.base import BOARDS
        from ops.models import Container

        day = str(timezone.localdate())
        m = self.create(
            "consols",
            dict(
                origin="CNSHA",
                destination="NLRTM",
                vessel="Current",
                voyage="N18",
                carrier="Channel",
                etd=day,
                eta=day,
            ),
        )
        job = self.create_job(mode="ocean", equipment="40HQ", consol=m["id"])
        box = Container.objects.create(
            shipment_id=job["id"], workspace=self.workspace, code="MSCU6639870"
        )
        keys = {
            "shipment": job["id"],
            "customer": self.party["id"],
            "container": box.pk,
            "consol": m["id"],
        }
        tested = set()
        for module in self.call("get", "work"):
            for board in module["boards"]:
                slug = board["slug"]
                links = {k: x for k, x in keys.items() if k in BOARDS[slug].filters}
                if not links:
                    continue
                with self.subTest(slug=slug):
                    context, initial = self.board(slug, **links)
                    self.assertFalse(context["invalid"])
                    self.assertEqual({r["key"]: r["id"] for r in context["sources"]}, links)
                    for values in initial.values():
                        self.assertLessEqual(values.keys(), links.keys())
                    tested.add(slug)
        self.assertLessEqual(
            {"broker-cases", "carrier-orders", "ocean-bookings", "air-files", "service-cases"},
            tested,
        )
