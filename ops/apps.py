# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.apps import AppConfig


class OpsConfig(AppConfig):
    name = "ops"

    def import_models(self):
        super().import_models()
        from .actions import models as action_models  # noqa: F401
        from .advance import models as advance_models  # noqa: F401
        from .agency import models as agency_models  # noqa: F401
        from .air import models as air_models  # noqa: F401
        from .billing import models as billing_models  # noqa: F401
        from .bonded import models as bond_models  # noqa: F401
        from .borders import models as border_models  # noqa: F401
        from .brokerage import models as brokerage_models  # noqa: F401
        from .care import models as care_models  # noqa: F401
        from .carriage import models as carriage_models  # noqa: F401
        from .cds import models as cds_models  # noqa: F401
        from .contracts import models as contract_models  # noqa: F401
        from .controls import models as control_models  # noqa: F401
        from .dialogue import models as dialogue_models  # noqa: F401
        from .directory import models as directory_models  # noqa: F401
        from .dispatches import models as dispatch_models  # noqa: F401
        from .dossiers import models as dossier_models  # noqa: F401
        from .duty import models as duty_models  # noqa: F401
        from .dwell import models as dwell_models  # noqa: F401
        from .entries import models as customs_entries  # noqa: F401
        from .exchange import models as exchange_models  # noqa: F401
        from .excise import models as excise_models  # noqa: F401
        from .explore import models as explore_models  # noqa: F401
        from .facts import models as fact_models  # noqa: F401
        from .fulfilment import models as fulfilment_models  # noqa: F401
        from .handover import models as handover_models  # noqa: F401
        from .hubs import models as hub_models  # noqa: F401
        from .liner import models as liner_models  # noqa: F401
        from .lowvalue import models as lowvalue_models  # noqa: F401
        from .metrics import models as metrics_models  # noqa: F401
        from .ncts import models as transit_packets  # noqa: F401
        from .notices import models as notice_models  # noqa: F401
        from .opening import models as opening_models  # noqa: F401
        from .ownership import models as ownership_models  # noqa: F401
        from .payables import models as payables_models  # noqa: F401
        from .portal import models as portal_models  # noqa: F401
        from .quality import models as quality_models  # noqa: F401
        from .rail import models as rail_models  # noqa: F401
        from .railnet import models as rail_exchange_models  # noqa: F401
        from .rfq import models as rfq_models  # noqa: F401
        from .river import models as river_models  # noqa: F401
        from .road import models as road_models  # noqa: F401
        from .sales import models as sales_models  # noqa: F401
        from .sea import models as sea_models  # noqa: F401
        from .supply import models as supply_models  # noqa: F401
        from .tariff import models as tariff_models  # noqa: F401
        from .teamwork import models as team_models  # noqa: F401
        from .transit import models as transit_models  # noqa: F401
        from .warehouse import models as warehouse_models  # noqa: F401
        from .yard import models as yard_models  # noqa: F401

    def ready(self):
        from .application.trail import register
        from .ownership.install import install

        register(self)
        install(self)
