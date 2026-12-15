# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from io import BytesIO

from django.utils import timezone
from openpyxl import load_workbook

from ops.explore.service import DEFAULTS
from ops.models import Audit, Charge, Shipment

from .test_correspondence import IntakeCase
from .test_profit import EarningsCase

QUESTION = "今年中国出口美国、DDP、毛利率低于 5%、目的港费用超过原预估 20% 的空运业务"


def cond(field, op, value):
    return dict(field=field, op=op, value=value)


class ExploreCase(EarningsCase):
    def explore(self, view, status=200, **params):
        return self.call("post", "explore", dict(view=view, **params), status)

    def air(self, ref="DDP1", **changes):
        j = self.create(
            "shipments",
            dict(
                dict(
                    customer=self.customer["id"],
                    reference=ref,
                    origin="CNPVG",
                    destination="USLAX",
                    mode="air",
                    direction="export",
                    equipment="LOOSE",
                    quantity=1,
                    goods="Pump",
                    weight="120.2",
                    volume="0.31",
                    packages=5,
                    incoterm="DDP",
                ),
                **changes,
            ),
        )
        self.jobs.append(j)
        return len(self.jobs) - 1

    def business(
        self,
        ref="DDP1",
        estimate="700",
        gross="970",
        tax="10",
        stage="destination",
        unit="USD",
        **changes,
    ):
        i = self.air(ref, **changes)
        ar = self.charge(i, amount="1030")
        self.approve(dict(ar, tax="30"))
        ap = self.charge(i, amount=estimate, direction="AP", cost_stage=stage, currency=unit)
        bill = self.approve(
            dict(ap, amount=gross, tax=tax, reason="Extra stop"),
            reference=ref + "-INV",
            evidence="Signed source",
        )
        return i, ap, bill


