# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.urls import path
from rest_framework.routers import SimpleRouter

from .air import rating_views
from .air.recovery_views import Coordinate, Recovery
from .airports import Airports
from .billing import fee_views
from .billing import runs as bill_runs
from .billing.accruals import Accruals
from .billing.cash_view import CashFlow
from .billing.collection_views import Collections
from .billing.credit_control import CreditControls
from .billing.fund_views import Funds
from .billing.journal_views import Periods
from .billing.open_accounts import Aging
from .billing.statements import Statements
from .billing.views import Bills
from .boards.related import Backlog
from .boards.views import urlpatterns as board_urls
from .commercial import Quotes, Rates
from .contracts import allocation, cost_views
from .decisions.service_review import views as service_review
from .decisions.views import Briefs, ReadInstruction, Studio
from .directory.catalogue import Products, Sites
from .directory.parties import Compare, Customers
from .directory.references import Lookup as DirectoryLookup
from .documents import Documents, Inbound
from .finance import Charges
from .finder import Search
from .freight import Cargo, Legs
from .handover.urls import urlpatterns as handover_urls
from .imports import Imports, SheetPreview
from .insights import Analytics, Decisions, History, Overview, Ports
from .interfaces.actions import Commands, Preview, Proposed
from .interfaces.ask import WorkAssistant
from .interfaces.catalogue import Directory, RecordFacts
from .interfaces.concepts import Concepts
from .interfaces.evidence import Download, JobChain, Timeline
from .interfaces.explore import Explore
from .interfaces.library import Library, OpenView
from .interfaces.quality import Quality
from .interfaces.readers import Notices, PacketReader
from .interfaces.retention import Inventory, Policy, Retained
from .interfaces.threads import Prepare, Thread, Threads, Transfer
from .interfaces.views import Adjust, Destinations
from .ledger import Remittances
from .metrics.branches import Branches
from .metrics.saved import SavedViews
from .metrics.sea_view import ForwardDetail
from .metrics.views import Operations
from .offices import Geography, Locations, Offices
from .opening import views as opening
from .ownership import views as ownership
from .payables.views import Packets
from .portal.receipt_desk import Receipts
from .portal.urls import urlpatterns as client_urls
from .ratefiles import service as rate_sources
from .reading.intake import Triage
from .rfq.views import Enquiries
from .road.field import FieldUpdates
from .road.kit import DriverKit
from .sales.views import Opportunities
from .schedule import Schedule, SchedulePreview
from .teamwork import transfer as duties
from .teamwork import views as team
from .transport import Consols, Containers, Shipments
from .workflow import Rules, Tasks

