# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Public historical fields for source documents behind a shipment.

These extensions expose evidence, not extra operands on the general query API.
Do not publish full carrier manifests, other houses, or per-user private plan inputs.
"""

from ..air import models as air
from ..billing.models import FundsOrder
from ..carriage.models import CarrierEvent, CarrierOrder
from ..foundation.roles import COMMERCIAL, FINANCE, LEADS, OPERATIONS, Role
from ..models import Brief, DecisionReview, Rate
from ..notices.models import ProofPosting
from ..sea import models as sea
from ..semantics.catalogue import INTERNAL

PROOFS = {
    "rates": (
        Rate,
        COMMERCIAL,
        "number mode direction origin destination carrier basis equipment currency buy sell valid_from valid_until transit_days active increment divisor minimum_buy minimum_sell",
    ),
    "briefs": (
        Brief,
        INTERNAL,
        "number kind state title actor enquiry shipment selected_by selected_at action outcome",
    ),
    "assessments": (
        DecisionReview,
        (*LEADS, Role.AUDITOR),
        "plan reviewer verdict reason comment digest",
    ),
    "carrier-orders": (
        CarrierOrder,
        INTERNAL,
        "number shipment leg purpose mode state carrier service collect deliver ready_at collect_by due_at tracking collected_at received_at received incident issues",
    ),
    "carrier-events": (
        CarrierEvent,
        INTERNAL,
        "order actor at action state person pieces evidence receipt incident",
    ),
    "signed-receipts": (
        ProofPosting,
        (*OPERATIONS, Role.DISPATCH),
        "notice reading row event decision digest",
    ),
    "air-houses": (
        air.House,
        INTERNAL,
        "file shipment label pieces weight volume reviewed_at review released_at release_to receipt",
    ),
    "air-loads": (air.AirLoad, INTERNAL, "booking house pieces weight volume"),
    "air-sectors": (
        air.Hop,
        INTERNAL,
        "booking flight partner sequence active state accepted acceptance depart lift arrive receipt resolution retired",
    ),
    "flights": (
        air.Flight,
        INTERNAL,
        "number code carrier aircraft origin destination depart arrive cutoff state reference",
    ),
    "air-incidents": (
        air.AirIncident,
        INTERNAL,
        "number hop house kind occurred pieces report task state recovered recovery resolution history",
    ),
    "air-units": (air.ULD, INTERNAL, "number flight code owner state seal return_receipt"),
    "air-packing": (air.Packing, INTERNAL, "hop load unit pieces weight volume receipt active"),
    "sea-parts": (sea.SeaPart, INTERNAL, "booking shipment active linked previous_ref party_ref"),
    "sea-requests": (
        sea.CarrierRequest,
        INTERNAL,
        "booking kind seq actor at evidence reply reply_time reference response replied_by",
    ),
    "sea-units": (sea.SeaUnit, INTERNAL, "number booking code seal state receipt"),
    "stuffing": (
        sea.Stuffing,
        INTERNAL,
        "unit part line packages weight volume marks actor at receipt voided received damaged discharge",
    ),
    "gross-mass": (
        sea.GrossMass,
        INTERNAL,
        "unit revision method kg expected measured shipper signed_by provider basis variance status by reviewed assessment reviewed_at carrier_ref terminal_ref carrier_at terminal_at",
    ),
    "sea-events": (sea.SeaEvent, INTERNAL, "unit stage at station evidence actor"),
    "sea-claims": (
        sea.SeaClaim,
        INTERNAL,
        "number item task at state recovered closed_at outcome by",
    ),
    "ocean-bills": (
        sea.OceanBill,
        INTERNAL,
        "number booking part reference revision kind state issuer delivery_order valid_until released_at",
    ),
    "voyages": (sea.VoyageEvent, INTERNAL, "booking stage at vessel voyage port evidence actor"),
    "funds": (
        FundsOrder,
        (*FINANCE, Role.AUDITOR),
        "number kind state shipment source party direction currency amount remaining planned_on last_on reason evidence applicant reviewer reviewed_at opinion",
    ),
}
