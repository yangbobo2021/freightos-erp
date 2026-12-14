# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A bounded example of observations that are actually used by the requested measure."""

from ..boards.forms import pair


class Sample:
    def __init__(self, measure, limit=6):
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
        if "fee_gap" in row.dims and self.measure.mode == "sum" and not raw:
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
            if event:
                details.append(pair(event[1])[int(q.en)])
            if "fee_gap" in row.dims:
                for key in ("ar_basis", "ap_basis"):
                    details.append(key[:2].upper() + " · " + pair(row.dims[key][1])[int(q.en)])
                if row.values.get("wait_days") is not None:
                    details.append(str(row.values["wait_days"]) + q.t(" 天待核", " days to check"))
            if phase := row.dims.get("billing_phase"):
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
                    to=row.href,
                )
            )
        return result
