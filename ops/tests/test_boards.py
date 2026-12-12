# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep action contracts reachable when extending an existing domain."""

from django.test import SimpleTestCase
from rest_framework.renderers import JSONRenderer

from ops.boards.base import BOARDS
from ops.boards.forms import search
from ops.boards.views import MODULES
from ops.models import Role


class BoardContractTests(SimpleTestCase):
    def test_action_and_input_factories_are_unambiguous(self):
        for slug, b in BOARDS.items():
            actions = {}
            for base in b.__mro__:
                for value in base.__dict__.values():
                    cmd = getattr(value, "command", None)
                    if not cmd or not hasattr(cmd, "code"):
                        continue
                    with self.subTest(board=slug, action=cmd.code):
                        self.assertNotIn(cmd.code, actions)
                        actions[cmd.code] = cmd
                        for attr in [cmd.method, cmd.fields]:
                            if isinstance(attr, str):
                                found = [cls.__name__ for cls in b.__mro__ if attr in cls.__dict__]
                                self.assertEqual(len(found), 1, (attr, found))
                        if not isinstance(cmd.fields, str):
                            self.fields(cmd.fields)
            self.assertEqual(actions, b.commands)

    def fields(self, fields):
        names = [x.key for x in fields]
        self.assertEqual(len(set(names)), len(names), names)
        JSONRenderer().render([f.public() for f in fields])
        for field in fields:
            if field.lookup:
                str(search(field.lookup.model.objects.all(), field.lookup.fields, "sample").query)
            if field.children:
                self.fields(field.children)

    def test_modules_and_action_roles_match_visible_boards(self):
        for slug, b in BOARDS.items():
            with self.subTest(board=slug):
                self.assertIn(b.module, MODULES)
                self.assertTrue(set(b.read) <= set(Role))
                for cmd in b.commands.values():
                    self.assertTrue(set(cmd.roles or b.write) <= set(b.read), cmd.code)
                q = search(b.model.objects.all(), b.search, "sample").order_by(*b.order)
                if b.select:
                    q = q.select_related(*b.select)
                str(q.query)