class Queries(ExploreCase):
    def test_directory_and_all_default_projections(self):
        self.charge()
        for key in DEFAULTS:
            with self.subTest(key=key):
                result = self.explore(dict(kind=key))
                self.assertEqual(result["columns"], DEFAULTS[key].split())
        sem = self.call("get", "semantics", dict(reports="1"))
        self.assertIn("profit", [m["key"] for m in sem["reports"]])
        self.assertIn("margin_pct", [v["key"] for s in sem["subjects"] for v in s["computed"]])
        self.use(self.member("ops"), self.workspace)
        self.explore(dict(kind="shipments", columns=["customer.terms_days", "quote.buy"]), 400)
        self.explore(
            dict(kind="shipments", definition=dict(where=cond("margin_pct", "gt", 0))), 400
        )
        self.explore(dict(kind="shipments", definition=dict(where=dict(related="charges"))), 404)
        self.explore(dict(kind="charges"), 404)
        sem = self.call("get", "semantics", dict(reports="1"))
        self.assertNotIn("profit", [m["key"] for m in sem["reports"]])
        self.assertNotIn("margin_pct", [v["key"] for s in sem["subjects"] for v in s["computed"]])

    def test_filter_across_pages_relation_negation_aggregation_currency_and_xlsx(self):
        self.charge(amount="22")
        self.charge(amount="11", currency="JPY")
        self.charge(1, amount="65")
        view = dict(
            kind="charges",
            columns=["shipment.customer.name", "shipment.reference", "amount"],
            sort=["amount"],
            group=["shipment.reference"],
            definition=dict(
                where={
                    "all": [
                        {"not": cond("amount", "gt", 80)},
                        {
                            "any": [
                                cond("shipment.customer.name", "contains", "aster"),
                                cond("shipment.reference", "eq", "X"),
                            ]
                        },
                    ]
                },
                metrics=["sum:amount", "avg:amount", "distinct:shipment.customer"],
            ),
        )
        result = self.explore(view, limit=1, page=3)
        self.assertEqual(result["rows"][0]["values"]["amount"], "65.00")
        self.assertEqual(result["counts"], dict(population=3, matched=3, missing=0, excluded=0))
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(
            [(x["unit"], Decimal(x["value"])) for x in result["totals"]["sum:amount"]],
            [("JPY", 11), ("USD", 87)],
        )
        digest = result["digest"]
        res = self.client.post("/api/explore/", dict(view=view, export="xlsx", digest=digest))
        self.assertEqual(res.status_code, 200, getattr(res, "data", None))
        book = load_workbook(BytesIO(b"".join(res.streaming_content)))
        self.assertEqual(book.worksheets[0].max_row, 5)
        self.assertEqual(book.worksheets[0]["D3"].value, self.party)
        self.charge(1)
        self.explore(view, 409, export="xlsx", digest=digest)
        self.explore(view, 409, page=2, digest=digest)
        self.use(self.owner, self.remote)
        self.assertEqual(self.explore(view)["counts"]["population"], 0)
        self.explore(view, 409, export="xlsx", digest=digest)

    def test_unknown_fields_operators_types_and_temporal_boundaries_even_on_empty_table(self):
        for expr in (
            cond("weight", "lt", "NaN"),
            cond("mode", "eq", "truck?"),
            cond("packages", "contains", "1"),
            cond("stage", "sql", ""),
            {"any": []},
            {"event": {"action": "x", "from": "bad"}},
            {"unknown": True},
            dict(field="weight", op="missing", value=1),
            cond("weight", "in", []),
            cond("customer.__dict__", "eq", "a"),
        ):
            self.explore(dict(kind="cargo", definition=dict(where=expr)), 400)
        for params in [
            dict(sort=["unknown"]),
            dict(group=["xx"]),
            dict(columns=["quote.foo"]),
            dict(filters={"pickup": "a"}),
            dict(definition={"whee": 1}),
            dict(definition=dict(metrics=["sum:margin_pct"])),
        ]:
            self.explore(dict(kind="shipments", **params), 400)

    def test_established_criteria_links_and_ternary_results(self):
        i = self.air()
        self.charge(i)
        relation = dict(related="charges", where=cond("amount", "gt", 100))
        self.assertEqual(
            self.explore(dict(kind="shipments", definition=dict(where=relation)))["counts"][
                "matched"
            ],
            1,
        )
        self.assertEqual(
            self.explore(
                dict(kind="shipments", definition=dict(where=dict(relation, exists=False)))
            )["counts"]["matched"],
            2,
        )
        missing = dict(field="weight", op="missing")
        self.assertEqual(
            self.explore(dict(kind="shipments", definition=dict(where=missing)))["counts"][
                "matched"
            ],
            2,
        )
        view = dict(
            kind="shipments",
            columns=["number", "weight", "calc_ratio"],
            definition=dict(
                calculations=[
                    dict(
                        key="calc_ratio",
                        title="Weight ratio",
                        op="ratio",
                        left="weight",
                        right="weight",
                    )
                ],
                where=cond("calc_ratio", "gte", 100),
            ),
        )
        res = self.explore(view)
        self.assertEqual(res["counts"], dict(population=3, matched=1, missing=2, excluded=0))
        self.assertEqual(Decimal(res["rows"][0]["values"]["calc_ratio"]), 100)
        self.assertEqual(len(self.explore(view, sample="missing")["rows"]), 2)
        self.assertTrue(self.explore(view, sample="missing")["rows"][0]["missing"])

    def test_time_travel_event_changes_and_free_text(self):
        job = self.jobs[0]
        at = timezone.now().isoformat()
        self.call(
            "patch",
            "shipments/" + str(job["id"]),
            dict(reference="NEW-VALUE", notes="oxygen customer"),
            version=job["version"],
        )
        v = dict(
            kind="shipments",
            columns=["reference", "customer.name"],
            definition=dict(as_of=at, where=dict(text="po-01")),
        )
        old = self.explore(v)["rows"][0]
        self.assertEqual(old["values"]["reference"], "PO-01")
        self.assertEqual(old["values"]["customer.name"], self.party)
        self.assertTrue(old["seal"])
        self.assertTrue(old["revision"])
        v["columns"].append("margin_pct")
        self.explore(v, 400)
        action = Audit.objects.filter(resource="shipment", target=job["id"]).latest("pk").action
        query = dict(
            kind="shipments",
            definition=dict(
                where=dict(
                    all=[
                        dict(event=dict(action=action)),
                        dict(changed=dict(field="reference", **{"from": at})),
                        dict(text="oxygen"),
                    ]
                )
            ),
        )
        r = self.explore(query)["rows"]
        self.assertEqual([q["id"] for q in r], [job["id"]])
        self.assertTrue(any("oxygen" in p.get("excerpt", "") for p in r[0]["sources"]))


