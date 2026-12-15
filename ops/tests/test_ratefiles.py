# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rate desk workflows through the authenticated import, pricing and audit endpoints."""

import io
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from openpyxl import load_workbook

from ops.models import Audit, Charge, Quote, Rate, RateFile, RateSource

from .base import BusinessCase


def payload(book):
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


class RateFiles(BusinessCase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate()
        self.end = self.day + timedelta(days=60)
        self.ref = [
            "T1",
            "PVG",
            "FRA",
            "North Air",
            "air",
            "export",
            "general",
            "LOOSE",
            "chargeable",
            "USD",
            5,
            6,
            0,
            0,
            6000,
            0.5,
            self.day,
            self.end,
            2,
            True,
            "",
        ]
        self.trial = {"quantity": "1", "weight": "92", "volume": "0.30"}
        self.titles = "起运机场,AOD,航司,装载单元,CCY,成本价,售价,生效日期,有效期至,运输天数,运输方式,计价基础,买价+100kg,Sell +100 KG,+100kg higher"
        self.row = (
            f"PVG,FRA,North Air,loose,usd,5,6,{self.day},{self.end},2,空运,计费重量,4,5.9,允许"
        )
        self.data = (self.titles + "\n" + self.row + "\n").encode("utf-8-sig")

    def template(self, en=False, dual=True):
        res = self.client.get(
            "/api/imports/",
            {"kind": "rates", "lang": "en" if en else "zh", "template": "breaks" if dual else ""},
        )
        self.assertEqual(res.status_code, 200)
        return load_workbook(io.BytesIO(res.content))

    def book(self):
        book = self.template()
        book["rates"].append(self.ref)
        book["breaks"].append(["T1", 100, 4, 5.9, True])
        return book

    def upload(
        self, blob=None, *, inspect=False, ticket=None, name=None, status=None, key=None, **kw
    ):
        blob = self.data if blob is None else blob
        name = name or ("空运.xlsx" if blob.startswith(b"PK") else "Flight.csv")
        data = dict(
            file=SimpleUploadedFile(name, blob),
            kind="rates",
            **{k: json.dumps(v) for k, v in kw.items()},
        )
        path = "imports/rates/inspect" if inspect else "imports/preview"
        if ticket is not None:
            path = "imports"
            data["ticket"] = ticket
        return self.call(
            "post",
            path,
            data,
            status or (201 if ticket is not None else 200),
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def test_weight_breaks_through_decision_quote_and_both_charges(self):
        account = self.create("customers", dict(name="Laminar", email="ops@example.org"))
        self.use(self.member("pricing"), self.workspace)
        book = self.template()
        other = self.ref.copy()
        other[:4] = ["T2", "PVG", "LAX", "Pacific Freight"]
        other[10:12] = [12, 15]
        book["rates"].append(other)
        book["rates"].append(self.ref)
        book["breaks"].append(["T1", 100, 4, 5.9, True])
        book["breaks"].append(["T2", 100, 9, 11, True])
        raw = payload(book)
        check = self.upload(raw, trial=self.trial)
        self.assertEqual(check["errors"], [])
        first, line = check["lines"]
        self.assertEqual((first["row"], first["tiers"], first["reference"]), (2, [3], "T2"))
        self.assertEqual(
            (first["values"]["destination"], first["values"]["carrier"]),
            ("USLAX", "Pacific Freight"),
        )
        self.assertEqual((first["trial"]["buy"], first["trial"]["sell"]), ("900.00", "1100.00"))
        self.assertTrue(all(first["trial"]["rated"][side]["higher"] for side in ("buy", "sell")))
        self.assertEqual((line["row"], line["tiers"], line["reference"]), (3, [2], "T1"))
        self.assertEqual(
            (line["values"]["destination"], line["values"]["carrier"]), ("DEFRA", "North Air")
        )
        self.assertEqual(line["values"]["origin"], "CNPVG")
        cost = line["trial"]

        def check_frankfurt(data):
            # Buying the next break saves USD 60. Selling it would cost the
            # customer an extra USD 38. Check each calculation independently.
            for name, quantity, unit, threshold, higher, total in (
                ("buy", 100, 4, 100, True, "400.00"),
                ("sell", 92, 6, 0, False, "552.00"),
            ):
                side = data["rated"][name]
                self.assertEqual(
                    tuple(Decimal(side[k]) for k in ("units", "unit", "threshold")),
                    (quantity, unit, threshold),
                )
                self.assertEqual(
                    (side["higher"], side["floor"], side["total"], data[name]),
                    (higher, False, total, total),
                )

        check_frankfurt(cost)
        self.assertFalse(RateFile.objects.exists())
        self.upload(raw, ticket=check["ticket"], trial=self.trial)
        self.assertEqual(RateSource.objects.count(), 2)
        sources = {}
        for row, carrier, destination, details in [
            (2, "Pacific Freight", "USLAX", first),
            (3, "North Air", "DEFRA", line),
        ]:
            source = RateSource.objects.get(row=row)
            self.assertEqual((source.rate.carrier, source.rate.destination), (carrier, destination))
            self.assertEqual(source.details, details)
            sources[row] = source.rate_id
        self.use(self.member("sales"), self.workspace)
        proposal = self.create(
            "briefs",
            dict(
                customer=account["id"],
                strategy="cost",
                text="Laminar 空运出口 PVG → FRA 普货 1 x LOOSE\n品名：样品\n毛重 92 kg，体积 0.30 CBM",
            ),
        )
        brief = proposal["brief"]
        self.assertEqual(brief["missing"], [])
        self.assertEqual([r["carrier"] for r in brief["offers"]], ["North Air"])
        self.assertEqual(brief["offers"][0]["rate_id"], sources[3])
        check_frankfurt(brief["offers"][0])
        self.assertFalse(Quote.objects.exists())
        done = self.call(
            "post",
            f"briefs/{proposal['id']}/execute",
            dict(choice=brief["actions"][0]["key"]),
            version=proposal["version"],
        )
        path = f"quotes/{done['quote']}"
        quote = self.call("get", path)
        self.assertEqual(quote["breakdown"], [cost])
        check_frankfurt(quote["breakdown"][0])
        self.assertEqual(quote["rate"], sources[3])
        self.assertNotEqual(quote["rate"], sources[2])
        self.call("post", path + "/review", dict(decision="approved"), 403, 1)
        self.use(self.member("manager"), self.workspace)
        self.call("post", path + "/review", dict(decision="approved"), version=1)
        approved = self.call("get", path)
        self.assertEqual((approved["state"], approved["rate"]), ("approved", sources[3]))
        self.assertEqual(len(approved["breakdown"]), 1)
        check_frankfurt(approved["breakdown"][0])
        job = self.call("post", path + "/accept", dict(evidence="Accepted by client"), 201, 2)
        self.assertCountEqual(
            Charge.objects.values_list("shipment_id", "currency", "state", "direction", "amount"),
            [
                (job["id"], "USD", "estimated", "AP", Decimal("400")),
                (job["id"], "USD", "estimated", "AR", Decimal("552")),
            ],
        )

    def test_mixed_modes_with_wide_columns_minima_and_trials(self):
        header = self.titles + ",minimum_buy,minimum_sell,direction,category"
        ocean = f"CNSHA,NLRTM,Bay,40HQ,JPY,50000,60000,{self.day},{self.end},30,海运,按柜,,,,0,0,进口,普货"
        road = (
            f"USNYC,USLAX,West,FTL,USD,26.7,31.3,{self.day},{self.end},4,公路,按票,,,,0,0,境内,医药"
        )
        raw = "\n".join((header, self.row + ",410,600,出口,普货", ocean, road)).encode("gb18030")
        suggestions = self.upload(raw, inspect=True)["tabs"][0]
        self.assertEqual(suggestions["fields"][12:15], ["buy@100", "sell@100", "higher@100"])
        preview = self.upload(raw, trial=self.trial)
        self.assertFalse(preview["errors"])
        air, sea, truck = preview["lines"]
        self.assertEqual(air["trial"]["buy"], "410.00")
        self.assertTrue(air["trial"]["rated"]["buy"]["floor"])
        self.assertEqual(sea["trial"]["sell"], "60000")
        self.assertEqual(truck["trial"]["buy"], "26.70")
        self.assertEqual(truck["values"]["category"], "medical")
        self.assertEqual(sea["values"]["direction"], "import")
        review = self.upload(raw, trial={"weight": "10"})
        self.assertEqual(
            [x["trial"].get("missing") for x in review["lines"]], ["volume", "quantity", None]
        )
        self.assertEqual(self.upload(raw, ticket=preview["ticket"], trial=self.trial)["created"], 3)
        self.assertEqual(Rate.objects.filter(breaks=[]).count(), 2)
        self.assertEqual(Audit.objects.filter(action="import").count(), 3)
        self.assertEqual(self.template(True, False).active["A1"].value, "origin")
        self.assertEqual(self.template(False, False).active["D1"].value, "装载单元")
        self.assertEqual(self.template(True)["breaks"]["E1"].value, "higher")

    def test_inspect_map_reuse_and_history_are_explicit_and_isolated(self):
        source = (
            "Flight Schedule\n\n"
            + self.titles.replace("CCY", "Trade money")
            + ",Marketing\n"
            + self.row
            + ",x"
        ).encode()
        tab = self.upload(source, inspect=True)["tabs"][0]
        self.assertEqual((tab["header"], tab["samples"][2]), (3, "North Air"))
        self.assertEqual(tab["fields"][4], "")
        self.upload(source, status=400)
        manual = tab["fields"]
        manual[4] = "currency"
        choice = [dict(header=3, fields=manual)]
        self.upload(source, layout=choice, status=400)
        manual[-1] = "skip"
        ok = self.upload(source, layout=choice)
        self.assertEqual(ok["lines"][0]["row"], 4)
        change = manual[:]
        change[-1] = "notes"
        self.upload(source, layout=[dict(header=3, fields=change)], ticket=ok["ticket"], status=400)
        self.assertFalse(RateFile.objects.exists())
        key = str(uuid4())
        accepted = self.upload(source, layout=choice, ticket=ok["ticket"], key=key)
        self.assertEqual(self.upload(source, layout=choice, ticket=ok["ticket"], key=key), accepted)
        self.assertEqual(RateFile.objects.count(), 1)
        again = self.upload(source.replace(b"North Air", b"Second Air"), inspect=True)
        self.assertEqual(again["previous"]["fields"], [manual])
        self.assertFalse(again["tabs"][0]["fields"][-1])
        self.assertIsNone(
            self.upload(source.replace(b"Marketing", b"Sales"), inspect=True)["previous"]
        )
        root = "imports/rates/files"
        record = f"{root}/{accepted['source']}"
        self.assertEqual(self.call("get", root)["count"], 1)
        rate_path = f"rates/{Rate.objects.get().pk}"
        source_id = self.call("get", rate_path)["imported_from"]
        self.assertEqual((source_id["row"], source_id["source_id"]), (4, accepted["source"]))
        self.call("patch", rate_path, dict(buy="5.01"), version=1)
        self.use(self.member("auditor"), self.workspace)
        line = self.call("get", record)["lines"][0]
        self.assertEqual((line["values"]["buy"], line["current"]["buy"]), ("5.00", "5.01"))
        asset = self.client.get("/api/" + record + "/original/")
        self.assertIn("attachment", asset["Content-Disposition"])
        self.assertEqual(b"".join(asset.streaming_content), source)
        self.use(self.member("finance"), self.workspace)
        self.assertNotIn("imported_from", self.call("get", rate_path))
        self.call("get", record, status=403)
        self.upload(source, inspect=True, status=403)
        self.use(self.owner, self.remote)
        self.assertIsNone(self.upload(source, inspect=True)["previous"])
        self.assertEqual(self.call("get", root)["count"], 0)
        self.call("get", record + "/original", status=404)

    def test_recheck_normalized_airport_duplicate_and_changed_overlap(self):
        previous = self.upload()
        check = self.upload(ticket=previous["ticket"])
        same = self.upload(self.data.replace(b"PVG", b"CNPVG").replace(b"North Air", b"NORTH AIR"))
        self.assertEqual(same["invalid"], 1)
        self.assertFalse(same["ticket"])
        self.assertEqual(self.upload()["invalid"], 1)
        other = self.data.replace(
            str(self.end).encode(), str(self.end + timedelta(days=3)).encode()
        )
        next_price = self.upload(other)
        item = next_price["lines"][0]["warnings"][0]
        self.assertEqual(item["code"], "overlap")
        self.assertEqual(item["examples"][0]["id"], Rate.objects.get().pk)
        self.call("patch", f"rates/{Rate.objects.get().pk}", dict(active=False), version=1)
        self.upload(other, ticket=next_price["ticket"], status=400)
        self.assertEqual(RateFile.objects.get().pk, check["source"])
        self.assertEqual(Rate.objects.count(), 1)

    def test_signed_scenario_replay_and_source_digest(self):
        ticket = self.upload(trial=self.trial)["ticket"]
        self.upload(ticket=ticket, status=400)
        self.upload(ticket=ticket, name="different.csv", trial=self.trial, status=400)
        self.upload(ticket=ticket, trial={**self.trial, "quantity": "4"}, status=400)
        self.upload(ticket=ticket, trial=self.trial, status=400, blob=self.data + b"\n")
        self.use(self.member("pricing"), self.workspace)
        self.upload(ticket=ticket, trial=self.trial, status=400)
        self.use(self.owner, self.workspace)
        with patch("django.core.signing.time.time", return_value=8300000000):
            self.upload(ticket=ticket, trial=self.trial, status=400)
        self.assertFalse(RateFile.objects.exists())
        source = self.upload(ticket=ticket, trial=self.trial)["source"]
        RateFile.objects.update(original=b"changed")
        self.call("get", f"imports/rates/files/{source}/original", status=400)

    def test_incomplete_sheet_links_formula_and_bad_trials_never_write(self):
        book = self.book()
        book["breaks"].append(["unmatched", 50, 6, 7, True])
        book["breaks"].append(["T1", 90, 6, 7, True])
        book["breaks"].append(["T1", 120, 6, 7, None])
        book["breaks"].append(["T1", 130, 0, 7, True])
        broken = self.upload(payload(book))
        self.assertEqual(
            [(x["sheet"], x["row"]) for x in broken["errors"]], [(2, 3), (2, 4), (2, 5), (2, 6)]
        )
        self.assertFalse(broken["ticket"])
        book["rates"].append(self.ref)
        self.assertEqual(self.upload(payload(book))["invalid"], 7)
        book["breaks"]["B2"] = "=90+10"
        self.client.credentials(HTTP_X_WORKSPACE=str(self.workspace.pk), HTTP_ACCEPT_LANGUAGE="en")
        self.assertIn("Sheet 2 row 2", str(self.upload(payload(book), inspect=True, status=400)))
        book.create_sheet("extra")
        self.upload(payload(book), status=400)
        for trial in (
            {"weight": "0"},
            {"volume": "-1"},
            {"weight": "0.00001"},
            {"quantity": "1000"},
            {"buy": 400},
            "x",
        ):
            self.upload(trial=trial, status=400)
        for headers in ([False], [0], [100], [], ["x"]):
            self.upload(headers=headers, inspect=True, status=400)
        self.assertFalse(Rate.objects.exists())
        self.assertFalse(Audit.objects.filter(action="import_batch").exists())

    def test_wide_requires_pairs_groups_values_and_defaults_to_no_higher(self):
        self.upload(self.data.replace(b"Sell +100 KG", b"Sell +45 KG"), status=400)
        self.upload(self.data.replace(b"Sell +100 KG", b"Buy +100 KG"), status=400)
        absent = self.upload(self.data.replace(b"4,5.9", b"4,"))
        self.assertFalse(absent["ticket"])
        check = self.upload(self.data.replace("允许".encode(), b""), trial=self.trial)
        self.assertEqual(check["lines"][0]["trial"]["buy"], "460.00")
        self.assertEqual(check["lines"][0]["warnings"], [dict(code="no_higher")])
        inverted = self.upload(self.data.replace(b"4,5.9", b"4,3.9"), trial=self.trial)
        self.assertEqual(
            [i["code"] for i in inverted["lines"][0]["warnings"]], ["inverted", "loss"]
        )
        self.assertEqual(self.upload(self.data + self.row.encode())["invalid"], 1)
        self.assertFalse(Rate.objects.exists())

    def test_trial_and_priced_offer_respect_forbidden_higher_tiers_floors_and_equal_costs(self):
        account = self.create("customers", dict(name="Orchid Freight"))
        self.use(self.member("pricing"), self.workspace)
        # Each line has a different destination and condition. At 92 kg the
        # discounted tier starts at 100 kg. A tied cost keeps the lighter unit.
        cases = [
            ("HKG", False, 4, 5, 0, 0, 92, False, False, "460.00", "552.00"),
            ("JFK", True, 4.6, 5.52, 0, 0, 92, False, False, "460.00", "552.00"),
            ("LAX", True, 4, 5, 450, 520, 100, True, True, "450.00", "520.00"),
            ("FRA", True, 4, 5, 490, 640, 92, False, True, "490.00", "640.00"),
        ]
        book = self.template()
        for i, (dest, higher, buy, sell, low, high, *_) in enumerate(cases, 1):
            values = self.ref.copy()
            values[0] = f"B{i}"
            values[2] = dest
            values[12:14] = [low, high]
            book["rates"].append(values)
            book["breaks"].append([values[0], 100, buy, sell, higher])
        raw = payload(book)

        def check_cost(cost, count, higher, floor, buy, sell):
            self.assertEqual((cost["buy"], cost["sell"]), (buy, sell))
            for side, total in (("buy", buy), ("sell", sell)):
                actual = cost["rated"][side]
                self.assertEqual(
                    (Decimal(actual["units"]), actual["higher"], actual["floor"], actual["total"]),
                    (Decimal(count), higher, floor, total),
                )

        preview = self.upload(raw, trial=self.trial)
        self.assertFalse(preview["errors"])
        self.assertEqual(len(preview["lines"]), len(cases))
        for index, (line, case) in enumerate(zip(preview["lines"], cases, strict=True), 1):
            self.assertEqual(line["reference"], f"B{index}")
            self.assertEqual(line["values"]["destination"][-3:], case[0])
            check_cost(line["trial"], *case[6:])
        self.assertFalse(Rate.objects.exists())
        self.upload(raw, ticket=preview["ticket"], trial=self.trial)
        self.use(self.member("sales"), self.workspace)
        for i, case in enumerate(cases, 1):

            def compare(dest, weight, expected):
                proposal = self.create(
                    "briefs",
                    dict(
                        customer=account["id"],
                        strategy="cost",
                        text=f"Orchid Freight 空运出口 PVG → {dest} 普货 1 x LOOSE\n品名：纸样\n毛重 {weight} kg，体积 0.30 CBM",
                    ),
                )
                brief = proposal["brief"]
                self.assertFalse(brief["missing"])
                self.assertEqual(len(brief["offers"]), 1)
                offer = brief["offers"][0]
                source = RateSource.objects.get(row=i + 1)
                self.assertEqual(offer["rate_id"], source.rate_id)
                check_cost(offer, *expected)
                before = set(Quote.objects.values_list("pk", flat=True))
                done = self.call(
                    "post",
                    f"briefs/{proposal['id']}/execute",
                    dict(choice=brief["actions"][0]["key"]),
                    version=proposal["version"],
                )
                self.assertNotIn(done["quote"], before)
                result = self.call("get", f"quotes/{done['quote']}")
                self.assertEqual((result["rate"], result["state"]), (source.rate_id, "draft"))
                self.assertEqual(len(result["breakdown"]), 1)
                check_cost(result["breakdown"][0], *expected)

            compare(case[0], 92, case[6:])
            if i == 1:
                # Once actually reached, that tier applies even when advance
                # comparison was forbidden. Chargeable mass rounds to 100.5 kg.
                compare(case[0], "100.01", ("100.5", False, False, "402.00", "502.50"))
        self.assertEqual(Quote.objects.count(), 5)
        self.assertFalse(Charge.objects.exists())
