# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Synthetic traders, references and loads for the Phase 6 test contract."""

from unittest.mock import patch

from django.utils import timezone
from lxml import etree as et

from ops.ncts import schema
from ops.ncts.bridge import CHANNEL

from .transit import TransitCase, transit_input

MRN = "26GB012345678901J1"
GRN = "26GB0123456789012"
SOURCE = "GB000001"
DEST = "FR000002"


def xml(kind, at, key="EXT-01", **changes):
    stamp = at.split("+")[0]
    day = stamp[:10]
    ref = {"LRN": "LRN1", "MRN": MRN}
    route = {"MRN": MRN}
    dispatch = {
        "CustomsOfficeOfDeparture": {"referenceNumber": SOURCE},
        "HolderOfTheTransitProcedure": {"identificationNumber": "TRADER1"},
    }
    receiving = {
        "CustomsOfficeOfDestinationActual": {"referenceNumber": DEST},
        "TraderAtDestination": {"identificationNumber": "DEMO2"},
    }
    accepted = dict(ref, declarationAcceptanceDate=day)
    auth = dict(
        ref,
        declarationType="T1",
        additionalDeclarationType="A",
        declarationAcceptanceDate=day,
        releaseDate=day,
        security="0",
        reducedDatasetIndicator="0",
        bindingItinerary="0",
    )
    release = dict(
        TransitOperation=auth,
        CustomsOfficeOfDeparture=dispatch["CustomsOfficeOfDeparture"],
        CustomsOfficeOfDestinationDeclared=dict(referenceNumber=DEST),
        HolderOfTheTransitProcedure=dispatch["HolderOfTheTransitProcedure"],
        Guarantee=dict(
            sequenceNumber="1",
            guaranteeType="1",
            GuaranteeReference=dict(
                sequenceNumber="1", GRN=GRN, amountToBeCovered="700.10", currency="GBP"
            ),
        ),
        Consignment=dict(
            containerIndicator="0",
            grossMass="50",
            PlaceOfLoading=dict(UNLocode="GBLON"),
            HouseConsignment=dict(
                sequenceNumber="1",
                grossMass="50",
                ConsignmentItem=dict(
                    goodsItemNumber="1",
                    declarationGoodsItemNumber="1",
                    Commodity=dict(descriptionOfGoods="Books", GoodsMeasure=dict(grossMass="50")),
                    Packaging=dict(sequenceNumber="1", typeOfPackages="PK"),
                ),
            ),
        ),
    )
    data = {
        "028": dict(TransitOperation=accepted, **dispatch),
        "029": release,
        "025": dict(
            TransitOperation=dict(route, releaseDate=day, releaseIndicator="1"), **receiving
        ),
        "043": dict(
            TransitOperation=dict(route, security="0", reducedDatasetIndicator="0"), **receiving
        ),
        "045": dict(TransitOperation=dict(route, writeOffDate=day), **dispatch),
        "051": dict(
            TransitOperation=dict(
                route,
                declarationSubmissionDateAndTime=stamp,
                noReleaseMotivationCode="01",
                noReleaseMotivationText="Additional data",
            ),
            **dispatch,
        ),
    }
    message = "CC" + kind + "C"
    envelope = dict(
        messageSender="PARTNER",
        messageRecipient="PORTFOLD",
        preparationDateAndTime=stamp,
        messageIdentification=key,
        messageType=message,
    )
    root = et.Element("{" + schema.NS + "}" + message, nsmap={"ncts": schema.NS}, PhaseID="NCTS6")

    def add(to, d):
        for k, v in d.items():
            y = et.SubElement(to, k)
            if isinstance(v, dict):
                add(y, v)
            else:
                y.text = v

    add(root, {**envelope, **data[kind]})
    for k, v in changes.items():
        node = root.find(".//" + k)
        assert node is not None, k
        node.text = v
    return et.tostring(root, encoding="utf-8", xml_declaration=True).decode()


class NctsCase(TransitCase):
    def setUp(self):
        super().setUp()
        if not schema.file().is_file():
            for key in ("validate", "verify", "data"):
                mocked = patch.object(schema, key, return_value=None)
                mocked.start()
                self.addCleanup(mocked.stop)
        self.g = self.guarantee(reference=GRN)
        self.j = self.truck()
        self.r = self.add(
            "transit-movements",
            dict(
                transit_input(self.now, self.g, [self.j]),
                departure_office=SOURCE,
                destination_office=DEST,
                stops=[],
            ),
        )
        self.review(self.r)
        self.channel = self.add(
            CHANNEL,
            dict(
                movement=self.r["id"],
                local="PORTFOLD",
                remote="PARTNER",
                trader="DEMO2",
                zone="UTC",
                evidence="Exchange mandate",
            ),
        )
        self.review(self.channel)
        self.tell("file", -20, SOURCE)

    def message(self, k, t, code=200, identifier=None, **kw):
        self.index += 1
        at = self.t(t)
        raw = xml(k, at, identifier or "MSG-" + str(self.index), **kw)
        return self.act(
            self.channel,
            "receive",
            dict(original=raw, received=at, effective=at, evidence="Source verified"),
            code,
        )

    def accept(self, k, t, **kw):
        m = self.message(k, t, **kw)
        self.review(m)
        return m

    def permitted(self):
        self.accept("028", -19)
        self.accept("029", -18)
        self.act_at("verify", -17)
        self.tell("depart", -16, SOURCE)

    def arrival(self):
        return self.act(
            self.channel,
            "arrive",
            dict(
                identifier="IE007-1",
                evidence="Receiver",
                at=self.t(-12),
                simplified=False,
                qualifier="V",
                location_kind="A",
            ),
        )

    def confirm(self, item, code=200):
        return self.act(
            item,
            "confirm",
            dict(
                handed=timezone.now().isoformat(),
                external="API record",
                evidence="Authority receipt",
            ),
            code,
        )
