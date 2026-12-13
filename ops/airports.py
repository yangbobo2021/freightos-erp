# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Searchable reference data, independent of the live flight and capacity records."""

from functools import lru_cache

import airportsdata
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import Scoped
from .regions import COUNTRY_CODES

NAMES = {
    "PVG": "上海浦东",
    "SHA": "上海虹桥",
    "CAN": "广州白云",
    "SZX": "深圳宝安",
    "PEK": "北京首都",
    "PKX": "北京大兴",
    "HKG": "香港国际",
    "CTU": "成都双流",
    "TFU": "成都天府",
    "CKG": "重庆江北",
    "HGH": "杭州萧山",
    "NKG": "南京禄口",
    "KMG": "昆明长水",
    "CGO": "郑州新郑",
    "TAO": "青岛胶东",
    "WUH": "武汉天河",
    "XMN": "厦门高崎",
    "TPE": "桃园",
    "FRA": "法兰克福",
    "AMS": "阿姆斯特丹",
    "CDG": "巴黎戴高乐",
    "LHR": "伦敦希思罗",
    "LGG": "列日",
    "SIN": "新加坡樟宜",
    "NRT": "东京成田",
    "HND": "东京羽田",
    "ICN": "首尔仁川",
    "DXB": "迪拜国际",
    "DOH": "多哈",
    "JFK": "纽约肯尼迪",
    "LAX": "洛杉矶国际",
    "SFO": "旧金山国际",
    "ORD": "芝加哥奥黑尔",
    "ATL": "亚特兰大",
    "SYD": "悉尼国际",
    "DEL": "新德里",
    "BOM": "孟买",
    "BKK": "曼谷素万那普",
    "MIA": "迈阿密国际",
}


@lru_cache(maxsize=1)
def airports():
    return {
        iata: {
            "code": r["country"] + iata,
            "iata": iata,
            "icao": r["icao"],
            "country": r["country"],
            "city": r["city"],
            "zh": NAMES.get(iata, r["name"]),
            "en": r["name"],
            "kind": "airport",
            "lat": r["lat"],
            "lon": r["lon"],
            "time_zone": r["tz"],
        }
        for iata, r in airportsdata.load("IATA").items()
        if r["country"] in COUNTRY_CODES and len(iata) == 3 and iata.isalpha()
    }


def airport_code(value):
    return airports().get(value, {}).get("code", value)


class Airports(Scoped, APIView):
    def get(self, request):
        query = request.query_params.get("q", "").strip().casefold()[:100]
        data = airports()
        if "exact" in request.query_params:
            stations = {}
            for raw in request.query_params.getlist("exact")[:2]:
                key = raw.strip().upper()
                match = data.get(key[-3:])
                if match and key in (match["iata"], match["code"]):
                    stations[match["code"]] = match
            return Response(list(stations.values()))
        if not query:
            return Response([data[code] for code in NAMES if code in data])
        fields = ("iata", "code", "icao", "city", "zh", "en")
        rows = []
        for r in data.values():
            words = [r[k].casefold() for k in fields]
            if any(query in word for word in words):
                score = (
                    0
                    if query in words[:3]
                    else 1
                    if words[0].startswith(query)
                    else 2
                    if any(word.startswith(query) for word in words)
                    else 3
                )
                rows.append((score, r["iata"], r))
        return Response([r for _, _, r in sorted(rows)[:30]])
