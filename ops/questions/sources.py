# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A bounded example of observations that are actually used by the requested measure."""

from ..boards.forms import pair

EVENTS = {
    "late": ("已过预计离港日", "Past ETD"),
    "missed": ("已过截点", "Past cut-off"),
    "soon": ("截点临近", "Near cut-off"),
    "correct": ("待补正", "Update required"),
    "revision": ("变更待核", "Review changes"),
    "slow": ("久候首次回执", "Slow first reply"),
}
FOCUS = {
    "watch",
    "near",
    "slow",
    "change",
    "revision",
    "open",
    "pending",
    "confirmed",
    "cutoff",
    "late",
    "cancelling",
    "with_history",
}


def ocean_details(row, q):
    t = q.t
    info = row.source
    details = [row.dims["carrier"][1], row.dims["lane"][1]]
    if info["cutoff"]:
        details.append(t("截点 ", "Cut-off ") + str(info["cutoff"]))
    for flag in info["flags"]:
        if flag == "soon" and not info["cutoff"]:
            details.append(t("临近预计离港日", "Near ETD"))
        else:
            details.append(t(*EVENTS[flag]))
    details.append(t("历史回执 ", "Past replies ") + str(info["count"]))
    return details


class Sample:
    def __init__(self, report, measure, limit=6):
        # Several independent reports group by booking party. Only the report
        # identifies which source shape and inclusion policy the rows use.
        self.report = report
        self.measure = measure
        self.limit = limit
        self.observed = []
        self.zeros = []

    def collect(self, row):
        if len(self.observed) >= self.limit:
            return
        raw = self.measure.value(row.values)
        if raw is None:
            return
        if self.report == "forward" and self.measure.key in FOCUS and not raw:
            return
        if (
            self.report == "service"
            and self.measure.key in ("delivery_review", "reduced", "shortfall", "unquantified")
            and not raw
        ):
            return
        if self.report == "feecheck" and self.measure.mode == "sum" and not raw:
            return
        # For sparse sums (e.g. late invoices) show nonzero contributions first.
        # Do not bias the mix of successful and missed events in a rate.
        bucket = self.zeros if self.measure.mode == "sum" and not raw else self.observed
        if len(bucket) < self.limit:
            bucket.append(row)

    def records(self, q, show):
        result = []
        for row in (self.observed + self.zeros)[: self.limit]:
            value = self.measure.individual(row.values)
            event = row.dims.get("event")
            details = [str(row.day)]
            target = row.href
            if self.report == "forward":
                details.extend(ocean_details(row, q))
                target = row.source["link"]
            if event:
                details.append(pair(event[1])[int(q.en)])
            if self.report == "service" and self.measure.key in (
                "delivery_review",
                "reduced",
                "shortfall",
                "signed_pieces",
            ):
                details_for_metric = (
                    reversed(row.details) if self.measure.key == "signed_pieces" else row.details
                )
                for _label, number, href in details_for_metric:
                    if href.startswith(("/work/delivery-variances/", "/work/carrier-orders/")):
                        target = href
                        details.append(number)
                        break
            if self.report == "contractcost":
                details.extend((row.dims["party"][1], pair(row.dims["state"][1])[int(q.en)]))
            if self.report == "feecheck":
                for key in ("ar_basis", "ap_basis"):
                    details.append(key[:2].upper() + " · " + pair(row.dims[key][1])[int(q.en)])
                if row.values.get("wait_days") is not None:
                    details.append(str(row.values["wait_days"]) + q.t(" 天待核", " days to check"))
            if self.report == "billflow" and (phase := row.dims.get("billing_phase")):
                details.extend((row.dims["job"][1], pair(phase[1])[int(q.en)]))
                if row.values.get("wait_days") is not None:
                    details.append(f"{row.values['wait_days']}" + q.t(" 天待开", " days unbilled"))
            if row.ref:
                details.append(row.ref)
            result.append(
                dict(
                    label=row.number,
                    value=show({"value": value}) if value is not None else "—",
                    note=" · ".join(details),
                    to=target,
                )
            )
        return result
