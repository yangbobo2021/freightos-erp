# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from unittest import skipUnless
from unittest.mock import patch

from django.test import SimpleTestCase, tag
from rest_framework.exceptions import ValidationError

from ops.models import Shipment
from ops.ncts import schema
from ops.ncts.models import TransitMessage
from ops.transit.process import guard

from .ncts import DEST, SOURCE, NctsCase, xml


@tag("operator")
class SchemaTests(SimpleTestCase):
    def test_unexpected_archive(self):
        with self.assertRaises(ValidationError):
            schema.verify(b"other schema")

    @skipUnless(
        schema.file().exists(), "Run manage.py ncts_schemas --install to check official XSDs."
    )
    def test_hmrc_phase_six_real_schemas(self):
        self.assertEqual(schema.verify(schema.data()), 39)
        dt = "2026-01-02T03:04:05+00:00"
        for k in ["028", "029", "025", "043", "045", "051"]:
            with self.subTest(k=k):
                self.assertTrue(schema.inspect(xml(k, dt)).tag.endswith("CC" + k + "C"))
        with self.assertRaises(ValidationError):
            schema.inspect(xml("028", dt, MRN="invalid"))


class MessageTests(NctsCase):
    def test_identity_match_schema_approval_and_deduplication(self):
        self.tell("accept", -18, SOURCE, code=400)
        self.message("028", -19, 400, LRN="OTHER")
        self.message("028", -19, 400, referenceNumber="GB000003")
        self.message("028", -19, 400, messageRecipient="OTHER")
        self.message("028", -19, 400, identificationNumber="OTHER")
        self.message("028", -19, 400, messageType="CC025C")
        m = self.message("028", -19, identifier="M1")
        self.message("028", -19, 400, identifier="M1")
        self.act(m, "review", self.ok, 400)
        self.assertEqual(self.extra(self.r)["state"], "filed")
        self.review(m)
        self.assertEqual(self.extra(self.r)["state"], "registered")
        self.message("029", -18, 400, amountToBeCovered="1000")
        self.message("029", -18, 400, grossMass="49.9")
        self.message("029", -18, 400, MRN="26GB012345678902J2")
        self.message("029", -18, 400, releaseDate="2022-01-01")
        self.accept("029", -18)
        self.assertEqual(self.extra(self.r)["state"], "permit")
        self.act_at("verify", -17, peer=True, code=400)
        self.act_at("verify", -17)

    def test_arrival_unloading_and_partial_release_never_grants_whole_movement(self):
        self.permitted()
        with patch("django.utils.timezone.now", return_value=self.now - timedelta(hours=12)):
            m = self.arrival()
        self.assertFalse(self.view(m)["downloads"])
        self.review(m)
        self.assertEqual(self.extra(m)["state"], "checked")
        response = self.client.get(
            f"/api{m['link']}/download/xml/?version={self.view(m)['version']}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            schema.inspect(response.content).findtext(
                "CustomsOfficeOfDestinationActual/referenceNumber"
            ),
            DEST,
        )
        with patch(
            "django.utils.timezone.now", return_value=self.now - timedelta(hours=11, minutes=30)
        ):
            self.confirm(m)
        self.assertEqual(self.extra(self.r)["state"], "arrived")
        self.accept("043", -11)
        self.act_at("tally", -10, items=self.tally_data(), condition="ok")
        with patch("django.utils.timezone.now", return_value=self.now - timedelta(hours=10)):
            out = self.act(
                self.channel,
                "unloaded",
                dict(identifier="IE044-1", note="Received", evidence="Unloaded"),
            )
        self.review(out)
        with patch(
            "django.utils.timezone.now", return_value=self.now - timedelta(hours=9, minutes=30)
        ):
            self.confirm(out)
        self.message("025", -9, 400, releaseIndicator="7")
        partial = self.accept("025", -9, releaseIndicator="2")
        self.assertEqual(self.extra(partial)["action"], "hold")
        self.assertTrue(self.extra(self.r)["blocked"])
        self.tell("resume", -8, DEST)
        self.assertEqual(self.extra(self.r)["state"], "tallied")
        self.accept("025", -7)
        self.act_at("verify", -6)
        j = Shipment.objects.get(pk=self.j["id"])
        guard(j, "release")
        p = self.message("045", -5)
        with self.assertRaises(ValidationError):
            guard(j, "release")
        self.review(p)
        self.assertEqual(self.extra(self.r)["state"], "discharged")
        self.act_at("settle", -4, called=0)
        self.assertEqual(self.extra(self.g)["free"], "1000.00")
        self.assertEqual(TransitMessage.objects.count(), 8)

    def test_new_intervention_prevents_stale_dispatch(self):
        self.permitted()
        m = self.arrival()
        self.review(m)
        self.tell("incident", -15, SOURCE)
        self.confirm(m, 409)
        self.assertEqual(self.extra(self.r)["state"], "moving")
        self.assertTrue(self.extra(self.r)["blocked"])
