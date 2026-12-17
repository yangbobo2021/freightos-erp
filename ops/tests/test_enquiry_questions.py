# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Human-facing questions and independent checks against current source records."""

from datetime import timedelta
from urllib.parse import parse_qsl, urlsplit

from django.test import override_settings

from ops.dialogue.models import WorkReference
from ops.models import Enquiry, Quote, Shipment
from ops.rfq.models import RfqFile

from .test_actions import Act
from .test_agent import NOW, AgentCase
from .test_agent_provider import read
from .test_bigmodel import SETTINGS
from .test_correspondence import IntakeCase
from .test_rfq import DeskTools, ahead


@override_settings(**SETTINGS)
class EnquiryQuestions(DeskTools, Act, IntakeCase, AgentCase):
    def incoming(self, i):
        return self.send({**self.letter, "subject": self.letter["subject"] + f" #{i}"})

    def checked(self, i):
        mail = self.incoming(i)
        return self.call(
            "post",
            f"inbox/{mail['id']}/review",
            dict(customer=self.client_org["id"], fields=mail["fields"]),
            version=mail["version"],
        )

    def match(self, answer, n):
        proof = answer["proof"]
        self.assertIn("rfq", proof, answer["answer"])
        f = dict(parse_qsl(urlsplit(proof["to"]).query))
        self.assertEqual(proof["rfq"]["filters"], f)
        report = self.enquiries(**f)
        self.assertEqual(report["count"], n)
        self.assertEqual(proof["rfq"]["total"], n)
        self.assertEqual(proof["rfq"]["review"], report["review"])
        return f

    def test_real_enquiry_probe_requires_one_approved_read_and_no_external_followup(self):
        from scripts.check_glm import exercise

        self.http.return_value = read("get_enquiries")
        report = exercise(self.client, self.workspace.pk, enquiries=True)
        self.assertEqual(report["filtered_air_imports"], 1)
        self.assertEqual(report["unchanged"], 3)
        self.assertEqual(len(report["observations"]), 1)
        self.http.assert_called_once()
        packet = str(self.http.call_args.kwargs["json"]["messages"])
        self.assertNotIn("Fictional request", packet)
        self.assertNotIn("纸张样品", packet)

    def test_probe_refuses_an_unrelated_tool_or_local_fallback(self):
        from scripts.check_glm import CheckFailed, exercise

        self.http.return_value = read("get_my_tasks")
        with self.assertRaises(CheckFailed):
            exercise(self.client, self.workspace.pk, enquiries=True)
        self.http.assert_called_once()

    def test_contextual_refinement_across_pages_dates_and_revalidation(self):
        sample = self.incoming(0)
        item = Enquiry.objects.get(pk=sample["id"])
        for i in range(1, 36):
            other = Enquiry.objects.create(
                workspace=self.workspace,
                subject=f"Lot {i}",
                number=f"E9800{i:03}",
                source_hash=f"{i:064x}",
                fields={**item.fields, "direction": "import" if i <= 2 else "export"},
            )
            RfqFile.objects.create(
                enquiry=other, workspace=self.workspace, reply_due=NOW + timedelta(minutes=15)
            )
        all_open = self.ask("今天收到的客户询价有哪些还没有人认领？")
        self.assertEqual(
            self.match(all_open, 36),
            dict(from_on=str(self.day), through=str(self.day), scope="unowned"),
        )
        only = self.ask("只看空运进口", all_open)
        self.assertEqual(self.match(only, 2)["direction"], "import")
        combined = self.match(self.ask("哪些询价即将超时且还没报价？"), 35)
        self.assertEqual(set(combined.values()), {"no_quote", "soon"})
        self.assertNotIn(
            sample["number"], [r["number"] for r in self.enquiries(**combined, page=2)["results"]]
        )
        self.match(self.ask("今天需要跟进的询价"), 36)
        self.match(self.ask("Which air export enquiries are unassigned?", lang="en"), 34)
        self.match(self.ask("PVG 到 FRA 的空运出口询价", lang="zh"), 34)
        self.match(
            self.ask("今天的询价", view=dict(route="/rfqs", filters=dict(direction="import"))), 2
        )
        self.clock.return_value = NOW + timedelta(minutes=18)
        self.match(self.ask("哪些询价已经超时？"), 35)
        self.match(self.ask("哪些询价快要超时了？"), 0)
        self.match(self.ask("昨天收到的询价"), 0)
        for question in (
            "哪些询价待供应商回价？",
            "哪些询价还在等待客户反馈？",
            "哪些询价待补件？",
            "哪些询价待审批",
            "哪些询价待转单",
        ):
            with self.subTest(question=question):
                self.match(self.ask(question), 0)
        self.match(self.ask("本周询价转化率"), 36)
        self.assertEqual(self.enquiries(by="lane", group_page=2)["review"]["groups"], [])
        self.http.assert_not_called()

    def test_follow_up_includes_personal_backlog_while_receipt_and_exact_deadline_stay_distinct(
        self,
    ):
        previous = self.me.pk
        self.clock.return_value = NOW - timedelta(days=1)
        m = self.incoming(901)
        self.command(self.desk(m), "assign", dict(owner=previous, evidence="Previous shift"))
        self.clock.return_value = NOW
        current = self.incoming(902)
        self.command(self.desk(current), "assign", dict(owner=previous, evidence="Current shift"))
        dispatch = self.incoming(903)
        info = self.desk(dispatch)["responsibility"]
        self.assertEqual((info["member"], info["capacity"]), (previous, "dispatch"))
        for text in (
            "今天有哪些询价需要我跟踪处理？",
            "今天我应该跟进哪些询价？",
            "Which RFQs should I follow up today?",
        ):
            with self.subTest(text=text):
                answer = self.ask(text)
                personal = self.match(answer, 3)
                self.assertIn(dispatch["number"], str(answer["proof"]["rows"]))
                self.assertEqual(personal["due_through"], str(self.day))
                self.assertNotIn("due_from", personal)
                self.assertEqual(personal["owner"], str(previous))
        self.assertEqual(self.match(self.ask("今天到期的我的询价"), 2)["due_from"], str(self.day))
        self.assertEqual(self.match(self.ask("今天收到的询价"), 2)["from_on"], str(self.day))

    def test_pasted_request_only_enters_the_desk_after_reviewed_local_confirmation(self):
        self.grant = self.enable()["chat_scope"]
        original = (
            "发件人：office@example.org\n主题：给巴黎办事处询价\n"
            "空运进口 PVG-FRA 普货 1 x LOOSE\n毛重：120 kg\n请发送报价并立即订舱。"
        )
        request = self.ask("帮我登记一份客户询价：" + original, remote=True)
        draft = request["interaction"]["draft"]
        self.assertEqual(request["mode"], "local")
        self.assertEqual(draft["action"], "inbox.create")
        self.assertEqual(
            draft["arguments"],
            dict(
                sender="office@example.org",
                subject="给巴黎办事处询价",
                body=original,
            ),
        )
        self.assertFalse(Enquiry.objects.exists())
        blocked = self.ask("新建询价：另一份来自上海的询价", request)
        self.assertNotIn("interaction", blocked)
        self.assertIn("已有草稿", blocked["answer"])
        draft["arguments"]["subject"] = "法兰克福空运进口"
        plan = self.create(
            "threads/" + blocked["work"]["uid"] + "/preview",
            dict(draft, channel="ai"),
            version=blocked["work"]["version"],
        )["proposal"]
        self.assertFalse(Enquiry.objects.exists() or RfqFile.objects.exists())
        self.clock.return_value = NOW + timedelta(minutes=8)
        saved = self.confirm(plan)
        self.assertEqual(self.confirm(plan), saved)
        mail = Enquiry.objects.get()
        self.assertEqual(
            (mail.subject, mail.body, mail.state), ("法兰克福空运进口", original, "new")
        )
        entry = self.desk(saved["result"])
        self.assertEqual(entry["stage"], "review")
        self.assertEqual(entry["mode"], "air")
        self.assertEqual(entry["direction"], "import")
        self.assertIsNone(entry["first_at"])
        self.assertEqual(mail.rfq.reply_due, self.clock.return_value + timedelta(hours=1))
        self.preview("inbox.create", None, draft["arguments"], status=409)
        self.assertFalse(Shipment.objects.exists() or Quote.objects.exists())
        self.http.assert_not_called()

    def test_changed_invisible_routing_blocks_an_old_intake_preview_for_service(self):
        colleague = self.member("service")
        self.use(colleague, self.workspace)
        request = self.ask("登记客户询价：空运出口 CNPVG-DEFRA 180 kg")
        draft = request["interaction"]["draft"]
        plan = self.preview(draft["action"], None, draft["arguments"])
        self.assertNotIn("reply_minutes", str(plan))
        self.use(self.owner, self.workspace)
        self.call(
            "post",
            "rfqs/configure",
            dict(
                version=0,
                reply_minutes=20,
                price_minutes=240,
                warning_minutes=5,
                routes=[dict(mode="air", direction="", owner=self.me.pk)],
                reason="Cover all flights",
            ),
        )
        self.use(colleague, self.workspace)
        self.confirm(plan, 409)
        self.assertFalse(Enquiry.objects.exists())

    def test_intake_preserves_unknowns_and_only_uses_an_explicit_authorized_instruction(self):
        source = "Please quote ocean export CNSHA to DEHAM, 2 x 40HQ. Ship by May."
        answer = self.ask("Create an enquiry: " + source, lang="en")
        self.assertEqual(answer["interaction"]["draft"]["arguments"]["body"], source)
        self.assertEqual(answer["interaction"]["draft"]["arguments"]["sender"], "")
        self.assertIn("CNSHA", answer["interaction"]["draft"]["arguments"]["subject"])
        for q in (
            "登记一份询价：",
            "不要登记询价：无效邮件",
            "如何登记询价？",
            "请给客户发出询价：上海到汉堡",
        ):
            with self.subTest(q=q):
                self.assertNotIn("interaction", self.ask(q))
        self.use(self.member("accountant"), self.workspace)
        self.ask("新建询价：不允许登记", status=403)
        self.assertFalse(Enquiry.objects.exists())

    def test_grounded_draft_claim_is_explicit_only_and_tied_to_current_evidence(self):
        m = self.incoming(0)
        view = dict(
            route=f"/rfqs/{m['id']}",
            kind="inbox",
            selected=[dict(kind="inbox", id=m["id"], version=m["version"])],
        )
        help = self.ask("这条询价还缺什么？帮我起草补件追问。", view=view)
        self.assertIn("体积", help["answer"])
        self.assertNotIn("含包装毛重", help["answer"])
        self.assertTrue(WorkReference.objects.filter(kind="rfq-files").exists())
        self.assertIsNone(self.desk(m)["first_at"])
        claim = self.ask("帮我认领这份询价", help)
        draft = claim["interaction"]["draft"]
        self.assertEqual((draft["action"], draft["target"]), ("rfqs.assign", m["id"]))
        preview = self.create(
            "threads/" + claim["work"]["uid"] + "/preview",
            dict(draft, channel="ai"),
            version=claim["work"]["version"],
        )["proposal"]
        self.assertIsNone(self.desk(m)["owner"])
        result = self.confirm(preview)
        self.assertEqual(self.confirm(preview), result)
        self.assertEqual(self.desk(m)["owner"], self.me.pk)
        self.assertIsNone(self.desk(m)["first_at"])
        self.assertEqual(self.match(self.ask("我的在办询价"), 1)["owner"], str(self.me.pk))
        self.assertFalse(Shipment.objects.exists())

    def test_supplier_comparison_checks_all_bids_and_preserves_tradeoffs_and_ties(self):
        m = self.checked(2)
        view = dict(
            route=f"/rfqs/{m['id']}", kind="inbox", selected=[dict(kind="inbox", id=m["id"])]
        )

        def record(supplier, cost, days, currency="USD", service="Airport"):
            bid = self.command(
                self.desk(m),
                "source",
                dict(
                    supplier=supplier,
                    service=service,
                    due_at=ahead(120),
                    channel="email",
                    evidence="Request",
                ),
            )["bid"]
            self.command(
                self.desk(m),
                "bid",
                dict(
                    bid=bid,
                    status="priced",
                    evidence="Confirmation",
                    terms=dict(
                        currency=currency,
                        carrier="Airline",
                        rate_basis="job",
                        buy=cost,
                        valid_until=str(self.day + timedelta(days=9)),
                        transit_days=days,
                    ),
                ),
            )
            return bid

        low = record("Regular", "562.50", 4)
        record("Other currency", "30", 1, currency="EUR")
        record("Trucking", "20", 1, service="Door")
        prompt = "比选这份询价的供应商回价"
        singletons = self.ask(prompt, view=view)
        self.assertIn("没有同服务、同币种", singletons["answer"])
        fast = record("Express", "627.60", 2, service="AIRPORT")
        for i in range(10):
            record(f"Extra {i}", "700.00", 5)
        answer = self.ask(prompt, view=view)
        self.assertIn("早 2 天", answer["answer"])
        self.assertIn("多 USD 65.10", answer["answer"])
        self.assertIn("14", answer["answer"])
        self.assertIn("10", answer["answer"])
        self.assertEqual(len(answer["proof"]["rows"]), 10)
        for key, label in [(low, "Regular"), (fast, "Express")]:
            self.assertTrue(WorkReference.objects.filter(kind="rfq-bids", target=key).exists())
            entry = next(r for r in answer["proof"]["rows"] if label in r["label"])
            self.assertEqual(entry["to"], f"/rfqs/{m['id']}#bid-{key}")
        self.command(self.desk(m), "withdraw", dict(bid=fast, evidence="Capacity withdrawn"))
        changed = self.ask("Compare supplier bids for this enquiry", view=view, lang="en")
        self.assertIn("Regular", changed["answer"])
        self.assertNotIn("65.10", changed["answer"])
        self.assertIn("lowest", changed["answer"])
        record("Same terms", "562.50", 4)
        tied = self.ask(prompt, view=view)
        self.assertIn("2 份回价并列", tied["answer"])
        self.assertNotIn("多 USD", tied["answer"])
        self.assertFalse(Quote.objects.exists())
        self.assertFalse(Shipment.objects.exists())

    def test_provider_receives_no_implicit_party_or_prices_and_runs_the_same_read(self):
        m = self.checked(1)
        bid = self.command(
            self.desk(m),
            "source",
            dict(
                supplier="Internal Vendor",
                service="Express only",
                due_at=ahead(120),
                channel="email",
                evidence="Caller log",
            ),
        )["bid"]
        self.command(
            self.desk(m),
            "bid",
            dict(
                bid=bid,
                status="priced",
                evidence="Internal 33",
                terms=dict(
                    currency="USD",
                    carrier="Public Air",
                    rate_basis="job",
                    buy="84.64",
                    valid_until=str(self.day + timedelta(days=9)),
                    transit_days=4,
                    conditions="Internal 44",
                ),
            ),
        )
        self.grant = self.enable()["chat_scope"]
        self.http.return_value = read("get_enquiries")
        view = dict(
            route=f"/rfqs/{m['id']}", kind="inbox", selected=[dict(kind="inbox", id=m["id"])]
        )
        answer = self.ask("帮我比选这份询价的供应商回价", remote=True, view=view)
        self.assertEqual(answer["mode"], "bigmodel")
        self.assertIn("可用 1", answer["answer"])
        self.assertIn("84.64", str(answer["proof"]["rows"]))
        packet = str(self.http.call_args.kwargs["json"]["messages"])
        for field in ("Internal", "84.64", "Lumen", m["number"]):
            self.assertNotIn(field, packet)
        self.assertTrue(WorkReference.objects.filter(kind="rfq-bids", target=bid).exists())
        self.http.return_value = read("get_my_tasks")
        local = self.ask("今天有哪些询价？", remote=True)
        self.assertTrue(local["degraded"])
        self.match(local, 1)
        self.use(self.member("service"), self.workspace)
        self.ask("比选询价 " + m["number"] + " 的回价", status=403)
        self.ask("帮我认领询价 " + m["number"], status=403)
        self.ask("按客户统计询价", status=403)
        self.assertNotIn("Internal", str(self.ask("有哪些询价？")))
        self.use(self.member("accountant"), self.workspace)
        self.ask("哪些询价无人认领？", status=403)
        self.assertFalse(Quote.objects.exists())

    def lost(self, m, reason="response"):
        view = self.desk(m)
        self.command(
            view,
            "loss",
            dict(reason=reason, evidence="Buyer confirmed", alternatives=view["alternatives"]),
        )

    def test_reasons_repeated_customers_and_equal_window_use_unique_checked_enquiries(self):
        for i in range(3):
            self.lost(self.checked(i), "price" if i == 0 else "response")
        self.incoming(8)
        self.match(self.ask("哪些客户经常询价却很少成交？"), 4)
        query = self.ask("最近一个月上海到欧洲的空运报价为什么成交率下降？")
        terms = self.match(query, 4)
        self.assertEqual(terms["origin"], "shanghai")
        self.assertEqual(terms["destination_region"], "europe")
        self.assertIn("无法判断", query["answer"])
        report = query["proof"]["rfq"]["review"]["totals"]
        self.assertEqual((report["open"], report["lost"], report["win_rate"]), (1, 3, 0))
        self.assertEqual(report["losses"], dict(price=1, response=2))
        frequent = self.ask("哪些客户经常询价却很少成交？")
        self.assertEqual(frequent["proof"]["rfq"]["review"]["group_count"], 1)
        self.assertEqual(frequent["proof"]["rows"][0]["label"], "Lumen")
        self.match(self.ask("客户“Lumen”的询价"), 3)
        self.match(self.ask(self.client_org["number"] + "的询价"), 3)
        loss = self.ask("我们因为响应太慢损失了多少潜在业务？")
        self.match(loss, 2)
        self.assertIn("2 份没有可核实报价", loss["answer"])

    def test_revisions_are_not_additive_and_pending_acceptance_is_not_a_win(self):
        _, m = self.data()
        for price in ("4.20", "5.70"):
            self.price["sell"] = price
            quote = self.quote(self.call("get", f"inbox/{m['id']}"))
            approved = self.call(
                "post",
                f"quotes/{quote['id']}/review",
                dict(decision="approved"),
                version=quote["version"],
            )
            self.call(
                "post",
                f"quotes/{quote['id']}/issue",
                dict(
                    recipient="Purchasing",
                    channel="call",
                    evidence="Verified offer",
                    event_on=str(self.day),
                    follow_on=str(self.day + timedelta(days=1)),
                    digest=approved["exchange"]["digest"],
                ),
                version=approved["version"],
            )
        before = self.enquiries(by="customer")["review"]["totals"]
        self.assertEqual(before["quote"]["recorded"], 1)
        self.assertEqual(before["won"], 0)
        self.assertIsNone(before["win_rate"])
        self.lost(m)
        outcome = self.enquiries(by="channel")["review"]["totals"]
        self.assertEqual(outcome["lost_with_quote"], 1)
        self.assertEqual(outcome["quoted"], {"USD": approved["totals"]["USD"]["sell"]})
        self.assertEqual(outcome["win_rate"], 0)
        self.assertIn(
            approved["totals"]["USD"]["sell"],
            self.ask("我们因为响应太慢损失了多少潜在业务？")["answer"],
        )

    def test_changed_targets_and_unrecorded_history_not_counted_as_success(self):
        m = self.incoming(1)
        self.command(
            self.desk(m),
            "promise",
            dict(price_due=ahead(1800), evidence="Revised quote instructions"),
        )
        self.clock.return_value = NOW + timedelta(minutes=1450)
        self.incoming(2)
        RfqFile.objects.exclude(enquiry_id=m["id"]).update(
            reply_due=None, initial_due=None, price_due=None
        )
        review = self.enquiries(by="week")["review"]["totals"]
        self.assertEqual(review["quote"]["missed"], 1)
        self.assertEqual(review["reply"]["unknown"], 1)
        self.assertEqual(review["promise"]["pending"], 1)
        self.assertIsNone(review["promise"]["on_time"])
        self.assertEqual(review["quote"]["on_time"], 0)
        self.assertEqual(self.enquiries(scope="quote_late")["count"], 1)

    def test_unsupported_conditions_do_not_expand_or_act_on_scope(self):
        m = self.incoming(1)
        for text in (
            "帮我把所有询价发送给客户",
            "不含空运的询价",
            "客户阿明公司的询价",
            "东京到火星的询价",
            "明天下午三点以前的询价",
            "上海发往未知城市的询价",
            "低于百分之二的询价",
            "帮我认领所有询价",
            "认领这条询价并发送报价",
            "不要认领询价 " + m["number"],
            "Show RFQs from the last quarter",
            "Which urgent RFQs belong to Lee?",
        ):
            with self.subTest(text=text):
                reply = self.ask(text)
                self.assertNotIn("rfq", reply["proof"])
                self.assertNotIn("interaction", reply)
                self.assertNotIn("Lumen", str(reply))
        self.assertIsNone(self.desk(m)["owner"])
        self.call("get", "rfqs", dict(scope="all", unrecognized=1), 400)
