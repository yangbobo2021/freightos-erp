# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.dialogue.models import WorkThread
from ops.models import Payment, Shipment, Task

from .test_billing import BillCase
from .test_funds import FundsCase


class ViewCommands(BillCase):
    def ref(self, index=0):
        job = self.jobs[index]
        return dict(kind="shipments", id=job["id"], version=job["version"])

    def ask(self, question, view, work=None, status=200):
        scope = dict(view=view)
        if work:
            scope["thread"] = work["uid"]
        return self.call(
            "post",
            "assist",
            dict(question=question, work=scope),
            status,
            work["version"] if work else None,
        )

    def test_recall_the_selected_file_without_assuming_the_first_visible_job(self):
        self.ask("回查本票原件", {}, status=400)
        self.ask("Trace shipment evidence", dict(selected=[self.ref(), self.ref(1)]), status=400)
        for question, files in (("查看本票凭据", False), ("Open job originals", True)):
            data = self.ask(question, dict(selected=[self.ref(1)], visible=[self.ref()]))
            result = data["interaction"]
            self.assertEqual(result["level"], 1)
            view = result["view"]
            self.assertEqual(view["route"], f"/shipments/{self.jobs[1]['id']}")
            self.assertEqual(view["selected"], [self.ref(1)])
            self.assertEqual(view["filters"], {"tab": "proof", **({"files": "1"} if files else {})})

    def test_switch_filter_group_then_selection_under_manual_sort(self):
        data = self.ask(
            "打开空运出口单票，按毛重降序，只显示编号、客户、目的地，按目的地分组，高亮异常", {}
        )
        result = data["interaction"]
        self.assertEqual(result["level"], 1)
        view = result["view"]
        self.assertEqual(view["filters"], {"direction": "export", "mode": "air"})
        self.assertEqual(view["group"], ["destination"])
        self.assertEqual(view["columns"], ["number", "customer_name", "destination"])
        self.assertEqual(view["sort"], ["-weight"])
        self.assertEqual(view["definition"]["mark"], "exceptions")
        changed = {
            **view,
            "filters": {"mode": "ocean"},
            "sort": ["reference"],
            "visible": [self.ref(1), self.ref()],
        }
        next_turn = self.ask("选中第2行，展开原始凭据", changed, data["work"])
        view = next_turn["interaction"]["view"]
        self.assertEqual(view["filters"], {"mode": "ocean"})
        self.assertEqual(view["sort"], ["reference"])
        self.assertEqual(view["evidence"], [self.ref()])
        item = self.call("get", "threads/" + data["work"]["uid"])
        self.assertEqual(item["references"][0]["current"]["reference"], "PO-01")
        next_turn = self.ask(
            "clear filters, group by origin, sort by gross weight ascending", view, item
        )
        end = next_turn["interaction"]["view"]
        self.assertEqual(end["filters"], {})
        self.assertEqual(end["group"], ["origin"])
        self.assertEqual(end["sort"], ["weight"])
        self.assertNotIn("visible", end)

    def test_manual_and_assistant_drafts_require_preview_and_confirmation(self):
        view = {"selected": [self.ref()], "kind": "shipments"}
        proposed = self.ask("帮我为这票新建一个明天到期的紧急任务，核对装箱单", view)
        draft = proposed["interaction"]["draft"]
        self.assertEqual(proposed["interaction"]["level"], 3)
        self.assertEqual(draft["action"], "tasks.create")
        self.assertEqual(draft["arguments"]["title"], "核对装箱单")
        self.assertEqual(draft["arguments"]["priority"], "high")
        uid = proposed["work"]["uid"]
        draft["arguments"]["notes"] = "主管已核实"
        edit = self.call(
            "patch", "threads/" + uid, dict(draft=draft), version=proposed["work"]["version"]
        )
        revised = self.ask("任务标题改为核对客户装箱单", view, edit)
        self.assertEqual(revised["interaction"]["draft"]["arguments"]["notes"], "主管已核实")
        preview = self.create(
            "threads/" + uid + "/preview",
            {**revised["interaction"]["draft"], "channel": "ai"},
            version=revised["work"]["version"],
        )["proposal"]
        self.assertFalse(Task.objects.exists())
        self.call(
            "post",
            "actions/" + preview["uid"],
            dict(confirm=True, fingerprint=preview["fingerprint"]),
        )
        self.assertEqual(Task.objects.get().title, "核对客户装箱单")
        self.assertEqual(Task.objects.get().notes, "主管已核实")

    def test_change_shows_before_values_and_stale_commands_do_not_auto_update(self):
        view = {"selected": [self.ref()], "kind": "shipments"}
        proposal = self.ask("把这票客户参考号改为 PO-NEW", view)
        change = proposal["interaction"]["form"]["diff"]
        self.assertEqual(
            change, [dict(key="reference", before="PO-01", known=True, after="PO-NEW")]
        )
        self.assertEqual(Shipment.objects.get(pk=self.ref()["id"]).reference, "PO-01")
        self.call(
            "patch",
            "shipments/" + str(self.ref()["id"]),
            dict(reference="PO-03"),
            version=self.ref()["version"],
        )
        self.ask("Change reference to PO-04", view, status=409)
        self.assertEqual(WorkThread.objects.count(), 1)

    def test_unknown_instructions_excluded_fields_and_foreign_sources_are_not_applied(self):
        self.ask("打开空运出口单票，按未知业务价格降序", {}, status=400)
        self.ask("打开货物，筛选重量为150且非法条件", {}, status=400)
        self.ask("选中第3行", {"visible": [self.ref()]}, status=400)
        self.assertFalse(WorkThread.objects.exists())
        self.use(self.owner, self.remote)
        self.call(
            "post",
            "views/adjust",
            dict(operations=[dict(op="evidence", records=[self.ref()])]),
            404,
        )
        self.use(self.member("viewer"), self.workspace)
        self.ask("open bills", {}, status=404)
        self.ask("Prepare task: check gross weight", dict(selected=[self.ref()]), status=403)
        self.call(
            "post",
            "views/adjust",
            dict(
                operations=[dict(op="open", kind="shipments"), dict(op="columns", value=["quote"])]
            ),
            400,
        )
        self.call(
            "post",
            "views/adjust",
            dict(operations=[dict(op="execute", action="bills.approve")]),
            400,
        )
        self.assertFalse(WorkThread.objects.exists())
        self.assertFalse(Task.objects.exists())


