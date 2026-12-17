# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.http import FileResponse, Http404, HttpResponse
from django.urls import path
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import product
from ..access import STATION_BOARDS, Conflict, Scoped, record_event
from ..advance import reports as advance_reports  # noqa: F401
from ..agency import accounts as agency_accounts  # noqa: F401
from ..agency import statements as principal_statements  # noqa: F401
from ..air import declarations, files, flights, handling, incidents, stock, units  # noqa: F401
from ..bonded import boards as bonded_stock  # noqa: F401
from ..borders import profiles as border_profiles  # noqa: F401
from ..borders import receipts as customs_filings  # noqa: F401
from ..brokerage import board as broker_cases  # noqa: F401
from ..care import boards as care_requests  # noqa: F401
from ..carriage import board as carrier_orders  # noqa: F401
from ..carriage import variances as delivery_variances  # noqa: F401
from ..cds import board as cds_transmissions  # noqa: F401
from ..cds import inbox as cds_notices  # noqa: F401
from ..contracts import agreements, draws, offices, pools  # noqa: F401
from ..contracts import plans as carrier_plans  # noqa: F401
from ..controls import cargo as cargo_data  # noqa: F401
from ..controls import cases as trade_reviews  # noqa: F401
from ..dispatches import board as job_notices  # noqa: F401
from ..dossiers import certificates, packets  # noqa: F401
from ..duty import estimates, notices, plans  # noqa: F401
from ..dwell import assessments  # noqa: F401
from ..entries import register as customs_entries  # noqa: F401
from ..exchange import boards as exchange_boards  # noqa: F401
from ..excise import moves as excise_movements  # noqa: F401
from ..excise import returns as excise_returns  # noqa: F401
from ..fulfilment import outbound as outbound_orders  # noqa: F401
from ..fulfilment import pack_specs  # noqa: F401
from ..hubs import clearing as hub_clearing  # noqa: F401
from ..hubs import plans as hub_plans  # noqa: F401
from ..hubs import services as hub_services  # noqa: F401
from ..liner import bookings as carrier_bookings  # noqa: F401
from ..liner import calls  # noqa: F401
from ..lowvalue import boards as parcel_clearance  # noqa: F401
from ..models import Role
from ..ncts import boards as ncts_exchanges  # noqa: F401
from ..portal import booking as customer_bookings  # noqa: F401
from ..portal import desk as client_files  # noqa: F401
from ..portal import packdesk as client_plans  # noqa: F401
from ..rail import bill_board as rail_settlements  # noqa: F401
from ..rail import cards as rail_equipment  # noqa: F401
from ..rail import order_board, price_board, stay_board, train_board  # noqa: F401
from ..railnet import boards as rail_exchange  # noqa: F401
from ..railnet import ecn_board as ecn_exchange  # noqa: F401
from ..railnet import instruction_board as rail_carload  # noqa: F401
from ..river import cards as river_equipment  # noqa: F401
from ..river import order_board as river_orders  # noqa: F401
from ..river import schedules as river_schedules  # noqa: F401
from ..road import (  # noqa: F401
    batches,
    bill_board,
    duty_board,
    energy_board,
    issue_board,  # noqa: F401
    matrix,
    orders,
    plan_board,
    run_board,
    shift_rules,
    tariff_board,
)
from ..road import profiles as carrier_profiles  # noqa: F401
from ..sea import bookings as ocean_bookings  # noqa: F401
from ..supply import catalog, dispatch, planning, programs  # noqa: F401
from ..tariff import cases as tariff_cases  # noqa: F401
from ..transit import board as transit_movements  # noqa: F401
from ..warehouse import count_board as cycle_counts  # noqa: F401
from ..warehouse import handling_board as device_handling  # noqa: F401
from ..warehouse import kit_board as assembly  # noqa: F401
from ..warehouse import openings as inventory_openings  # noqa: F401
from ..warehouse import receiving as inbound_notices  # noqa: F401
from ..warehouse import relay_board as warehouse_relay  # noqa: F401
from ..warehouse import rent_board as warehouse_billing  # noqa: F401
from ..warehouse import replenish as replenishment  # noqa: F401
from ..warehouse import sites as storage_sites  # noqa: F401
from ..warehouse import stock as stock_events  # noqa: F401
from ..warehouse import transfers as stock_transfers  # noqa: F401
from ..yard import boards as yard_resources  # noqa: F401
from ..yard import visit_board as yard_gate  # noqa: F401
from .base import BOARDS, resolve
from .forms import pair
from .related import Related

