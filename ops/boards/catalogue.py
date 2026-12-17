# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared discovery for workspace, restricted station and assistant views."""

from .. import product
from ..access import STATION_BOARDS
from .base import BOARDS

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


def visible(workspace, role):
    station = STATION_BOARDS.get(role)
    return [
        b
        for b in BOARDS.values()
        if role in b.read
        and product.permitted(workspace, b)
        and (station is None or b.slug in station)
    ]
