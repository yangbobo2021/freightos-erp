# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.models import Membership
from ops.semantics.catalogue import BY_MODEL, SUBJECTS

from .air import AirCase


class Meaning(AirCase):
    def directory(self):
        data = self.call("get", "semantics")
        self.assertEqual(data["time_zone"], self.workspace.time_zone)
        self.assertEqual(data["workspace"], self.workspace.pk)
        return {s["key"]: s for s in data["subjects"]}

    def test_meaning_relation_units_time_and_variants(self):
        data = self.directory()
        self.assertEqual(set(data), set(SUBJECTS))
        self.assertEqual(len({s["family"] for s in data.values()}), 14)
        for key, subject in data.items():
            self.assertTrue(all(subject["proof"]))
            fields = {f["key"]: f for f in subject["fields"]}
            for name, f in fields.items():
                self.assertTrue(all(f["title"]))
                self.assertTrue(f["source"].endswith("." + name))
            self.assertIn(subject["identity"], fields)
            self.assertEqual(fields["created_at"]["time"], "workspace")
        self.assertEqual(data["air-bookings"]["family"], data["ocean-bookings"]["family"])
        self.assertEqual(data["payments"]["family"], data["remittances"]["family"])
        job = {f["key"]: f for f in data["shipments"]["fields"]}
        self.assertEqual(job["ready_on"]["time"], "calendar")
        self.assertEqual(job["customer"]["relation"], "customers")
        self.assertEqual(job["weight"]["unit"], "kg")
        self.assertEqual(job["volume"]["unit"], "m³")
        self.assertIn("air", job["mode"]["choices"])
        self.assertIn("export", job["direction"]["choices"])

    def test_search_version_membership_and_unavailable_links(self):
        row = self.job(self.master())
        target = f"semantics/shipments/{row['id']}"
        current = self.call("get", target)
        found = self.call("get", "search", dict(q=row["hbl"]))[0]
        self.assertEqual(found["path"], current["path"])
        self.assertEqual(found["title"], self.directory()["shipments"]["title"])
        self.assertEqual(row["version"], current["version"])
        self.assertEqual(row["hbl"], current["values"]["hbl"])
        self.assertIn("quote", current["values"])
        member = self.member("sales")
        self.use(member, self.workspace)
        self.assertIn("quotes", self.directory())
        Membership.objects.filter(user=member).update(role="ops")
        visible = self.directory()
        for key, subject in SUBJECTS.items():
            if key in visible:
                self.assertFalse(
                    any(
                        f["relation"] in set(SUBJECTS) - set(visible)
                        for f in visible[key]["fields"]
                    )
                )
                self.assertIs(BY_MODEL[subject.model], subject)
        for key in ("charges", "bills", "payments", "quotes", "remittances"):
            self.assertNotIn(key, visible)
            self.call("get", f"semantics/{key}/1", status=404)
        self.assertNotIn("quote", self.call("get", target)["values"])
        self.use(self.owner, self.remote)
        self.call("get", target, status=404)