MODULES = {
    "trade": "商务与运力|Contracts & capacity",
    "stock": "仓库与库存|Warehouse & stock",
    "road": "公路与车队|Road & fleet",
    "yard": "场站与堆场|Yards & depots",
    "rail": "铁路与车皮|Rail & wagons",
    "river": "内河与驳船|Inland waterways",
    "supply": "采购与订单|Orders & supply",
    "ocean": "海运运营|Ocean operations",
    "land": "提送与承运|Collection & carriage",
    "hubs": "联运枢纽|Transfer hubs",
    "liner": "班轮与船代|Liner and agency",
    "finance": "企业财务|Finance",
    "customs": "报关与归类|Customs & tariff",
    "controls": "贸易合规|Trade compliance",
    "services": "客户服务|Customer service",
    "dossiers": "交单与证明|Trade documents",
    "air": "空运运营|Air operations",
}


class Catalog(Scoped, APIView):
    station_access = True

    def get(self, request):
        modules = []
        for key, title in MODULES.items():
            resources = [
                b.info()
                for b in BOARDS.values()
                if b.module == key
                and product.permitted(request.workspace, b)
                and request.member.role in b.read
                and b.slug in STATION_BOARDS.get(request.member.role, (b.slug,))
            ]
            if resources:
                modules.append({"key": key, "title": pair(title), "boards": resources})
        return Response(modules)


class Items(Scoped, APIView):
    station_access = True

    def get(self, request, slug, pk=None):
        board = resolve(request, slug)
        if pk is None:
            return Response(board.index())
        from ..ownership.read import annotate

        data = board.detail(board.obj(pk))
        annotate(request, board.model, [data])
        return Response(data)


class Export(Scoped, APIView):
    def get(self, request, slug, pk, key):
        board = resolve(request, slug)
        obj = board.obj(pk)
        if obj is None or key not in (available := board.downloads(obj)):
            raise Http404
        if request.query_params.get("version") != str(obj.version):
            raise Conflict("请刷新后导出当前版本。")
        _, name = available[key]
        payload, mime = board.download(obj, key)
        if hasattr(payload, "read"):
            response = FileResponse(payload, as_attachment=True, filename=name, content_type=mime)
        else:
            from django.utils.http import content_disposition_header

            response = HttpResponse(payload, content_type=mime)
            response["Content-Disposition"] = content_disposition_header(True, name)
        response["Cache-Control"] = "private, no-store"
        record_event(
            request, obj, "export", board.headline(obj), key=key, name=name, version=obj.version
        )
        return response


class Act(Scoped, APIView):
    station_access = True
    write_roles = tuple(Role)

    def dispatch(self, request, *args, **kwargs):
        board = BOARDS.get(kwargs["slug"])
        action = board and board.commands.get(kwargs["action"])
        self.readonly_post = bool(action and action.preview)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, slug, pk, action, field=None):
        board = resolve(request, slug)
        obj = board.obj(pk)
        cmd = board.action(action, obj)
        fields = cmd.inputs(board, obj)
        if field:
            for key in field.split("."):
                f = next((item for item in fields if item.key == key), None)
                if not f:
                    raise Http404
                fields = f.children
            if not f.lookup:
                raise Http404
            return Response(f.lookup.options(request, obj))
        return Response(
            {
                **cmd.public(),
                "version": obj.version if obj else None,
                "fields": [f.public() for f in fields],
            }
        )

    def post(self, request, slug, pk, action, field=None):
        if field:
            raise Http404
        board = resolve(request, slug)
        obj = board.obj(pk)
        cmd = board.action(action, obj)
        return Response(
            board.perform(cmd, obj), status=201 if cmd.create and not cmd.preview else 200
        )


urlpatterns = [
    path("related/<slug:scope>/<int:pk>/", Related.as_view()),
    path("work/", Catalog.as_view()),
    path("work/<slug:slug>/", Items.as_view()),
    path("work/<slug:slug>/<int:pk>/", Items.as_view()),
    path("work/<slug:slug>/<int:pk>/download/<slug:key>/", Export.as_view()),
    path("work/<slug:slug>/<int:pk>/<slug:action>/", Act.as_view()),
    path("work/<slug:slug>/<int:pk>/<slug:action>/<str:field>/", Act.as_view()),
]