class Destination(ExploreCase):
    def test_profit_tax_baseline_unclassified_and_credit(self):
        i, ap, bill = self.business()
        view = dict(
            kind="shipments",
            columns=[
                "number",
                "actual_profit",
                "actual_revenue",
                "actual_cost",
                "destination_estimate",
                "destination_cost",
                "margin_pct",
                "destination_overrun_pct",
            ],
            filters=dict(mode="air"),
        )
        row = self.explore(view)["rows"][0]
        v = row["values"]
        self.assertEqual(
            (v["actual_profit"], v["actual_revenue"], v["actual_cost"]),
            ("40.00", "1000.00", "960.00"),
        )
        self.assertEqual(Decimal(v["margin_pct"]), 4)
        self.assertEqual(v["destination_estimate"], "700.00")
        self.assertTrue(any(x["kind"] == "charges" and x["tax"] == "10.00" for x in row["sources"]))
        self.adjust(bill, kind="reduce", items=[dict(charge=ap["charge"], amount="121", tax="1")])
        v = self.explore(view)["rows"][0]["values"]
        self.assertEqual(Decimal(v["destination_overrun_pct"]), 20)
        self.assertEqual(Decimal(v["destination_cost"]), 840)
        charge = Charge.objects.get(pk=ap["charge"])
        path = f"charges/{charge.pk}/classify"
        edit = dict(cost_stage="unclassified", reason="Wrong destination")
        self.call("post", path, edit, version=charge.version)
        self.call("post", path, edit, 409, charge.version)
        self.assertIsNone(self.explore(view)["rows"][0]["values"]["destination_overrun_pct"])
        self.assertEqual(Audit.objects.filter(action="classify", target=charge.pk).count(), 1)
        self.assertEqual(Shipment.objects.get(pk=self.jobs[i]["id"]).incoterm, "DDP")

    def test_mixed_amounts_need_approved_valuation(self):
        self.business(unit="JPY", estimate="100000", gross="144000", tax="0")
        view = dict(
            kind="shipments", columns=["margin_pct", "destination_cost"], filters=dict(mode="air")
        )
        raw = self.explore(view)["rows"][0]
        self.assertIsNone(raw["values"]["margin_pct"])
        sid = self.rate()
        meta = self.call("get", "explore", dict(valuation_on=self.date()))
        self.assertIn(sid, [rate["id"] for rate in meta["choices"]])
        self.assertTrue({"USD", "JPY"}.issubset(meta["units"]))
        view["definition"] = dict(
            valuation=dict(currency="USD", sheet=sid, valuation_on=self.date())
        )
        result = self.explore(view)
        self.assertEqual(Decimal(result["rows"][0]["values"]["margin_pct"]), 4)
        self.assertEqual(result["basis"]["valuation"]["id"], sid)
        self.use(self.member("sales"), self.workspace)
        self.explore(view, 403)

    def test_air_china_us_ddp_question_respects_every_condition_and_strict_bounds(self):
        i, _, _ = self.business()
        self.business("LOW", gross="960")
        self.business("EXACT20", estimate="800")
        self.business("EXACT5", gross="960", estimate="500")
        self.business("PEND", stage="unclassified")
        self.air("PENDING")
        self.air("CIF", incoterm="CIF")
        self.air("EU", destination="DEFRA")
        self.air("IMPORT", direction="import")
        self.air("FRA", origin="DEFRA")
        previous = self.air("EARLY")
        Shipment.objects.filter(pk=self.jobs[previous]["id"]).update(
            created_at=timezone.now().replace(year=timezone.now().year - 1, month=6, day=1)
        )
        data = self.call("post", "assist", dict(question=QUESTION, work={}))
        interaction = data["interaction"]
        self.assertEqual(interaction["level"], 2)
        self.assertEqual(
            interaction["view"]["filters"],
            dict(
                mode="air", direction="export", from_country="CN", to_country="US", incoterm="DDP"
            ),
        )
        result = interaction["result"]
        self.assertEqual(result["counts"], dict(population=13, matched=1, missing=2, excluded=10))
        self.assertEqual(data["sources"][0]["id"], self.jobs[i]["id"])
        page = self.explore(interaction["view"], digest=result["digest"])
        self.assertEqual(page["rows"][0]["id"], self.jobs[i]["id"])
        self.assertEqual(len(self.explore(interaction["view"], sample="missing")["rows"]), 2)
        for text in (
            "查询今年中国出口到美国、贸易条款为 DDP、毛利率低于 5%、目的港费用超过原预估 20% 的空运业务。",
            "Show this year air exports from China to the US, DDP, gross margin below 5%, destination costs over the initial estimate by 20%",
        ):
            other = self.call("post", "assist", dict(question=text, work={}))
            self.assertEqual(other["interaction"]["result"]["counts"], result["counts"])
        follow = self.call(
            "post", "assist", dict(question=QUESTION + "，按客户分组，用柱状图展示", work={})
        )
        self.assertEqual(follow["interaction"]["result"]["counts"], result["counts"])
        self.assertEqual(follow["interaction"]["view"]["group"], ["customer_name"])
        self.assertEqual(follow["interaction"]["view"]["definition"]["chart"], "bar")
        self.assertIn("已开账未税金额", follow["answer"])
        self.call(
            "post", "assist", dict(question=QUESTION + "，按客户分组，再审批账单", work={}), 400
        )
        self.call("post", "assist", dict(question=QUESTION + "，并且存在假字段", work={}), 400)
        self.use(self.member("ops"), self.workspace)
        self.call("post", "assist", dict(question=QUESTION, work={}), 400)

    def test_view_commands_build_valid_grouped_aggregate_and_chart(self):
        self.air()
        view = self.call(
            "post",
            "assist",
            dict(question="打开空运出口单票，按目的地分组，汇总毛重，用柱状图展示", work={}),
        )["interaction"]["view"]
        self.assertEqual(view["definition"], dict(metrics=["count", "sum:weight"], chart="bar"))
        self.assertEqual(view["layout"], "chart")
        self.assertEqual(
            Decimal(self.explore(view)["groups"][0]["metrics"]["sum:weight"][0]["value"]),
            Decimal("120.2"),
        )


class OriginalSearch(IntakeCase):
    def test_mail_text_and_attachment_evidence_missing_index(self):
        _, entry = self.data()
        view = dict(
            kind="inbox",
            columns=["number", "subject"],
            definition=dict(where=dict(text="Packages,Volume")),
        )
        matched = self.call("post", "explore", dict(view=view))
        self.assertEqual([row["id"] for row in matched["rows"]], [entry["id"]])
        proof = matched["rows"][0]["sources"][0]
        self.assertEqual(proof["kind"], "attachments")
        self.assertTrue(proof["checksum"])
        view["definition"]["where"] = dict(text="展示样品")
        self.assertEqual(self.call("post", "explore", dict(view=view))["counts"]["matched"], 1)
        from ops.models import Attachment

        Attachment.objects.filter(pk=proof["id"]).update(text="")
        view["definition"]["where"] = dict(text="not indexed")
        sample = self.call("post", "explore", dict(view=view, sample="missing"))
        self.assertEqual(sample["counts"]["missing"], 1)
        self.assertFalse(sample["rows"][0]["sources"][0]["indexed"])