class StatedPayments(FundsCase):
    def select(self, item):
        return dict(
            kind="charges",
            selected=[dict(kind="charges", id=item["charge"], version=item["version"])],
        )

    def ask(self, text, view, status=200, work=None):
        context = dict(view=view)
        if work:
            context["thread"] = work["uid"]
        # A complete or malformed settlement instruction stays on the local path.
        return self.call(
            "post",
            "assist",
            dict(question=text, mode="openai", work=context),
            status,
            work["version"] if work else None,
        )

    def test_stated_receipt_and_payment_resolve_direction_and_precision_without_posting(self):
        ar = self.invoice(direction="AR", amount="1245.127", currency="KWD")
        ap = self.invoice(ref="AP-2", amount="800.00")
        for item, words, total, reference in (
            (ar, "登记收款 KWD 1,100.113，今天，银行流水号 R-537", "1100.113", "R-537"),
            (
                ar,
                f"为这笔应收准备登记收款并核销 100 KWD，到账日期 {self.date()}，流水号：R-1",
                "100.000",
                "R-1",
            ),
            (ar, "Record a receipt of KWD 250.21 today, reference HK011", "250.210", "HK011"),
            (
                ap,
                f"Prepare a partial payment of USD 120 on {self.date()}, ref AP-922",
                "120.00",
                "AP-922",
            ),
            (ap, "准备付款 120.35 USD，付款日今天，流水号 B-1", "120.35", "B-1"),
        ):
            with self.subTest(words=words):
                response = self.ask(words, self.select(item))
                self.assertEqual(response["mode"], "local")
                step = response["interaction"]
                self.assertEqual(step["level"], 3)
                draft = step["draft"]
                self.assertEqual(
                    (draft["action"], draft["target"], draft["version"]),
                    ("charges.pay", item["charge"], item["version"]),
                )
                self.assertEqual(
                    draft["arguments"], dict(reference=reference, paid_on=self.date(), amount=total)
                )
        self.assertFalse(Payment.objects.exists())

    def test_malformed_inconsistent_and_old_receipts_stop_before_any_draft(self):
        item = self.invoice(direction="AR")
        active = self.select(item)
        for words in (
            "登记付款 USD 30，今天，流水号 B3",
            "登记收款 USD 30，付款日期今天，流水号 B3",
            "登记收款 USD 30，2025-02-29，流水号 B3",
            f"登记收款 USD 30，{self.date(1)}，流水号 B3",
            "登记收款 USD 1.001，今天，流水号 B3",
            "登记收款 EUR 30，今天，流水号 B3",
            "登记收款 30，今天，流水号 B3",
            "登记收款 USD 1,10，今天，流水号 B3",
            "登记收款 USD 30，今天",
            "登记收款 USD 30，今天，流水号 B3，同时确认",
            "Record receipt USD 30 today, reference B3 then issue a payment",
        ):
            with self.subTest(text=words):
                self.ask(words, active, 400)
        text = "登记收款 USD 30，今天，流水号 B3"
        self.ask(text, {}, 400)
        other = self.select(self.invoice(index=1, ref="INV-OTHER", direction="AR"))
        self.ask(text, dict(selected=active["selected"] + other["selected"]), 400)
        self.ask(text, self.select(dict(item, version=1)), 409)
        self.use(self.member("ops"), self.workspace)
        self.ask(text, active, 403)
        self.assertFalse(WorkThread.objects.exists())
        self.assertFalse(Payment.objects.exists())

    def test_next_instruction_cannot_replace_a_reviewed_or_edited_draft(self):
        item = self.invoice(direction="AR")
        active = self.select(item)
        response = self.ask("登记收款 USD 30，今天，流水号 R-1", active)
        work = response["work"]
        draft = response["interaction"]["draft"]
        draft["arguments"]["amount"] = "35"
        uid = "threads/" + work["uid"]
        edited = self.call("patch", uid, dict(draft=draft), version=work["version"])
        other = "登记收款 USD 40，今天，流水号 R-2"
        self.ask(other, active, 400, edited)
        self.assertEqual(self.call("get", uid)["draft"], draft)
        preview = self.create(
            uid + "/preview", dict(draft, channel="ai"), version=edited["version"]
        )
        self.ask(other, active, 400, preview["work"])
        state = self.call("get", uid)
        self.assertEqual(state["proposal"], preview["proposal"]["uid"])
        self.assertFalse(Payment.objects.exists())
        request = dict(confirm=True, fingerprint=preview["proposal"]["fingerprint"])
        for _ in range(2):
            self.call("post", "actions/" + state["proposal"], request)
        self.assertEqual(Payment.objects.get().amount, 35)
