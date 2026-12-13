# SPDX-FileCopyrightText: 2026 yangbobo2021
import base64
import io
import json
import zipfile
from hashlib import sha256

from PIL import Image, ImageDraw

from ops.models import Role, Task
from ops.road.models import RoadReceipt

from .trips import TripCase


def render(*, blank=False):
    image = Image.new("RGB", (140, 60), "white")
    if not blank:
        ImageDraw.Draw(image).line([(20, 30), (30, 15), (50, 42), (85, 14), (120, 45)], "navy", 3)
    stream = io.BytesIO()
    image.save(stream, "PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


class RoadProofTests(TripCase):
    def setUp(self):
        super().setUp()
        self.dispatched()
        self.point("arrive", 1, -132, km=32000)
        self.point("work", 1, -129)
        self.mark = render()
        self.images = dict(authorised=True, signature=self.mark, photo=self.mark)

    def record(self, n=0):
        r = RoadReceipt.objects.order_by("pk")[n]
        return dict(id=r.pk, link=f"/work/road-receipts/{r.pk}")

    def test_authority_image_capture_integrity_and_scoped_download(self):
        self.batch(1, -126, code=400, signature=self.mark)
        self.batch(1, -126, code=400, signature=render(blank=True), authorised=True)
        self.batch(1, -126, code=400, photo="data:image/png;base64,SGVsbG8=", authorised=True)
        self.assertEqual(self.extra(self.trip)["pieces"], 0)
        self.batch(1, -125, **self.images)
        proof = self.record()
        view = self.view(proof)
        self.assertEqual(len(view["content"]["prints"]), 1)
        self.assertIn("proofImage", str(view))
        path = f"/api{proof['link']}/download/archive/"
        self.assertEqual(self.client.get(path, {"version": 19}).status_code, 409)
        result = self.client.get(path, {"version": view["version"]})
        self.assertEqual(result.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(result.content)) as z:
            raw = z.read("signature.png")
            receipt = json.loads(z.read("record.json"))
            self.assertEqual(receipt["signature_sha256"], sha256(raw).hexdigest())
            self.assertEqual(raw, base64.b64decode(self.mark.split(",")[1]))
            self.assertEqual(receipt["quantity"], 5)
            self.assertIn("photo.png", z.namelist())
        self.party(self.member(Role.DRIVER))
        self.call("get", proof["link"][1:], status=403)
        self.assertEqual(self.client.get(path, {"version": view["version"]}).status_code, 403)
        self.party(workspace=self.remote)
        self.call("get", proof["link"][1:], status=404)

    def test_reused_image_review_and_immutable_correction_versions(self):
        self.batch(1, -128, "P1", 2, **self.images)
        self.batch(1, -126, "P2", 3, **self.images)
        original = self.record(1)
        self.assertTrue(self.extra(original)["review"])
        self.assertFalse(self.view(original)["content"]["prints"])
        self.act(original, "review", self.agree, 400)
        self.review(original)
        self.assertFalse(self.extra(original)["review"])
        update = dict(reference="RESOLVED", witness="Confirmed counterparty", **self.proof)
        self.act(original, "amend", dict(update, pieces=6), 400)
        self.act(original, "amend", dict(update, reference="P1"), 400)
        proposed = self.act(original, "amend", update)
        self.act(original, "amend", update, 400)
        self.assertEqual(self.extra(original)["state"], "active")
        self.act(proposed, "review", self.agree, 400)
        self.review(proposed)
        self.assertEqual(self.extra(original)["state"], "replaced")
        self.assertEqual(self.extra(proposed), dict(state="active", review=False, quantity=3))
        self.assertIn("proofImage", str(self.view(original)))
        self.assertNotIn("proofImage", str(self.view(proposed)))
        self.assertEqual(self.extra(self.trip)["pieces"], 5)
        self.assertFalse(Task.objects.filter(source="road-proof", completed_at=None).exists())
        self.assertEqual(RoadReceipt.objects.get(pk=proposed["id"]).event.reference, "P2")
