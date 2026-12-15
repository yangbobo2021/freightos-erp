# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Chat, approved provider, live reports and resumed user choices meet at the same endpoint."""

import json
from uuid import uuid4

from django.test import override_settings

from ops.dialogue.models import WorkTurn
from ops.intelligence.guide import STEPS
from ops.models import Audit, Membership, Shipment, Task

from .test_bigmodel import SETTINGS, ProviderCase, result


def welcome(
    answer="你好，需要核对哪类业务？", steps=("priorities", "volume"), kind="welcome", **other
):
    return result(
        json.dumps(dict(answer=answer, kind=kind, options=steps, **other), ensure_ascii=False)
    )


@override_settings(**SETTINGS)
class Conversation(ProviderCase):
    def test_offline_rehearsal_of_the_paid_check_is_bounded_to_two_questions(self):
        from scripts.check_glm import exercise

        self.http.side_effect = [welcome(), welcome()]
        observed = exercise(self.client, self.workspace.pk)
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(observed["verified_replies"], 2)
        self.assertEqual(observed["filtered_air_exports"], 1)
        for wire, text in zip(self.http.call_args_list, ("你好", "我可以做什么？"), strict=True):
            body = json.loads(wire.kwargs["json"]["messages"][1]["content"])
            self.assertEqual(set(body), {"question", "options"})
            self.assertEqual(body["question"], text)

    def ask(self, text, previous=None, *, mode="local", lang="zh", status=200, **options):
        data = dict(question=text, mode=mode, lang=lang, **options)
        work = dict(fallback=True)
        if previous:
            work["thread"] = previous["work"]["uid"]
        else:
            work["scope"] = "global"
        return self.answer(
            dict(data, work=work),
            version=previous["work"]["version"] if previous else None,
            status=status,
        )

    def shipment(self):
        customer = self.create("customers", dict(name="Fictional Air Freight"))
        return self.create(
            "shipments",
            dict(
                customer=customer["id"],
                origin="CNPVG",
                destination="USJFK",
                reference="Private local reference",
                mode="air",
                direction="export",
                equipment="LOOSE",
                quantity=1,
                packages=5,
                weight="65.0",
            ),
        )

    def test_common_openings_and_examples_are_local_and_role_specific(self):
        for text, lang in [
            ("你好", "zh"),
            ("你好！！", "zh"),
            ("我可以做什么？", "zh"),
            ("你好呀！你能帮我做些什么？", "zh"),
            ("嗨，介绍一下你自己", "zh"),
            ("你是谁？", "zh"),
            ("你有什么功能？", "zh"),
            ("What can I do here?", "en"),
            ("Hello!", "en"),
            ("How can you help me?", "en"),
        ]:
            with self.subTest(text=text):
                reply = self.ask(text, lang=lang)
                self.assertIn("Portfold" if lang == "en" else "港序", reply["answer"])
                self.assertEqual(reply["mode"], "local")
                self.assertFalse(reply["sources"] or reply.get("model_call"))
                self.assertIn("volume", [o["key"] for o in reply["guidance"]["options"]])
        for role, visible, hidden in [
            ("finance", "bills", "quotes"),
            ("ops", "air", "profit"),
            ("sales", "quotes", "bills"),
            ("viewer", "documents", "bills"),
            ("service", "sea", "charges"),
        ]:
            self.use(self.member(role), self.workspace)
            hello = self.ask("你好")
            reply = self.ask("我可以做什么？", hello)
            self.assertNotEqual(hello["answer"], reply["answer"])
            choices = [o["key"] for o in reply["guidance"]["options"]]
            self.assertIn(visible, choices)
            self.assertNotIn(hidden, choices)
        self.http.assert_not_called()
        self.assertFalse(Audit.objects.filter(action="model_request").exists())

    def test_role_options_are_executable_in_both_languages(self):
        for key, titles in STEPS.items():
            for lang, text in zip(("zh", "en"), titles, strict=True):
                with self.subTest(key=key, lang=lang):
                    reply = self.ask(text, lang=lang)
                    if text.lower().startswith(("打开", "open ")):
                        self.assertIn("interaction", reply)
                    elif key in ("volume", "arrivals"):
                        self.assertIn("report", reply["proof"])
                    elif key == "priorities":
                        self.assertEqual(
                            reply["proof"]["agenda"]["filters"], {"scope": "mine", "window": "due"}
                        )
                    else:
                        self.assertNotIn("guidance", reply)
                        self.assertNotIn("proof", reply)
                    self.assertEqual(reply["mode"], "local")
        self.http.assert_not_called()
        self.assertFalse(Task.objects.exists())

    def test_actual_openings_go_to_glm_without_selected_job_or_thread_text(self):
        self.enable()
        job = self.shipment()
        self.http.side_effect = [
            welcome("欢迎！要从票量还是待办开始？"),
            welcome("可以从待办或票量开始。"),
        ]
        first = self.ask("你好", mode="bigmodel", shipment=job["id"])
        second = self.ask("我可以做什么？", first, mode="bigmodel")
        self.assertEqual(self.http.call_count, 2)
        for turn, wire, question in zip(
            (first, second), self.http.call_args_list, ("你好", "我可以做什么？"), strict=True
        ):
            self.assertEqual(turn["mode"], "bigmodel")
            self.assertEqual(turn["model_call"]["purpose"], "dialogue")
            self.assertEqual(turn["model_call"]["scope"], "guidance")
            packet = wire.kwargs["json"]
            sent = json.loads(packet["messages"][1]["content"])
            self.assertEqual(set(sent), {"question", "options"})
            self.assertEqual(sent["question"], question)
            self.assertNotIn("Private local reference", str(packet))
            self.assertNotIn(job["number"], str(packet))
            self.assertNotIn("欢迎！", str(packet))
        self.assertIn("可以从", second["answer"])
        self.assertEqual(WorkTurn.objects.count(), 2)
        report = self.ask("第二个", second, mode="bigmodel")
        self.assertEqual(report["mode"], "local")
        self.assertEqual(report["proof"]["report"]["value"], "1")
        self.assertEqual(report["proof"]["report"]["scope"]["group"], "mode")
        self.assertEqual(self.http.call_count, 2)
        filtered = self.ask("只看空运出口", report, mode="bigmodel")
        observed = filtered["proof"]["report"]
        self.assertEqual(observed["scope"]["f_mode"], "air")
        self.assertEqual(observed["value"], "1")
        self.assertEqual(self.http.call_count, 2)

    def test_resuming_report_after_a_greeting_keeps_scope_and_rechecks_live_records(self):
        first = self.ask("你好，请查本月票量按运输方式")
        self.assertEqual(first["proof"]["report"]["value"], "0")
        again = self.ask("你好", first)
        self.shipment()
        final = self.ask("只看空运", again)
        self.assertEqual(final["proof"]["report"]["value"], "1")
        self.assertEqual(final["proof"]["report"]["scope"]["f_mode"], "air")
        self.assertEqual(WorkTurn.objects.count(), 3)
        self.http.assert_not_called()

    def test_role_filtered_model_guidance_can_never_execute_an_operation(self):
        self.enable()
        self.use(self.member("ops"), self.workspace)
        self.http.side_effect = [
            welcome(steps=["bills"]),
            welcome("你们公司本月办理了 250 票。"),
            welcome("已经为你审批。"),
            welcome(command="send"),
            welcome(steps=["air", "air"]),
            welcome("Start in the inbox.", ["inbox"], "explain"),
        ]
        for _ in range(5):
            response = self.ask("我可以做什么？", mode="bigmodel")
            self.assertTrue(response["degraded"])
            self.assertEqual(response["mode"], "local")
            self.assertNotIn("bills", str(self.http.call_args.kwargs["json"]))
        guide = self.ask("How do I start an air export?", lang="en", mode="bigmodel")
        self.assertEqual(guide["answer"], "Start in the inbox.")
        self.assertEqual(guide["guidance"]["options"][0]["title"], "Open inbox")
        self.assertNotIn("interaction", guide)
        viewed = self.ask("first", guide, lang="en", mode="bigmodel")
        self.assertEqual(viewed["interaction"]["view"]["kind"], "inbox")
        self.assertEqual(self.http.call_count, 6)
        self.assertFalse(Task.objects.exists() or Shipment.objects.exists())

    def test_ordinary_dialogue_suggests_a_view_but_only_the_users_choice_opens_it(self):
        self.enable()
        self.http.return_value = welcome("要从海运进口的单票开始吗？", ["sea"], "clarify")
        data = self.ask("我刚接手美线的到港业务，有点摸不着头脑", mode="bigmodel")
        self.assertNotIn("interaction", data)
        self.assertEqual(data["guidance"]["kind"], "clarify")
        self.assertEqual(data["model_call"]["status"], "returned")
        reply = self.ask("打开海运进口单票", data, mode="bigmodel")
        self.assertEqual(reply["mode"], "local")
        self.assertEqual(
            reply["interaction"]["view"]["filters"], {"mode": "ocean", "direction": "import"}
        )
        self.http.assert_called_once()
        self.assertFalse(Task.objects.exists())

    def test_selected_provider_is_not_evidence_of_a_request_and_duplicates_do_not_resend(self):
        self.enable()
        status = self.ask("你是什么模型？", mode="bigmodel")
        self.assertEqual(status["mode"], "local")
        self.assertIn("glm-5.3-flash", status["answer"])
        self.http.assert_not_called()
        self.http.return_value = welcome()
        opts = dict(HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        data = dict(self.question, question="你好")
        reply = self.answer(data, **opts)
        self.assertEqual(reply, self.answer(data, **opts))
        self.http.assert_called_once()
        Membership.objects.filter(user=self.owner, workspace=self.workspace).update(
            version=2, role="ops"
        )
        self.ask("第一个", reply, status=404)
        self.http.assert_called_once()
