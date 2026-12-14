# SPDX-FileCopyrightText: 2026 yangbobo2021
from .air import AirCase


class AirCopies(AirCase):
    def docs(self):
        return self.view(self.file)["content"]["prints"]

    def get(self, doc, title):
        return next(v for v in doc["sections"] if v["title"][1] == title)

    def coverage(self, doc):
        return [f[1].split()[0] for f in self.get(doc, "Booking coverage")["facts"]]

    def test_show_only_this_waybills_batches_and_count_transfers_once(self):
        self.setup_file(2)
        one, two = self.allocations
        part = dict(one, pieces=4, weight="40", volume="0.4")
        first = self.book(
            [self.flight("PN003", "PVG", "NRT", 4, 8), self.flight("PN004", "NRT", "FRA", 11, 23)],
            allocations=[part, two],
        )
        self.act(first, "accept", dict(evidence="SHARED CONFIRMATION"))
        second = self.book(
            [self.flight("PN009")],
            "OTHER",
            allocations=[dict(one, pieces=8, weight="80", volume="0.8")],
        )
        master, manifest, a, label_a, b, label_b = self.docs()
        self.assertEqual(self.coverage(master), ["16", "8"])
        self.assertEqual(self.coverage(a), ["4", "8"])
        self.assertEqual(self.coverage(b), ["12", "0"])
        self.assertIn("Request only", str(a))
        self.assertNotIn("PN009", str(b))
        self.assertNotIn("Request only", str(b))
        self.assertNotIn("PF1A", str(b))
        self.assertNotIn("PF1B", str(a))
        self.assertEqual([v["marks"]["pieces"] for v in (label_a, label_b)], [12, 12])
        for d in [master, manifest, a, b]:
            self.assertIn("PN003", str(d))
            self.assertIn("PN004", str(d))
            self.assertIn("NRT", str(d))
            self.assertIn("+0900", str(d))
            self.assertIn("SHARED CONFIRMATION", str(d))
        self.assertIn("4 pcs · 40.000 kg", str(a))
        self.assertNotIn("16 pcs", str(a))
        self.act(second, "accept", dict(evidence="REMAINDER CONFIRMED"))
        master, _, a, _, b, _ = self.docs()
        self.assertEqual(self.coverage(master), ["24", "0"])
        self.assertEqual(self.coverage(a), ["12", "0"])
        self.assertIn("REMAINDER CONFIRMED", str(a))
        self.assertNotIn("REMAINDER CONFIRMED", str(b))
        self.act(second, "cancel", dict(evidence="Await new routing"))
        self.assertNotIn("PN009", str(self.docs()))
        self.assertEqual(self.coverage(self.docs()[0]), ["16", "8"])

    def test_direct_master_includes_consignor_and_requires_review_after_retiming(self):
        self.setup_file(direct=True)
        first = self.flight("PN020", "PVG", "DOH", 3, 12)
        second = self.flight("PN021", "DOH", "FRA", 15, 22)
        self.flight("PN022", "DOH", "FRA", 20, 30)
        order = self.book([first, second])
        self.act(order, "accept", dict(evidence="XY confirmed"))
        master, _, label = self.docs()
        self.assertIn("Luce", str(self.get(master, "Consignment")))
        self.assertEqual(label["marks"]["house"], "")
        changes = self.act(
            first,
            "impact",
            dict(operation="reschedule", arrive=self.t(14), evidence="Late connection"),
        )["preview"]["options"][0]
        self.act(first, "apply", changes["values"])
        pending = self.docs()[0]
        self.assertIn("Recheck schedule", str(pending))
        self.assertEqual(self.coverage(pending), ["0", "12"])
        alt = self.act(order, "replan", dict(earliest=self.t(1), latest=self.t(32)))["preview"][
            "options"
        ][0]
        self.act(order, "replace", dict(alt["values"], evidence="Rebooked"))
        changed = self.docs()[0]
        self.assertEqual(self.coverage(changed), ["12", "0"])
        self.assertNotIn("PN021", str(changed))
        self.assertIn("PN022", str(changed))
