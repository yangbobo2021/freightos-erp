# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.air.models import AirBooking
from ops.models import Shipment
from ops.sea.models import SeaUnit

from .portal import ClientTools, PortalCase
from .test_carriage import CarriageCase
from .test_oceanadvice import OceanAdviceCase, box
from .test_station import StationCase


class TrackingTests(PortalCase):
    def test_selected_scope_search_and_reassignment(self):
        j = self.job(reference="Luxe-A11", notes="HIDDEN STAFF NOTE")
        other = self.job(reference="Luxe-A22")
        foreign = self.job(customer=self.other["id"])
        self.confirmed(j, other)
        draft = self.job()
        a = self.enter(permissions=["track"])
        all_matches = self.retrieve("jobs?q=luxE&mode=ocean&stage=booked&direction=export")
        self.assertEqual(all_matches["count"], 2)
        self.assertCountEqual(
            [(x["id"], x["reference"]) for x in all_matches["results"]],
            [(j["id"], "Luxe-A11"), (other["id"], "Luxe-A22")],
        )
        self.assertNotIn("HIDDEN STAFF NOTE", str(all_matches))
        self.assertEqual(
            self.retrieve("jobs?view=live")["counts"],
            {"all": 2, "live": 2, "done": 0, "attention": 0},
        )
        self.retrieve(f"jobs/{foreign['id']}", 404)
        self.retrieve(f"jobs/{draft['id']}", 404)
        self.retrieve("jobs?mode=other", 400)
        self.retrieve("jobs?page=0", 400)
        self.access = self.grant(
            a,
            "change",
            scope="selected",
            jobs=[j["id"], draft["id"]],
            until=self.date(9),
            permissions=["track"],
        )
        self.retrieve("jobs", 409, access=a)
        selected = self.retrieve("jobs?q=luxe")
        self.assertEqual(selected["count"], 1)
        self.assertEqual(
            [(x["id"], x["reference"]) for x in selected["results"]], [(j["id"], "Luxe-A11")]
        )
        self.assertEqual(self.retrieve("jobs?page=2")["results"], [])
        self.assertEqual(self.retrieve(f"jobs/{draft['id']}")["stage"], "draft")
        self.retrieve(f"jobs/{other['id']}", 404)
        self.assertEqual(self.retrieve("jobs?q=Luxe-A22")["count"], 0)
        record = self.retrieve(f"jobs/{j['id']}")
        self.assertEqual(record["master"], "")
        for text in (
            "HIDDEN STAFF NOTE",
            "Event booked",
            "Factory",
            other["hbl"],
            "Luxe-A22",
            "charges",
        ):
            self.assertNotIn(text, str([record, selected]))
        self.assertEqual(record["eta"], self.service["eta"])
        self.assertEqual(record["milestones"][0], dict(stage="booked", day=self.date()))
        data = dict(
            consol=self.service["id"], notice="New vessel: Ever Ridge\nNew voyage: ER209", manual={}
        )
        preview = self.call("post", "schedule/preview", data, 200, 1)
        self.call("post", "schedule", dict(data, signature=preview["signature"]), 201, 1)
        record = self.retrieve(f"jobs/{j['id']}")
        self.assertIsNone(record["eta"])
        self.assertEqual(record["alerts"], ["recheck"])
        self.assertEqual(self.retrieve("jobs?view=attention")["count"], 1)
        self.patch(draft, customer=self.other["id"])
        self.retrieve(f"jobs/{draft['id']}", 404)

    def test_no_shipment_access_from_finance(self):
        j = self.job()
        self.enter(permissions=["billing"])
        self.retrieve("jobs", 403)
        self.retrieve(f"jobs/{j['id']}", 403)


