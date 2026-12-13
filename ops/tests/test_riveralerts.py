# SPDX-FileCopyrightText: 2026 yangbobo2021
import base64
import csv
import io

from openpyxl import Workbook

from ops.models import Role, Task
from ops.river.models import RiverNoticeEvent

from .river import RiverCase


class RiverNotices(RiverCase):
    def setUp(self):
        super().setUp()
        self.canal()
        self.run = self.booked()
        self.r = self.reposition()
        self.unit(self.r)
        self.contract(self.r)
        self.allocate(self.r)
        self.n, self.dest = self.notices(self.r)

    def test_auto_create_both_ends_issuer_and_box_match(self):
        self.assertEqual([self.n["side"], self.dest["side"]], ["collect", "deliver"])
        self.assertEqual(
            len(self.call("get", "work/river-notices", {"run": self.run["id"]})["rows"]), 2
        )
        fields = self.form(self.n, "nominate")["fields"]
        self.assertEqual(fields[0]["default"], self.n["box"])
        args = dict(issuer="owner", until=self.at(3), carrier=self.carrier["number"])
        for bad in (
            dict(box="MSCU6639870"),
            dict(carrier=self.shipper["number"]),
            dict(visit="WRONG"),
            dict(until=self.at(-76)),
        ):
            self.nt(self.n, "nominate", -73, "N", 400, **dict(args, **bad))
        self.nt(self.n, "nominate", -73, "N", **args)
        self.nt(self.n, "send", -68, "M", 400)
        self.assertEqual(self.extra(self.n)["nomination"], "N")

    def test_negative_status_task_superseding_and_expiry(self):
        n = self.n
        self.nominate(n)
        self.status(n, -69, value="blocked")
        self.assertTrue(Task.objects.filter(work_link=n["link"], completed_at=None).exists())
        self.nt(n, "send", -68, "M", 400)
        self.nt(n, "query", -67, "NEW")
        self.nt(n, "status", -66, "NA", 400, correlates="OLD", status="ready")
        self.nt(n, "status", -66, "NB", correlates="NEW", status="ready", until=self.at(-60))
        self.assertFalse(Task.objects.filter(work_link=n["link"], completed_at=None).exists())
        self.nt(n, "send", -64, "M", 400)
        self.status(n, -62, "Y", until=self.at(-61))
        self.nt(n, "send", -61, "M", 400)
        self.status(n, -60, "Z")
        self.nt(n, "send", -60, "M")
        self.nt(n, "query", -60, "NEW", 409)
        self.assertEqual(self.extra(n)["query"], "")

    def test_revocation_and_withdrawal_prevent_premature_release(self):
        n = self.n
        self.admit(n)
        self.nt(n, "revoke", -59, "REVOKE", correlates="AUTH")
        self.assertTrue(Task.objects.filter(work_link=n["link"], completed_at=None).exists())
        self.act(self.r, "unplan", self.proof, 400)
        self.nt(n, "recall", -58, "C1", correlates="MSG")
        self.nt(n, "refuse", -57, "NO", correlates="C1")
        self.assertEqual(self.extra(n)["state"], "accepted")
        self.nt(n, "recall", -56, "C2", correlates="MSG")
        self.nt(n, "cancel", -55, "YES", 400, correlates="C1")
        self.nt(n, "cancel", -55, "YES", correlates="C2")
        self.act(self.r, "unplan", self.proof)
        self.assertEqual(self.extra(n)["state"], "void")
        self.assertFalse(Task.objects.filter(work_link=n["link"], completed_at=None).exists())

    def test_decline_reapply_deduplicate_and_respect_visit_window(self):
        n = self.n
        self.nominate(n)
        self.status(n, -61)
        self.nt(n, "send", -61, "M1")
        self.nt(n, "decline", -61, "D", correlates="M1")
        self.nt(n, "send", -61, "M1", 409)
        self.nt(n, "send", -61, "M2")
        self.nt(
            n,
            "accept",
            -60.5,
            "A",
            400,
            correlates="M2",
            valid_from=self.at(-50),
            until=self.at(-48),
        )
        self.nt(
            n, "accept", -60.5, "A", correlates="M2", valid_from=self.at(-60), until=self.at(-59)
        )
        self.assertEqual(self.extra(n)["revision"], 2)
        self.party(self.member(Role.AUDITOR))
        self.assertEqual(self.view(n)["commands"], [])

    def template(self):
        r = self.client.get(
            "/api" + self.run["link"] + "/download/event-sheet/",
            dict(version=self.view(self.run)["version"]),
        )
        self.assertEqual(r.status_code, 200)
        return list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))

    def sheet(self, data, xlsx=False):
        if xlsx:
            book = Workbook()
            book.active.append(list(data[0]))
            for item in data:
                book.active.append(list(item.values()))
            output = io.BytesIO()
            book.save(output)
            return "xlsx:" + base64.b64encode(output.getvalue()).decode()
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=data[0])
        writer.writeheader()
        writer.writerows(data)
        return output.getvalue()

    def rows(self):
        items = self.template()
        self.assertEqual(len(items), 2)
        values = []
        for row in items:
            header = dict(row, evidence="Reviewed handling event")
            values.extend(
                [
                    dict(
                        header,
                        event="nominate",
                        at=self.at(-71),
                        reference="N1",
                        issuer="customer",
                        until=self.at(3),
                    ),
                    dict(header, event="query", at=self.at(-65), reference="Q1"),
                    dict(
                        header,
                        event="status",
                        at=self.at(-64),
                        reference="S1",
                        correlates="Q1",
                        status="ready",
                    ),
                    dict(header, event="send", at=self.at(-64), reference="MSG1"),
                ]
            )
        return values

    def check(self, source):
        return self.act(self.run, "events", dict(source=source))["preview"]["options"][0]["values"]

    def test_sheet_and_mixed_events_remain_atomic_with_provenance(self):
        rows = self.rows()
        source = self.sheet(rows, xlsx=True)
        proposal = self.check(source)
        self.assertEqual(RiverNoticeEvent.objects.count(), 0)
        self.act(self.run, "apply_events", dict(proposal, **self.proof))
        self.assertEqual(self.extra(self.dest)["request"], "MSG1")
        self.assertEqual(RiverNoticeEvent.objects.filter(row__isnull=False).count(), 8)
        self.assertEqual(len(RiverNoticeEvent.objects.get(row=9).batch), 64)
        self.act(self.run, "events", dict(source=source), 400)

    def test_bad_last_row_or_stale_preview_cannot_mutate_earlier_notices(self):
        rows = self.rows()
        proposal = self.check(self.sheet(rows))
        bad = [*rows[:-1], dict(rows[-1], visit="WRONG")]
        error = self.act(self.run, "events", dict(source=self.sheet(bad)), 400)
        self.assertIn("第 9 行", str(error))
        self.assertFalse(RiverNoticeEvent.objects.exists())
        self.nominate(self.dest)
        self.act(self.run, "apply_events", dict(proposal, **self.proof), 400)
        self.assertEqual(RiverNoticeEvent.objects.count(), 1)
        self.assertEqual(self.extra(self.n)["nomination"], "")
