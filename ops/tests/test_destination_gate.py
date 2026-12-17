# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A new module cannot quietly fall out of the workspace or the assistant."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from ops.intelligence.targets import Index
from ops.interaction import directory
from ops.models import Workspace
from scripts.check_destinations import MOUNTS, client


class Coverage(SimpleTestCase):
    def test_stray_jsx_missing_renderer_and_an_unmounted_collection_fail_closed(self):
        expected = dict(
            routes=[[file, v] for file, paths in MOUNTS.items() for v in paths],
            panels=["home", "rfqs"],
            rail=["home", "rfqs"],
            roles=["ops"],
            collections=["inbox"],
            portal=[dict(path="jobs", permission="track")],
        )

        def verify(candidate):
            client(candidate, {"home", "rfqs"}, {"home", "rfqs"}, {"inbox"}, {"ops"})

        verify(expected)
        for field, change in (
            ("routes", ["workspace.tsx", "/unregistered"]),
            ("routes", ["new-module.tsx", "/work/:slug"]),
            ("panels", "home"),
            ("panels", "unmounted"),
            ("collections", "forgotten"),
            ("rail", "standalone"),
            ("roles", "new-role"),
            ("portal", dict(path="hidden", permission="")),
        ):
            with self.subTest(field=field, change=change):
                current = deepcopy(expected)
                current[field].append(change)
                with self.assertRaises(ValueError):
                    verify(current)
        for field in ("routes", "panels", "collections", "rail", "roles"):
            with self.subTest(field=field):
                current = deepcopy(expected)
                current[field].pop()
                with self.assertRaises(ValueError):
                    verify(current)

    def test_a_new_registered_page_propagates_without_editing_a_prompt_or_lookup(self):
        req = SimpleNamespace(
            member=SimpleNamespace(role="admin"), workspace=Workspace(pk=1), commercial=True
        )
        new = replace(
            directory.RFQ,
            key="foreign-desk",
            title="航线复盘台|Lane reviews",
            pattern="/foreign-desk/:id?",
            aliases=(),
            roles=("admin",),
        )
        with patch.object(directory, "PAGES", (*directory.PAGES, new)):
            index = Index(req)
            self.assertEqual(index.matches("航线复盘台视图"), {"foreign-desk"})
            self.assertEqual(index.projection(True)["view.foreign-desk"], "Lane reviews")
            self.assertIn(
                "foreign-desk", [v["key"] for v in directory.shell(req.workspace, "admin")["rail"]]
            )
            req.member.role = "ops"
            req.commercial = False
            self.assertNotIn("view.foreign-desk", Index(req).projection(True))
        with patch.object(directory, "PAGES", (*directory.PAGES, directory.RFQ)):
            with self.assertRaisesRegex(ValueError, "Duplicate view"):
                Index(req)