router = SimpleRouter()
router.register("opening-shipments", opening.Shipments, basename="opening-shipments")
router.register("opening-balances", opening.Balances, basename="opening-balances")
router.register("briefs", Briefs)
router.register("carrier-notices", Notices)
router.register("bills", Bills)
router.register("collections", Collections)
router.register("credit-controls", CreditControls)
router.register("statements", Statements)
router.register("periods", Periods)
router.register("accruals", Accruals)
router.register("funds", Funds)
router.register("payables", Packets)
router.register("shipments", Shipments)
router.register("cargo", Cargo)
router.register("legs", Legs)
router.register("consols", Consols)
router.register("containers", Containers)
router.register("tasks", Tasks)
router.register("locations", Locations)
router.register("rules", Rules)
router.register("charges", Charges)
router.register("receipts", Receipts)
router.register("remittances", Remittances)
router.register("customers", Customers)
router.register("sites", Sites)
router.register("products", Products)
router.register("rates", Rates)
router.register("quotes", Quotes)
router.register("pipeline", Opportunities)
router.register("documents", Documents)
router.register("inbox", Inbound)
router.register("rfqs", Enquiries, basename="rfqs")
router.register("audit", History)
urlpatterns = (
    router.urls
    + board_urls
    + client_urls
    + handover_urls
    + [
        path("performance/forward/<int:pk>/", ForwardDetail.as_view()),
        path("air-charges/<int:pk>/", rating_views.AirCharges.as_view()),
        path("air-charges/<int:pk>/preview/", rating_views.Preview.as_view()),
        path("air-charges/<int:pk>/<int:entry>/withdraw/", rating_views.Withdraw.as_view()),
        path("capacity/", allocation.Capacity.as_view()),
        path("capacity/preview/", allocation.Preview.as_view()),
        path("capacity/<int:pk>/costs/", cost_views.Procurement.as_view()),
        path("flight-recovery/<int:pk>/", Recovery.as_view()),
        path("flight-recovery/<int:pk>/preview/", Coordinate.as_view()),
        path("opening-balances/preview/", opening.Preview.as_view()),
        path("opening-shipments/preview/", opening.ShipmentPreview.as_view()),
        path("payables/<int:pk>/read/", PacketReader.as_view()),
        path("field/<int:pk>/kit/", DriverKit.as_view()),
        path("field/<int:pk>/kit/<int:member>/<slug:action>/", DriverKit.as_view()),
        path("field/", FieldUpdates.as_view()),
        path("field/<int:pk>/", FieldUpdates.as_view()),
        path("directory/compare/", Compare.as_view()),
        path("directory/lookup/", DirectoryLookup.as_view()),
        path("duties/", duties.Roster.as_view()),
        path("duties/<int:pk>/", duties.Roster.as_view()),
        path("duty-transfers/preview/", duties.Preview.as_view()),
        path(
            "responsibilities/",
            ownership.Responsibilities.as_view(http_method_names=["get", "head", "options"]),
        ),
        path("responsibilities/roster/", ownership.Roster.as_view()),
        path("responsibilities/bottlenecks/", ownership.Bottlenecks.as_view()),
        path(
            "responsibilities/<slug:resource>/<int:target>/", ownership.Responsibilities.as_view()
        ),
        path("duty-transfers/", duties.Transfers.as_view()),
        path("duty-transfers/<int:pk>/", duties.Evidence.as_view()),
        path("teams/", team.Teams.as_view()),
        path("teams/<int:pk>/queue/", team.Dispatch.as_view()),
        path("teams/<int:pk>/preview/", team.Suggest.as_view()),
        path("teams/<int:pk>/assign/", team.Assign.as_view()),
        path("teams/<int:pk>/performance/", team.Performance.as_view()),
        path("allocations/<int:pk>/", team.Reasoning.as_view()),
        path("studio/", Studio.as_view()),
        path("studio/backlog/", Backlog.as_view()),
        path("studio/read/", ReadInstruction.as_view()),
        path("studio/triage/", Triage.as_view()),
        path("airports/", Airports.as_view()),
        path("offices/", Offices.as_view()),
        path("geography/", Geography.as_view()),
        path("schedule/", Schedule.as_view()),
        path("schedule/preview/", SchedulePreview.as_view()),
        path("imports/", Imports.as_view()),
        path("imports/preview/", SheetPreview.as_view()),
        path("imports/rates/inspect/", rate_sources.Inspect.as_view()),
        path("imports/rates/files/", rate_sources.History.as_view()),
        path("imports/rates/files/<int:pk>/", rate_sources.History.as_view()),
        path("imports/rates/files/<int:pk>/original/", rate_sources.Original.as_view()),
        path("cashflow/", CashFlow.as_view()),
        path("fee-checks/<int:pk>/", fee_views.Checks.as_view()),
        path("fee-checks/<int:pk>/anchors/", fee_views.Anchors.as_view()),
        path("fee-checks/<int:pk>/review/<int:record>/", fee_views.Review.as_view()),
        path("bill-runs/", bill_runs.Runs.as_view()),
        path(
            "bill-runs/<int:pk>/",
            bill_runs.Runs.as_view(http_method_names=["get", "head", "options"]),
        ),
        path("bill-runs/candidates/", bill_runs.Pick.as_view()),
        path("bill-runs/preview/", bill_runs.Preview.as_view()),
        path("aging/", Aging.as_view()),
        path("overview/", Overview.as_view()),
        path("decisions/", Decisions.as_view()),
        path("ports/", Ports.as_view()),
        path("actions/", Commands.as_view()),
        path("actions/preview/", Preview.as_view()),
        path("actions/<uuid:uid>/", Proposed.as_view()),
        path("evidence/shipments/<int:pk>/chain/", JobChain.as_view()),
        path("evidence/policy/", Policy.as_view()),
        path("evidence/retained/", Inventory.as_view()),
        path("evidence/retained/<uuid:uid>/", Retained.as_view()),
        path("evidence/<slug:kind>/<int:pk>/", Timeline.as_view()),
        path("evidence/<slug:kind>/<int:pk>/originals/<uuid:uid>/", Download.as_view()),
        path("semantics/", Directory.as_view()),
        path("semantics/<slug:kind>/<int:pk>/", RecordFacts.as_view()),
        path("search/", Search.as_view()),
        path("performance/", Operations.as_view()),
        path("performance/followups/", service_review.Review.as_view()),
        path("performance/followups/confirm/", service_review.Confirm.as_view()),
        path("performance/views/", SavedViews.as_view()),
        path("performance/branches/", Branches.as_view()),
        path("analytics/", Analytics.as_view()),
        path("assist/", WorkAssistant.as_view()),
        path("views/destinations/", Destinations.as_view()),
        path("views/adjust/", Adjust.as_view()),
        path("explore/", Explore.as_view()),
        path("concepts/", Concepts.as_view()),
        path("quality/", Quality.as_view()),
        path("views/library/", Library.as_view()),
        path("views/library/<uuid:uid>/", OpenView.as_view()),
        path("threads/", Threads.as_view()),
        path("threads/<uuid:uid>/", Thread.as_view()),
        path("threads/<uuid:uid>/transfer/", Transfer.as_view()),
        path("threads/<uuid:uid>/preview/", Prepare.as_view()),
    ]
)
