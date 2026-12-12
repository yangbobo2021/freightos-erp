# SPDX-FileCopyrightText: 2026 yangbobo2021
from unittest.mock import patch

from ops.cds import schemas
from ops.models import Workspace

from .borders import BorderCase


def offline_contract():
    from lxml import etree as ET

    # The fixture checks the WCO envelope. Only an installed HMRC edition checks message fields.
    return ET.XMLSchema(
        ET.fromstring(
            f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="{schemas.META}">
        <xs:element name="MetaData"><xs:complexType><xs:sequence>
        <xs:any minOccurs="1" maxOccurs="unbounded" processContents="skip" />
        </xs:sequence></xs:complexType></xs:element></xs:schema>""".encode()
        )
    )


class CDSCase(BorderCase):
    """Use the pinned XSD if installed. Exercise routing with a substitute in offline CI."""

    def setUp(self):
        super().setUp()
        self.active_schema = (schemas.directory() / "1.0" / "schemas").is_dir()
        if not self.active_schema:
            bypass = patch("ops.cds.schemas.schema", return_value=offline_contract())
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
