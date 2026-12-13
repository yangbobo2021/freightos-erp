# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.test import SimpleTestCase

from ops.models import Role
from scripts.check_locales import check

from .portal import PortalCase
from .test_billing import BillCase

EN = {"HTTP_ACCEPT_LANGUAGE": "en-GB,en;q=0.8,zh-Hans;q=0.7"}
ZH = {"HTTP_ACCEPT_LANGUAGE": "zh-Hans"}


class LanguageTests(BillCase):
    def test_billing_prompt_preserves_line_currency_amount_and_original_text(self):
        a, b = self.charge(), self.charge(1)
        invalid = self.draft(a, dict(b, tax="170"))
        self.assertIn("Row 2", str(self.call("post", "bills", invalid, 400, **EN)))
        self.assertIn("第 2 行", str(self.call("post", "bills", invalid, 400, **ZH)))
        data = dict(
            direction="AP",
            shipment=self.jobs[1]["id"],
            item="记录已更新，请刷新后重试。",
            party="海港",
            amount="12.5",
            currency="JPY",
        )
        bad = self.call("post", "charges", data, 400, **EN)
        self.assertIn("JPY amounts allow at most 0 decimal places.", str(bad))
        self.assertIn(
            "JPY 金额最多保留 0 位小数。", str(self.call("post", "charges", data, 400, **ZH))
        )
        data["amount"] = "12"
        key = str(uuid4())
        charge = self.create("charges", data, HTTP_IDEMPOTENCY_KEY=key, **EN)
        self.assertEqual(charge["item"], data["item"])
        self.assertEqual(charge["party"], data["party"])
        self.assertEqual(self.create("charges", data, HTTP_IDEMPOTENCY_KEY=key, **ZH), charge)
        replay = self.call(
            "post", "charges", dict(data, amount="14"), 409, HTTP_IDEMPOTENCY_KEY=key, **EN
        )
        self.assertIn("request ID", replay["detail"])

    def test_nested_form_labels_and_missing_fields_use_selected_language(self):
        body = {"jobs": [{}, {}]}
        en = self.call("post", "work/air-files/0/match", body, 400, **EN)
        zh = self.call("post", "work/air-files/0/match", body, 400, **ZH)
        self.assertIn("Shipment", en["Air shipments on one lane"]["Row 1"])
        self.assertIn("单票", zh["同一航线的空运单票"]["第 1 行"])
        self.assertNotRegex(str(en), "[一-龟]")
        self.assertIn("Departure", self.call("post", "work/flights/0/new", {}, 400, **EN))
        params = dict(
            origin="CNPVG",
            destination="USJFK",
            mode="air",
            direction="domestic",
            equipment="ULD",
            quantity=1,
            customer=self.customer["id"],
        )
        errors = self.call("post", "shipments", params, 400, **EN)
        self.assertIn("domestic shipment", str(errors["destination"]))
        basic = self.call("post", "shipments", {}, 400, **EN)
        self.assertIn("required", str(basic))
        self.assertNotRegex(str(basic), "[一-龟]")

    def test_workspace_permissions_do_not_change_with_language(self):
        self.use(self.member(Role.VIEWER), self.workspace)
        for lang, phrase in ((EN, "Your role"), (ZH, "当前岗位")):
            self.assertIn(phrase, self.call("post", "charges", {}, 403, **lang)["detail"])
        self.use(self.member(Role.HR), self.workspace)
        reply = self.client.get("/api/performance/", **EN)
        self.assertEqual(reply.status_code, 403)
        self.assertEqual(reply.headers["Content-Language"], "en")
        self.assertIn("HR staff", reply.json()["detail"])


class ClientLanguage(PortalCase):
    def test_changed_grant_returns_actionable_error_without_any_account_details(self):
        active = self.enter(permissions=["track"])
        blocked = self.retrieve("bills", 403, **EN)
        self.assertEqual(
            blocked, dict(detail="This client account does not have the required permission.")
        )
        stale = self.retrieve(code=409, access=dict(active, version=active["version"] - 1), **EN)
        self.assertEqual(
            stale, dict(detail="Client permissions changed. Refresh and confirm again.")
        )
        self.grant(active, "revoke")
        denied = self.retrieve(code=403, **EN)
        self.assertEqual(denied, dict(detail="This client access grant is no longer available."))
        self.assertIn("授权", self.retrieve(code=403, **ZH)["detail"])


class CatalogTests(SimpleTestCase):
    def test_release_guard_reconciles_templates_and_ignores_operator_only_sources(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            block = root / "localization"
            block.mkdir()
            catalog = block / "en.json"
            (root / "warehouse").mkdir()
            (root / "warehouse/optional.py").write_text('raise ValidationError("缺少库位")')
            action = root / "air.py"
            action.write_text(
                'ensure(ok, {"detail": "缺少单号"})\n'
                'raise ValidationError(localized("{0}件在{1}", n, station))'
            )
            entries = {"缺少单号": "Missing reference", "{0}件在{1}": "At {1}, {0} pieces"}
            catalog.write_text(json.dumps(entries))
            self.assertEqual(check(root), 2)
            catalog.write_text(json.dumps({"缺少单号": "Missing reference"}))
            with self.assertRaisesRegex(ValueError, "missing English"):
                check(root)
            entries["{0}件在{1}"] = "At {0}, {0} pieces"
            catalog.write_text(json.dumps(entries))
            with self.assertRaisesRegex(ValueError, "changed placeholders"):
                check(root)
            catalog.write_text('{"缺少单号":"Reference","缺少单号":"Missing"}')
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                check(root)
            action.write_text('raise Conflict(f"缺少{reference}")')
            with self.assertRaisesRegex(ValueError, "localized"):
                check(root)
