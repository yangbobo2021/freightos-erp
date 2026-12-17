# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A closed list of freight records. No login, session or credential tables."""

from ..facts.capture import install
from ..semantics.catalogue import BY_MODEL

RELATED = """
    EnquiryReply Attachment Rate RateFile Milestone TaskAllocation
    DutyRoster DutyOffer
    RfqFile RfqEvent RfqPolicy SupplierBid BidSelection BidDocument
    Brief DecisionReview PlanAssignment
    Waybill AirFile House Flight AirLoad Hop GroundReceipt ULD Packing AirIncident AirCredential
    AirAdvice AirRecovery AirChargeCheck AirDisclosure
    VoyageEvent OceanAdvice SeaPart CarrierRequest SeaUnit Stuffing GrossMass SeaEvent SeaClaim
    OceanBill Instructions BillEntry
    BillLine BillEdition AccountEntry BillCredit CostAccrual FundsOrder FundsMovement
    StatementEdition CreditControl CollectionAction PeriodReview FeeBasis Conversion BankShare
    SupplierEnvelope SupplierPacket SupplierLink SupplierCorrection
    CarrierNotice CarrierDecision CarrierCall ProofReading ProofPosting
    PaperIssue ReceiptAdvice OpeningBatch DeliveryVariance CarrierOrder CarrierEvent CarrierPrice
    ServiceCase ServicePosting DispatchNotice DispatchEdition Handover
    AdvancePolicy AllocationPlan Allotment Assessment BrokerCase CargoEdition CargoReport
    Certificate ClientLoad Dossier Draw DwellTariff FreightRequest HubAgreement HubClearing
    HubPlan PaperRequest Quota RateSheet Screening ScreeningList ServiceRun Station TradeControl
    WorkCalendar EvidencePolicy BusinessView ViewSnapshot ViewPin JobEffort BusinessConcept
"""


def register(app):
    install(set(BY_MODEL) | {app.get_model(name) for name in RELATED.split()})