class OceanTracking(ClientTools, OceanAdviceCase):
    def test_shared_box_identifies_only_customer_share_and_public_events(self):
        r = self.accept(
            manifest=self.source(
                self.row(pieces=3, weight="150", volume=3),
                self.row("H-302", unit=1, pieces=7, weight="350", volume=7),
            ),
            pieces=10,
            weight=500,
            volume=10,
        )
        values = self.act(r, "progress", {})["preview"]["options"][0]["values"]
        self.act(r, "post-progress", dict(values, evidence="Internal origin review"))
        self.board(r)
        j = Shipment.objects.get(hbl="H-300")
        access = self.enter(permissions=["track"], scope="selected", jobs=[j.pk])
        entries = self.retrieve(f"jobs?q={box(1)}")
        self.assertEqual(entries["count"], 1)
        self.assertEqual([(x["id"], x["house"]) for x in entries["results"]], [(j.pk, "H-300")])
        self.assertEqual(self.retrieve("jobs?q=BELL-M-301")["count"], 0)
        self.assertEqual(self.retrieve("jobs?q=H-302")["count"], 0)
        self.assertEqual(self.retrieve("jobs?q=SL-1")["count"], 0)
        record = self.retrieve(f"jobs/{j.pk}")
        self.assertEqual(len(record["units"]), 1)
        self.assertEqual(record["units"][0]["code"], SeaUnit.objects.get().code)
        self.assertEqual((record["house"], record["units"][0]["pieces"]), ("H-300", 3))
        for secret in ("H-302", "SL-1", "BELL-M-301", "Internal origin review", "Terminal A"):
            self.assertNotIn(secret, str([entries, record]))
        other = Shipment.objects.get(hbl="H-302")
        self.access = self.grant(
            access,
            "change",
            permissions=["track"],
            scope="selected",
            jobs=[other.pk],
            until=self.date(12),
        )
        self.retrieve(f"jobs/{j.pk}", 404)
        self.assertEqual(self.retrieve("jobs?q=H-300")["count"], 0)
        matches = self.retrieve(f"jobs?q={box(1)}")
        self.assertEqual(
            [(row["id"], row["house"]) for row in matches["results"]], [(other.pk, "H-302")]
        )
        second = self.retrieve(f"jobs/{other.pk}")
        (unit,) = second["units"]
        self.assertEqual((second["house"], unit["code"], unit["pieces"]), ("H-302", box(1), 7))
        for secret in ("H-300", "SL-1", "BELL-M-301", "Internal origin review", "Terminal A"):
            self.assertNotIn(secret, str([matches, second]))


class FlightTracking(ClientTools, StationCase):
    def test_split_air_shows_partial_confirmations_and_last_eta_with_deferred_review(self):
        self.setup_file()
        self.houses = self.extra(self.file)["houses"]
        self.review()
        self.enter(
            self.customer, scope="selected", jobs=[self.jobs[0]["id"]], permissions=["track"]
        )
        path = f"jobs/{self.jobs[0]['id']}"

        def order(code, start, end):
            return self.book(
                [self.flight(code, at=start, eta=end)],
                ref=code,
                allocations=[dict(house=self.houses[0]["id"], pieces=6, weight="60", volume="0.6")],
                recorded=True,
                confirmation="Internal" + code,
            )

        order("PN79", -60, -39)
        partial = self.retrieve(path)
        self.assertIsNone(partial["eta"])
        self.assertEqual(partial["air"]["confirmed"], 6)
        self.assertEqual(self.retrieve("jobs?view=attention")["count"], 1)
        order("PN80", -22, -9)
        self.advance("booked", at=-65)
        full = self.retrieve(path)
        self.assertEqual(full["air"]["confirmed"], 12)
        self.assertEqual(full["eta"], self.day(-9))
        self.assertEqual([x["pieces"] for x in full["air"]["batches"]], [6, 6])
        self.assertNotIn("InternalPN", str(full))
        self.assertEqual(self.retrieve("jobs?view=attention")["count"], 0)
        AirBooking.objects.filter(request_ref="PN80").update(review=True)
        affected = self.retrieve(path)
        self.assertIsNone(affected["eta"])
        self.assertEqual(affected["alerts"], ["recheck"])
        self.assertNotIn("PN80", str(affected))
        self.assertIn("PN79", str(affected))


class CarrierTracking(ClientTools, CarriageCase):
    def test_last_mile_exception_does_not_turn_arrival_into_delivery(self):
        self.job("air", "import", True)
        r = self.setup_order("Final")
        for stage in ("booked", "departed", "arrived"):
            self.advance(stage)
        self.enter(dict(id=self.client_id), permissions=["track"])
        path = f"jobs/{self.j}"
        first = self.retrieve(path)
        self.assertEqual(first["arrived"], str(self.day))
        self.assertIsNone(first["delivered"])
        self.assertEqual(first["master"], "MBL-142")
        self.assertEqual(self.retrieve("jobs?q=MBL-142")["count"], 1)
        self.advance("cleared")
        self.pickup(r)
        self.move(r, "issue", 8, incident="refusal")
        entry = self.retrieve("jobs?view=attention")["results"][0]
        self.assertIn("trucking_hold", entry["alerts"])
        pending = self.retrieve(path)
        self.assertEqual(pending["handovers"][0]["incident"], "refusal")
        self.assertNotIn("Supervisor", str(pending))
        self.move(r, "recover", 9, forecast=self.at(12))
        self.pod(r, 11)
        self.assertEqual(self.retrieve("jobs?view=attention")["count"], 0)
        delivered = self.retrieve("jobs?view=done")["results"][0]
        self.assertEqual(delivered["delivered"], str(self.day))
