# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Replay business workflows on a new drill instance and check them after a restore."""

import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import override_settings

from ops.accounts import initialize
from ops.models import Brief, Membership, Shipment, Workspace
from ops.tests.test_decision_cycle import ForwardingLoop
from ops.tests.test_ocean_cycle import OceanBusiness
from scripts.recovery_cases import Handoff


def private_instance():
    database = settings.DATABASES["default"]
    pg = database["ENGINE"].endswith("postgresql")
    if settings.PRODUCTION or settings.OPENAI_API_KEY or os.environ.get("PORTFOLD_ENV") != "test":
        raise RuntimeError("Use the dedicated offline drill only")
    path = Path(database["NAME"])
    if not (
        path.name.startswith("portfoldqa_")
        if pg
        else path.resolve().is_relative_to((settings.BASE_DIR / ".local").resolve())
        and path.parent.name.startswith("drill-")
    ):
        raise RuntimeError("Not a disposable drill database")


@override_settings(ALLOWED_HOSTS=["testserver"])
def generate():
    private_instance()
    if Workspace.objects.exists() or User.objects.exists():
        raise RuntimeError("Start with an empty drill database")
    for team, cls, scenario in (
        (
            "Air",
            ForwardingLoop,
            "test_two_air_exports_reconcile_the_exact_proposals_and_change_the_next_choice",
        ),
        (
            "Ocean",
            OceanBusiness,
            "deliver_and_settle_lcl",
        ),
    ):
        # Run without Django TestCase's outer rollback so the archive sees commits and
        # the new instance can use the records via the same public business endpoints.
        case = cls(scenario)
        case.owner = User.objects.create_user(team + "-owner")
        case.workspace = initialize(team + " drill", case.owner)
        add = case.member
        case.member = lambda role, add=add, team=team: add(role, team + "-" + role)
        try:
            case.setUp()
            getattr(case, scenario)()
            case.use(case.owner, case.workspace)
            # Keep deliveries open for document correction. Closed shipments are immutable.
            delivered = Shipment.objects.filter(workspace=case.workspace, stage="delivered")
            case.assertEqual(delivered.count(), 2 if team == "Air" else 1, team)
            for job in delivered:
                uploaded = case.create(
                    "documents",
                    dict(shipment=job.pk, kind="pod", text=f"{team} receipt for {job.number}"),
                )
                case.call(
                    "post",
                    f"documents/{uploaded['id']}/review",
                    dict(fields={}, note="Compared delivery with consignment"),
                    200,
                    uploaded["version"],
                )
        finally:
            case.doCleanups()
        pending = Handoff()
        pending.office(case.workspace, case.owner)
        pending.leave_open()


@override_settings(ALLOWED_HOSTS=["testserver"])
def check():
    private_instance()
    for team, mode, expected in (
        ("Air", "air", ("2", "100.00", "0.00")),
        ("Ocean", "ocean", ("1", "0.00", "100.00")),
    ):
        case = ForwardingLoop()
        case.owner = User.objects.get(username=team + "-owner")
        case.workspace = Workspace.objects.get(name=team + " drill")
        from rest_framework.test import APIClient

        case.client = APIClient()
        auditor = Membership.objects.get(workspace=case.workspace, role="auditor")
        case.use(auditor.user, case.workspace)
        report = case.call("get", "performance", dict(report="advice", f_mode=mode))
        measures = report["current"]["measures"]
        actual = tuple(measures[key]["value"] for key in ("won", "on_time", "settled"))
        case.assertEqual(actual, expected)
        plans = Brief.objects.filter(workspace=case.workspace, quote__state="won")
        case.assertEqual(plans.count(), int(expected[0]))
        for p in plans:
            detail = case.call("get", f"briefs/{p.pk}/results")
            case.assertTrue(detail["reviews"])
            case.assertEqual(detail["evidence"]["money"]["settled"], mode == "ocean")
            if mode == "ocean":
                case.assertEqual(
                    detail["evidence"]["money"]["currencies"]["USD"]["margin"], "255.00"
                )
                case.assertEqual(detail["reviews"][0]["verdict"], "partial")
        case.use(case.owner, case.workspace)
        pending = Handoff()
        pending.office(case.workspace, case.owner)
        pending.resume()
        created = case.create(
            "inbox", dict(subject="First new order after drill", body="Air shipment PVG to JFK")
        )
        case.assertEqual(case.call("get", f"inbox/{created['id']}")["number"], created["number"])
