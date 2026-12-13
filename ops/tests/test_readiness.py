# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Audit, Membership, Milestone, Role, Task

from .base import BusinessCase
from .test_questions import Ask


class Inspect(Ask, BusinessCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.route = dict(origin="DEFRA", destination="CNPVG", mode="air", direction="import")
        self.client_row = self.create("customers", {"name": "Skyglass"})
        self.master = self.create(
            "consols",
            dict(
                self.route, carrier="NW", vessel="NW03", voyage="03", etd=self.on(), eta=self.on()
            ),
        )
        self.job = self.create(
            "shipments",
            dict(self.route, customer=self.client_row["id"], equipment="LOOSE", quantity=1),
        )
        self.path = f"shipments/{self.job['id']}"
        self.info = self.path + "/readiness"

    def on(self, n=0):
        return str(self.today + timedelta(days=n))

    def inspect(self, n=0, lang="zh"):
        return self.call("get", self.info, dict(on=self.on(n)), HTTP_ACCEPT_LANGUAGE=lang)

    def enter(self, stage, version, status=200, offset=0):
        return self.call(
            "post",
            self.path + "/advance",
            dict(stage=stage, occurred_on=self.on(offset), evidence="Witness 4"),
            status,
            version,
        )

    def booked(self, **extra):
        self.call(
            "patch",
            self.path,
            dict(consol=self.master["id"], booking="ALERT-2", **extra),
            version=1,
        )
        return self.enter("booked", 2)

    def test_import_skips_loading_and_collects_independent_missing_items_and_dates(self):
        before = Audit.objects.count()
        check = self.inspect()
        self.assertEqual(check["target"], "booked")
        self.assertEqual(check["issues"][0]["key"], "booking")
        self.assertTrue(check["issues"][0]["edit"])
        self.assertFalse(check["ready"])
        self.assertFalse(Milestone.objects.exists())
        self.assertEqual(Audit.objects.count(), before)
        self.booked()
        check = self.inspect(-1)
        self.assertEqual(check["target"], "departed")
        self.assertEqual([x["key"] for x in check["issues"]], ["commodity", "waybill", "day"])
        self.assertEqual(check["issues"][1]["to"], "/consols/" + str(self.master["id"]))
        self.assertNotIn("请先", str(self.inspect(lang="en")))
        self.assertNotIn("day", [x["key"] for x in self.inspect()["issues"]])
        self.assertEqual(self.inspect(1)["issues"][-1]["key"], "day")
        self.call("get", self.info, dict(on="Jan"), 400)
        problem = self.enter("departed", 3, 400)
        self.assertIn(check["issues"][0]["reason"], str(problem))
        self.assertEqual(Milestone.objects.count(), 1)
        self.assertFalse(Task.objects.exists())
        self.use(self.member(Role.DISPATCH), self.workspace)
        check = self.inspect()
        self.assertTrue(check["allowed"])
        self.assertFalse(check["issues"][0]["edit"])
        self.use(self.member(Role.VIEWER), self.workspace)
        self.assertFalse(self.inspect()["allowed"])
        self.enter("departed", 3, 403)
        self.use(self.owner, self.remote)
        self.call("get", self.info, status=404)

    def test_recheck_master_even_if_job_version_is_unchanged_and_closeout_is_restricted(self):
        self.booked(goods="Light parts", packages=4, weight="120", direct=True)
        master = f"consols/{self.master['id']}"
        self.call("patch", master, dict(mbl="MASTER4"), version=1)
        available = self.inspect()
        self.assertTrue(available["ready"], available)
        self.call("patch", master, dict(mbl=""), version=2)
        problem = self.enter("departed", available["version"], 400)
        self.assertIn("主单号", str(problem))
        self.call("patch", master, dict(mbl="MASTER4"), version=3)
        self.enter("departed", 3, 400, -1)
        for stage in ("departed", "arrived", "cleared", "delivered"):
            check = self.inspect()
            self.assertTrue(check["ready"], check)
            self.assertEqual(check["target"], stage)
            self.enter(stage, check["version"])
        self.use(self.member(Role.OPS), self.workspace)
        held = self.inspect()
        self.assertEqual(held["state"], "manager")
        self.assertFalse(held["allowed"])
        self.assertFalse(held["ready"])
        self.assertEqual(held["issues"], [])
        self.use(self.owner, self.workspace)
        ready = self.inspect()
        self.assertEqual(ready["state"], "closeout")
        self.assertTrue(ready["ready"])
        self.enter("closed", ready["version"])
        final = self.inspect()
        self.assertFalse(final["ready"])
        self.assertIsNone(final["target"])
        self.assertEqual(final["state"], "final")

    def test_multimodal_needs_both_booking_and_compatible_legs(self):
        job = self.create(
            "shipments",
            dict(self.route, customer=self.client_row["id"], equipment="PALLET", quantity=1)
            | dict(mode="multimodal", direction="transit"),
        )
        self.path = f"shipments/{job['id']}"
        self.info = self.path + "/readiness"
        check = self.inspect()
        self.assertEqual([x["key"] for x in check["issues"]], ["booking", "legs"])
        self.assertEqual(check["issues"][1]["to"], "/" + self.path + "?tab=legs")
        self.enter("cancelled", 1)
        self.assertEqual(self.inspect()["state"], "final")

    def test_answer_next_milestone_reuses_inspection_after_changing_source(self):
        number = self.job["number"]
        self.ask("下一节点还缺什么？", status=400)
        before = Audit.objects.count()
        result = self.ask("下一节点还缺什么？", shipment=self.job["id"])
        self.assertIn("进口预报", result["answer"])
        self.assertEqual(result["proof"]["rows"][0]["note"], self.inspect()["issues"][0]["reason"])
        self.assertEqual(result["proof"]["to"], "/" + self.path + "?checks=1")
        self.assertEqual(Audit.objects.count(), before)
        self.booked()
        now = self.ask("重新核对下一节点", result)
        self.assertTrue(now["proof"]["changed"])
        self.assertIn("启运", now["answer"])
        self.assertEqual(len(now["proof"]["rows"]), 2)
        self.assertFalse(self.ask("本票还缺哪些凭据", now)["proof"]["changed"])
        self.use(self.member(Role.SERVICE), self.workspace)
        back = self.ask(number + " What is blocking the next milestone?", lang="en")
        self.assertIn("Departure", back["answer"])
        self.assertIn("Operations", back["answer"])
        self.assertNotIn("请", str(back["proof"]["rows"]))
        self.assertEqual(
            self.ask("Shipment status", back, lang="en")["proof"]["shipment"], self.job["id"]
        )
        self.assertEqual(Milestone.objects.count(), 1)
        self.assertFalse(Task.objects.exists())
        self.use(self.owner, self.remote)
        self.ask(number + " 为什么不能推进？", status=404)

    def test_assign_current_issue_once_and_do_not_advance_or_clear_by_completing_a_task(self):
        agent = self.member(Role.OPS)
        viewer = self.member(Role.VIEWER)
        self.use(viewer, self.workspace)
        self.assertNotIn("checkpoint", str(self.inspect()))
        self.use(self.owner, self.workspace)
        current = self.inspect()["issues"][0]
        job = self.call("get", self.path)
        booking = next(x for x in job["followups"] if x["code"] == "booking")
        body = dict(
            shipment=self.job["id"],
            owner=Membership.objects.get(user=agent).pk,
            title="Check import pre-alert",
            checkpoint=current["checkpoint"],
            due_on=self.on(),
        )
        for owner in (
            None,
            Membership.objects.get(user=viewer).pk,
            Membership.objects.get(workspace=self.remote).pk,
        ):
            self.call("post", "tasks", dict(body, owner=owner), 400)
        self.call("post", "tasks", dict(body, followup=booking["key"]), 400)
        self.use(agent, self.workspace)
        self.call("post", "tasks", body, 409)
        self.use(self.owner, self.workspace)
        outcome = self.create("tasks", body)
        self.assertEqual(outcome["source"], "issue-booking")
        self.call("post", "tasks", body, 409)
        self.call("post", "tasks", dict(body, checkpoint=None, followup=booking["key"]), 409)
        self.assertEqual(Task.objects.count(), 1)
        self.use(agent, self.workspace)
        assigned = self.inspect()["issues"][0]
        self.assertEqual(assigned["task"], outcome["id"])
        self.assertNotIn("checkpoint", assigned)
        self.call(
            "post",
            f"tasks/{outcome['id']}/complete",
            dict(resolution="Contacted agent"),
            version=outcome["version"],
        )
        self.assertFalse(self.inspect()["ready"])
        self.use(self.owner, self.workspace)
        self.call("post", "tasks", body, 409)
        self.assertNotEqual(body["checkpoint"], self.inspect()["issues"][0]["checkpoint"])
        self.assertFalse(Milestone.objects.exists())
        self.assertTrue(
            Audit.objects.filter(action="suggestion", changes__evidence=body["checkpoint"]).exists()
        )

    def test_revalidate_after_another_member_corrects_the_booking_or_changes_the_master(self):
        colleague = Membership.objects.get(user=self.member(Role.SERVICE))

        def assign(key):
            return self.call(
                "post",
                "tasks",
                dict(
                    title="Review",
                    due_on=self.on(),
                    owner=colleague.pk,
                    shipment=self.job["id"],
                    checkpoint=key,
                ),
                409,
            )

        booking = self.inspect()["issues"][0]["checkpoint"]
        self.booked(goods="Glass", packages=5, weight="12", direct=True)
        assign(booking)
        master = self.inspect()["issues"][0]["checkpoint"]
        self.call("patch", f"consols/{self.master['id']}", dict(mbl="M123"), version=1)
        assign(master)
        self.assertFalse(Task.objects.exists())
