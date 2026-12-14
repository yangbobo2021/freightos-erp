# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Accepted terms, later instructions and current operational advice share a date."""

from django.utils import timezone

from ops.models import Audit, Membership, Milestone, Role, Shipment, Stage, Task

from .boundary import watch_operations
from .test_airservice import AirTargetCase


class ArrivalTests(AirTargetCase):
    def setUp(self):
        super().setUp()
        self.job_info = self.quoted(120)
        self.job_path = f"shipments/{self.job_info['id']}"
        self.path = self.job_path + "/arrival-term"
        self.before = self.call("get", self.path)
        self.version = self.before["version"]

    def update_term(self, date, code=200, *, evidence="Buyer slot 63", version=None):
        return self.call(
            "post",
            self.path + "/change",
            dict(date=date, evidence=evidence),
            code,
            version or self.version,
        )

    def test_original_quote_limits_a_later_instruction_and_terms_keep_actor_and_history(self):
        self.assertFalse(self.workspace.extensions or self.workspace.retained_extensions)
        touched, operators = watch_operations(self)
        first = self.before
        self.assertEqual(
            first["terms"], dict(quote=self.day(120), booking=None, dispatch=None, instruction=None)
        )
        self.assertEqual(first["deadline"], self.day(120))
        self.assertTrue(first["editable"])
        self.assertFalse(first["history"])
        extra = self.update_term(self.day(144))
        self.assertEqual(extra["deadline"], self.day(120))
        self.assertEqual(extra["terms"]["instruction"], self.day(144))
        self.assertEqual(extra["terms"]["quote"], self.day(120))
        self.assertEqual(extra["version"], self.version + 1)
        self.update_term(self.day(24), 409)
        service = self.member(Role.SERVICE)
        self.use(service, self.workspace)
        self.version = extra["version"]
        early = self.update_term(self.day(48), evidence="New delivery slot 85")
        self.assertEqual(early["deadline"], self.day(48))
        self.assertEqual(self.call("get", self.job_path)["commitment"]["requested"], self.day(48))
        self.assertEqual(early["terms"]["quote"], self.day(120))
        self.assertEqual(len(early["history"]), 2)
        edit, create = early["history"]
        self.assertEqual(edit["actor"], service.username)
        self.assertEqual(edit["evidence"], "New delivery slot 85")
        self.assertEqual(edit["before"], self.day(144))
        self.assertEqual(edit["after"], self.day(48))
        self.assertIsNone(create["before"])
        self.assertEqual(create["actor"], self.owner.username)
        self.version = early["version"]
        cleared = self.update_term(None, evidence="Signed withdrawal")
        self.assertEqual(cleared["deadline"], self.day(120))
        self.assertEqual(cleared["terms"], first["terms"])
        self.assertIsNone(cleared["history"][0]["after"])
        self.assertEqual(self.call("get", self.path), cleared)
        self.assertTrue({"ops_shipment", "ops_audit"} <= touched)
        self.assertFalse(operators & touched, operators & touched)

    def test_no_implicit_erasure_no_backdating_after_arrival_no_cross_office_or_finance_write(self):
        key = self.job_info["id"]
        self.update_term(None, 400)
        self.update_term("2025-02-30", 400)
        self.update_term(self.day(96), 400, evidence=" ")
        self.update_term(self.day(96), 400, evidence="X" * 301)
        self.update_term(self.day(96), 200)
        self.version += 1
        self.update_term(self.day(96), 400)
        self.call("post", self.path + "/change", {"evidence": "Missing day"}, 400, self.version)
        self.use(self.member(Role.AUDITOR), self.workspace)
        self.assertFalse(self.call("get", self.path)["editable"])
        self.update_term(None, 403)
        self.use(self.member(Role.FINANCE), self.workspace)
        self.call("get", self.path, status=403)
        self.update_term(None, 403)
        self.use(self.owner, self.remote)
        self.call("get", self.path, status=404)
        self.update_term(None, 404)
        self.use(self.owner, self.workspace)
        # A normal shipment PATCH cannot alter either controlled date.
        row = self.call(
            "patch",
            self.job_path,
            {"requested_on": None, "accepted_due": self.day(48)},
            version=self.version,
        )
        self.version = row["version"]
        state = self.call("get", self.path)
        self.assertEqual(state["deadline"], self.day(96))
        self.assertIsNone(state["terms"]["booking"])
        Milestone.objects.create(
            workspace=self.workspace,
            shipment_id=key,
            actor=Membership.objects.get(workspace=self.workspace, user=self.owner),
            stage=Stage.ARRIVED,
            occurred_on=timezone.localdate(),
            evidence="Tally record",
        )
        self.assertFalse(self.call("get", self.path)["editable"])
        self.update_term(None, 400)
        self.assertEqual(
            Audit.objects.filter(resource="shipment", target=key, action="arrival_term").count(), 1
        )

    def test_ai_reads_current_date_without_internal_proof_and_checks_source_on_confirmation(self):
        def propose():
            return self.create(
                "briefs", dict(shipment=self.job_info["id"], text="核对本票最新进度并跟进")
            )

        original = propose()
        self.update_term(self.day(48), evidence="PRIVATE NOTE 7213")
        self.call(
            "post",
            f"briefs/{original['id']}/execute",
            {"choice": original["brief"]["actions"][0]["key"]},
            409,
            original["version"],
        )
        self.assertFalse(Task.objects.filter(shipment_id=self.job_info["id"]).exists())
        updated = propose()
        self.assertIn("到达要求 " + self.day(48), updated["brief"]["summary"])
        self.assertNotIn(self.day(48), updated["brief"]["draft"])
        self.assertNotIn("PRIVATE NOTE 7213", str(updated))
        self.assertEqual(
            Shipment.objects.get(pk=self.job_info["id"]).quote.timing["requested"], self.day(120)
        )

    def test_ready_date_and_cancelled_shipment_constraints(self):
        direct = self.create(
            "shipments",
            dict(
                self.route,
                customer=self.customer["id"],
                equipment="LOOSE",
                quantity=1,
                goods="Paper",
                packages=10,
                weight="52.2",
                ready_on=self.day(48),
            ),
        )
        self.path = f"shipments/{direct['id']}/arrival-term"
        self.version = direct["version"]
        self.update_term(self.day(24), 400)
        valid = self.update_term(self.day(48))
        self.assertEqual(valid["deadline"], self.day(48))
        cancelled = self.call(
            "post",
            f"shipments/{direct['id']}/advance",
            dict(stage="cancelled", occurred_on=self.day(0), evidence="Withdrawn"),
            version=valid["version"],
        )
        self.assertFalse(self.call("get", self.path)["editable"])
        self.update_term(None, 400, version=cancelled["version"])
