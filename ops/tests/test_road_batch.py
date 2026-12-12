# SPDX-FileCopyrightText: 2026 yangbobo2021
import base64
import io
from datetime import datetime
from unittest.mock import patch

from openpyxl import Workbook
from rest_framework.exceptions import ValidationError

from ops.models import Task
from ops.road import cartage as op
from ops.road.models import RoadBatch, RoadOrder

from .cartage import point
from .road import RoadCase


class BatchTests(RoadCase):
    def setUp(self):
        super().setUp()
        self.a = self.add("road-places", point("A"))
        self.b = self.add("road-places", point("B"))
        self.header = "委托号,运输要求,阶段,提货点,交付点,提货开始,提货截止,交付开始,交付截止,品名,货类,件数,毛重,体积"
        day = self.at(5)
        self.first = f"X1,零担,干线,A,B,{day} 09:00,{day} 11:00,{day} 13:00,{day} 16:00,书籍,普货,5,320 kg,1.4"
        self.second = self.first.replace("X1", "X2")
        self.text = "\n".join([self.header, self.first, "", self.second])

    def preview(self, data=None, code=200, **kw):
        values = dict(
            dict(customer=self.customer["id"], reference="B1", data=data or self.text), **kw
        )
        resp = self.add("road-batches", values, code, "scan")
        if code == 200:
            return resp["preview"]["options"][0]

    def commit(self, d, code=201, **kw):
        return self.add(
            "road-batches", dict(dict(d, confirmed=True, **self.proof), **kw), code, "commit"
        )

    def test_preview_recheck_write_and_whole_batch_cancellation(self):
        vals = self.preview()["values"]
        self.assertFalse(RoadOrder.objects.exists())
        self.commit(vals, 400, confirmed=False)
        self.commit(vals, 409, data=self.text.replace("320", "321"))
        self.commit(vals, 409, reference="NEW")
        batch = self.commit(vals)
        self.assertEqual(self.extra(batch), dict(count=2, state="created"))
        self.assertEqual([2, 4], [x.source["row"] for x in RoadOrder.objects.order_by("pk")])
        self.assertEqual(Task.objects.filter(source="cartage", completed_at=None).count(), 2)
        self.preview(code=409, reference="DUP")
        self.commit(vals, 409)
        other = self.preview(self.text.replace("320", "325"), reference="B2")
        self.assertIn("已有委托", str(other))
        self.assertEqual(other["values"], {})
        self.act(batch, "void", self.proof)
        self.assertFalse(Task.objects.filter(source="cartage", completed_at=None).exists())
        self.assertEqual(RoadOrder.objects.filter(state="void").count(), 2)
        self.commit(self.preview()["values"])

    def test_xlsx_preserves_times_rejects_formulas_and_checks_current_site(self):
        book = Workbook()
        book.active.append(self.header.split(","))
        row = self.first.split(",")
        for n in range(5, 9):
            row[n] = datetime.fromisoformat(row[n])
        book.active.append(row)

        def file():
            stream = io.BytesIO()
            book.save(stream)
            return "xlsx:" + base64.b64encode(stream.getvalue()).decode()

        opt = self.preview(file())
        self.assertIn("T09:00", str(opt["sections"]))
        book.active["L2"] = "=5*2"
        self.preview(file(), 400)
        self.preview("xlsx:invalid", 400)
        self.preview(self.text.replace("体积", "毛重"), 400)
        self.act(self.b, "close", dict(start=self.at(5), end=self.at(5), **self.proof))
        self.commit(opt["values"], 409)
        self.assertFalse(RoadOrder.objects.exists())

    def test_row_errors_overrides_and_confirmed_customer_template(self):
        invalid = (
            self.text.replace("X2", "x1")
            + "\n"
            + self.first.replace("A,B", "Z,B")
            + "\n"
            + self.first.replace("320 kg", "14 lb")
        )
        opt = self.preview(invalid)
        self.assertFalse(opt["values"])
        self.assertEqual([4, 5, 6], [x[0] for x in opt["sections"][0]["rows"]])
        external = self.text.replace("品名", "Article type")
        self.assertIn("待指定", str(self.preview(external)))
        mapping = [dict(column="Article type", field="goods")]
        vals = self.preview(external, columns=mapping)["values"]
        first = self.commit(vals)
        more = external.replace("X", "Y")
        preview = self.preview(more, reference="B2")
        self.assertIn(first["number"], str(preview["sections"]))
        other = self.create("customers", dict(name="Blue"))
        self.assertIn("待指定", str(self.preview(more, customer=other["id"])))
        self.act(first, "void", self.proof)
        self.commit(preview["values"], 409)

    def test_late_row_failure_rolls_back_orders_tasks_and_header(self):
        vals = self.preview()["values"]
        write = op.create

        def interrupt(board, d, source):
            if source["row"] == 4:
                raise ValidationError("Second order held")
            return write(board, d, source)

        with patch.object(op, "create", interrupt):
            self.commit(vals, 400)
        self.assertFalse(RoadOrder.objects.exists())
        self.assertFalse(RoadBatch.objects.exists())
        self.assertFalse(Task.objects.filter(source="cartage").exists())
        self.commit(vals)
