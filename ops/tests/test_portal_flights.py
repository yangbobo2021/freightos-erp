# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A common contact does not give one shipper access to a co-loader's freight."""

from .portal import ClientTools
from .test_station import StationCase


class SplitAccess(ClientTools, StationCase):
    def test_two_customers_share_one_flight_and_have_independent_remaining_batches(self):
        companies = [self.customer, self.create("customers", dict(name="Swift Group"))]
        master = self.master()
        self.jobs = [
            self.job(
                master,
                name,
                customer=company["id"],
                packages=n,
                weight=10 * n,
                volume=str(n / 10),
                reference=ref,
                notes="Private airline incentive",
            )
            for company, name, n, ref in zip(
                companies, ("ALPHA", "BRAVO"), (7, 17), ("ORCHID-STORE", "VALE-WEST"), strict=True
            )
        ]
        self.file = self.add("air-files", self.open_data(master, 2))
        self.houses = self.extra(self.file)["houses"]
        self.review()
        self.allocations = []

        def batch(code, at, eta, parts):
            allocations = []
            for idx, pieces in parts:
                (house,) = [h for h in self.houses if h["shipment"] == self.jobs[idx]["id"]]
                allocations.append(
                    dict(
                        house=house["id"],
                        pieces=pieces,
                        weight=10 * pieces,
                        volume=str(pieces / 10),
                    )
                )
            flight = self.flight(code, at=at, eta=eta)
            order = self.book(
                [flight],
                ref="SECRET-" + code,
                allocations=allocations,
                recorded=True,
                confirmation="Private reply " + code,
            )
            return flight, order

        batch("PN700", 12, 27, [(0, 3), (1, 5)])
        batch("PN701", 56, 71, [(0, 4)])
        flight, last = batch("PN702", 108, 126, [(1, 12)])
        for j in self.jobs:
            self.advance("booked", j, at=-1)
        left = self.enter(companies[0], permissions=["track"])
        invitation = self.invite(companies[1], permissions=["track"])
        self.claim(invitation, visitor=self.visitor)
        right = self.grant(invitation, "activate")

        def open_one(access, index, flights, eta, attention=0):
            job, other = self.jobs[index], self.jobs[1 - index]
            detail = self.retrieve(f"jobs/{job['id']}", access=access)
            listing = self.retrieve("jobs?mode=air", access=access)
            self.assertEqual(listing["counts"], dict(all=1, live=1, attention=attention, done=0))
            self.assertEqual([row["id"] for row in listing["results"]], [job["id"]])
            for item in (detail, listing["results"][0]):
                self.assertEqual(
                    (item["number"], item["house"], item["reference"]),
                    (job["number"], job["hbl"], job["reference"]),
                )
                self.assertEqual(item["eta"], eta)
                self.assertEqual(item["alerts"], ["recheck"] if attention else [])
                self.assertEqual(item["master"], "")
            self.assertEqual(detail["air"]["total"], [7, 17][index])
            self.assertEqual(detail["air"]["confirmed"], sum(x[0] for x in flights))
            self.assertEqual(
                [
                    (b["pieces"], [f["code"] for f in b["flights"]])
                    for b in detail["air"]["batches"]
                ],
                flights,
            )
            for key in (other["hbl"], other["reference"], master["mbl"]):
                self.assertEqual(self.retrieve("jobs?q=" + key, access=access)["count"], 0)
            self.retrieve(f"jobs/{other['id']}", 404, access=access)
            for label in (
                other["hbl"],
                other["reference"],
                master["mbl"],
                "SECRET-",
                "Private",
                "PN701" if index else "PN702",
            ):
                self.assertNotIn(label, str([detail, listing]))
            return detail

        a = [(3, ["PN700"]), (4, ["PN701"])]
        b = [(5, ["PN700"]), (12, ["PN702"])]
        saved = open_one(left, 0, a, self.day(71))
        open_one(right, 1, b, self.day(126))
        change = dict(
            operation="reschedule",
            cutoff=self.t(131),
            depart=self.t(132),
            arrive=self.t(150),
            evidence="PN702 revised plan",
        )
        option = self.act(flight, "impact", change)["preview"]["options"][0]
        self.act(flight, "apply", option["values"])
        self.assertTrue(self.extra(last)["review"])
        affected = open_one(right, 1, b[:1], None, 1)
        self.assertNotIn("PN702", str(affected))
        self.assertEqual(open_one(left, 0, a, self.day(71)), saved)
        self.grant(left, "revoke")
        self.retrieve("jobs", 403, access=left)
        self.retrieve(f"jobs/{self.jobs[0]['id']}", 403, access=left)
        self.assertEqual(open_one(right, 1, b[:1], None, 1), affected)
        self.act(last, "check", dict(evidence="PN702 retained"))
        self.assertFalse(self.extra(last)["review"])
        open_one(right, 1, b, self.day(150))
        self.retrieve("jobs", 403, access=left)
