# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

from ops.cds import schemas
from ops.models import Workspace

from .borders import BorderCase


class CDSCase(BorderCase):
    """Use the pinned XSD if installed. Exercise routing with a substitute in offline CI."""

    def setUp(self):
        super().setUp()
        self.active_schema = (schemas.directory() / "1.0" / "schemas").is_dir()
        if not self.active_schema:
            bypass = patch("ops.cds.schemas.schema")
            self.addCleanup(bypass.stop)
            bypass.start()
        self.defaults.update(
            procedure="4000", party_id_code="GB123456789001", declarant_id_code="GB123456789002"
        )
        self.post = dict(confirmed=True, **self.ok)

    def training(self):
        Workspace.objects.filter(pk=self.workspace.pk).update(training=True)
        self.workspace.refresh_from_db()

    def ready(self):
        self.e = self.approved()
        self.p = self.profile(channel="gateway")
        self.f = self.approved_filing(self.e, self.p)
        return self.f

    def preview(self, version="1.0"):
        return self.add(
            "cds-transmissions", dict(filing=self.f["id"], api_version=version), 200, "plan"
        )["preview"]["options"][0]["values"]

    def stage(self, version="1.0", approve=False):
        self.ready()
        m = self.add("cds-transmissions", dict(self.preview(version), **self.note))
        if approve:
            self.approve(m)
        return m

    def approve(self, m, code=200, **kw):
        self.use(self.supervisor, self.workspace)
        result = self.act(m, "review", {**self.post, **kw}, code)
        self.use(self.owner, self.workspace)
        return result
