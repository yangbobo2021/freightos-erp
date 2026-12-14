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
FORWARD_FOCUS = {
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


AIR_FOCUS = {"waiting", "rejected", "untimed", "rebooked", "review", "flagged"}


SAILING_FOCUS = {
    "changed",
    "switched",
    "pending",
    "dep_recorded",
    "arr_recorded",
    "dep_missing",
    "arr_missing",
}


def focused_bookings(report, metric):
    if report == "sailings":
        return metric in SAILING_FOCUS
    return (report == "forward" and metric in FORWARD_FOCUS) or (
        report == "air" and metric in AIR_FOCUS
    )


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
        self.keys = set()
        self.positive_rows = 0

    def collect(self, row):
        raw = self.measure.value(row.values)
        if self.report in ("intake", "cases") and self.measure.mode == "sum" and raw:
            self.positive_rows += 1
        if len(self.observed) >= self.limit:
            return
        if raw is None:
            return
        if (
            self.report in ("air", "flights", "ocean", "cases", "intake")
            and self.measure.mode == "distinct"
        ):
            if self.keys.issuperset(raw):
                return
            self.keys.update(raw)
        # Non-flown sectors and connections do not contribute to flown
        # or first-leg quantities. A zero review count still has supporting sectors.
        if (
            self.report == "flights"
            and self.measure.key in ("pieces", "kg", "cbm", "first_kg", "first_pieces", "departed")
            and not raw
        ):
            return
        if focused_bookings(self.report, self.measure.key) and not raw:
            return
        if (
            self.report == "service"
            and self.measure.key
            in ("undelivered", "delivery_review", "reduced", "shortfall", "unquantified")
            and not raw
        ):
            return
        if (
            self.report in ("feecheck", "cases", "intake")
            and self.measure.mode == "sum"
            and not raw
        ):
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
            if self.report == "cases":
                details.extend(
                    [
                        pair(row.dims["state"][1])[int(q.en)],
                        row.dims["owner"][1] or q.t("无负责人", "No owner"),
                    ]
                )
                if row.source["task"]:
                    details.append(row.source["task"])
            if self.report == "sailings":
                details.extend([row.dims[key][1] for key in ("carrier", "vessel", "voyage")])
                if self.measure.key.startswith(("dep_", "arr_")):
                    dep = self.measure.key.startswith("dep_")
                    side = "etd" if dep else "eta"
                    actual = row.source["departure" if dep else "arrival"]
                    details.extend(
                        [
                            q.t("原订 ", "Original ") + str(row.source["original_" + side]),
                            q.t("现计划 ", "Current ") + str(row.source[side]),
                            q.t("实船 ", "Actual ") + str(actual)
                            if actual
                            else q.t("缺回执", "No event"),
                        ]
                    )
            if self.report == "forward":
                details.extend(ocean_details(row, q))
                target = row.source["link"]
            if event:
                details.append(pair(event[1])[int(q.en)])
            if self.report == "service" and self.measure.key in (
                "undelivered",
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
            if self.report == "ocean":
                details.extend(
                    (
                        row.dims["carrier"][1],
                        row.dims["lane"][1],
                        pair(row.dims["kind"][1])[int(q.en)],
                        pair(row.dims["reply"][1])[int(q.en)],
                    )
                )
                for title, amount, _link in row.source["clocks"]:
                    details.append(pair(title)[int(q.en)] + " " + (amount or "—"))
            if self.report in ("air", "flights"):
                details.extend((row.dims["carrier"][1], row.dims["lane"][1]))
                if self.report == "air":
                    for title, amount, _link in row.source.get(self.measure.key, ()):
                        details.append(pair(title)[int(q.en)] + " " + (amount or "—"))
                else:
                    details.append(pair(row.dims["leg"][1])[int(q.en)])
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
            if self.report == "intake":
                initial = pair(row.dims["intake_route"][1])[int(q.en)]
                if row.values["rerouted"]:
                    initial += " → " + pair(row.dims["intake_current"][1])[int(q.en)]
                details.append(initial)
                for key in ("selection", "intake_progress"):
                    details.append(pair(row.dims[key][1])[int(q.en)])
            if row.ref and self.report != "sailings":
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
