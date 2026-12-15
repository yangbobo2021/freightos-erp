# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run the same entry points as contributors, using a separate Python interpreter."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]


class LayerBoundaries(SimpleTestCase):
    def run_check(self, *args):
        return subprocess.run(
            [sys.executable, "scripts/check_boundaries.py", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env={"PATH": os.environ["PATH"]},
        )

    def test_detect_upward_relative_import_and_foreign_migration(self):
        clean = self.run_check()
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        self.assertIn("ownership", clean.stdout)
        self.assertIn(" 0 upward dependencies", clean.stdout)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for file, body in {
                "ops/contracts/models.py": "class Agreement(Model): pass",
                "ops/kernel/amount.py": "def invalid():\n    from .. import assistant",
                "ops/assistant.py": "from .kernel.amount import invalid",
                "ops/foundation/record.py": "import ops.contracts.models",
                "ops/application/review.py": "from importlib import import_module\nimport_module('..assistant', __package__)\nimport_module('.assistant', package='ops')",
                "ops/migrations/0194_warehouse_foreign.py": "from django.db import migrations\nclass Migration:\n    operations=[migrations.CreateModel(name='Agreement',fields=[])]",
            }.items():
                p = root / file
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body)
            bad = self.run_check("--root", d)
            self.assertNotEqual(bad.returncode, 0)
            for v in (
                "ops.kernel.amount:2",
                "ops.assistant",
                "ops.foundation.record:1",
                "ops.application.review:2",
                "ops.application.review:3",
                "0194_warehouse_foreign",
                "contracts",
            ):
                self.assertIn(v, bad.stdout + bad.stderr)

    def test_air_rating_in_plain_python_without_framework_or_model(self):
        script = """
import json
from decimal import Decimal as D
from ops.kernel.rates import measure,choose
qty=measure('chargeable',D('180'),D('1.501'),6000,D('0.5'))
def tier(side,rate):
    amount=choose(D('92'),D(rate),D('0'),[dict(threshold='100',buy='4',sell='5.9',higher=True)],side,2)
    return [str(amount.units),str(amount.total)]
print(json.dumps([str(qty),tier("buy","5"),tier("sell","6")]))
"""
        result = subprocess.run(
            [sys.executable, "-S", "-c", script], cwd=ROOT, env={}, text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ["250.5", ["100", "400.00"], ["92", "552.00"]])

    def test_forwarding_services_can_run_without_model_or_routes(self):
        script = """
import django, json, sys
django.setup()
from ops.extraction import observations
from ops import documents
from ops.payables import reader
from ops.notices import podai
from ops.metrics import profit
line = observations('Gross weight (lbs): 1,000')['weight'][0]
excluded = {'assistant', 'questions', 'decisions', 'reading', 'intents', 'intelligence', 'interfaces', 'urls'}
loaded = {name.split('.')[1] for name in sys.modules if name.startswith('ops.')}
print(json.dumps([sorted(loaded & excluded), line["value"], line["unit"], line["fragment"]]))
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env={"PATH": os.environ["PATH"], "DJANGO_SETTINGS_MODULE": "portfold.test_settings"},
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout), [[], "453.592", "lbs", "Gross weight (lbs): 1,000"]
        )
