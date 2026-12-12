# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Geographic and financial master data used by offices and movements."""

from datetime import date
from functools import lru_cache
from zoneinfo import available_timezones

from babel import Locale
from babel.core import get_global
from babel.numbers import get_currency_precision, get_territory_currencies
from iso3166 import countries

COUNTRY_CODES = sorted(c.alpha2 for c in countries)
TIME_ZONES = sorted(
    k for k in available_timezones() if not k.startswith(("right/", "posix/")) and k != "localtime"
)
PRIMARY = "USD CNY EUR GBP HKD SGD AUD CAD CHF AED JPY INR BRL ZAR NZD KRW MXN".split()


@lru_cache(maxsize=1)
def master_data():
    zh, en = Locale.parse("zh_Hans"), Locale.parse("en")
    places = {}
    currencies = set(PRIMARY)
    for code in COUNTRY_CODES:
        # Use CLDR tender codes as choices. They do not prescribe an office's accounting policy.
        tender = get_territory_currencies(
            code, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31)
        )
        currencies.update(tender)
        places[code] = {
            "zh": zh.territories.get(code, code),
            "en": en.territories.get(code, code),
            "zones": [],
            "currency": tender[0] if tender else None,
        }

    by_country = get_global("territory_zones")
    for code, place in places.items():
        place["zones"] = [z for z in by_country.get(code, ()) if z in TIME_ZONES]
    money = {
        key: {
            "zh": zh.currencies.get(key, key),
            "en": en.currencies.get(key, key),
            "precision": get_currency_precision(key),
        }
        for key in PRIMARY + sorted(currencies - set(PRIMARY))
    }
    return {"countries": places, "zones": TIME_ZONES, "currencies": money}


def currencies():
    return [(key, key) for key in master_data()["currencies"]]
