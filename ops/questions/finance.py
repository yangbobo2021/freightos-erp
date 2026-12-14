# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Separate effective-date movements, current cohorts and closing balances."""

import re

ACTIVITY = {
    "postings.inflow": r"(?:资金|现金)流入|入账资金|cash inflows?|cash in\b",
    "postings.outflow": r"(?:资金|现金)流出|流出资金|cash outflows?|cash out\b",
    "postings.cash": r"净(?:资金|现金)?流入|现金净流量|净现金流|收付净额|net cash (?:flow|inflow)",
    "postings.advance_AR": r"预收(?:款)?(?:减退回|净额)?|customer (?:deposits?|advances?)(?: less refunds)?",
    "postings.advance_AP": r"预付(?:款)?(?:减退回|净额)?|supplier (?:deposits?|advances?)(?: less refunds)?",
    "postings.cash_AR": r"(?:客户)?净收款|实收(?:款|金额)?|(?:客户)?回款(?:额|金额)?|收款(?:额|金额)|(?:收到|收回|收了)(?:了)?多少钱?|(?:net )?(?:customer )?(?:receipts?|cash received)|how much (?:have |did )?we (?:collected|collect|receive[ds]?)",
    "postings.cash_AP": r"(?:was )?paid to suppliers?|(?:供应商)?净付款|实付(?:款|金额)?|付款(?:额|金额)|付了多少钱?|(?:net )?supplier payments?|cash paid|how much (?:have |did )?we (?:paid|pay)",
    "postings.events": r"凭证数|voucher count",
    "postings.inferred": r"推定日期数|inferred dates count",
    "postings.transfers": r"涉及现金的收付单|收付单数|cash remittances?",
}
COHORT = re.compile(
    r"按费用(?:登记|创建)日|按账单到期日|按到期日|按开账日|by (?:charge (?:entry|creation)|invoice|issue|due) date",
    re.I,
)
COHORT_KEYS = {"billed_AR", "billed_AP", "settled_AR", "settled_AP", "tax_AR", "tax_AP"}
for code, side, english in (
    ("AR", "应收", r"(?:ar|receivables?)"),
    ("AP", "应付", r"(?:ap|payables?)"),
):
    for name, pattern in {
        "billed": rf"(?:已|新)?开(?:账|票|立|了)?(?:的|多少)?{side}|{side}(?:开立原额|(?:已|新)?开(?:账|票|立)(?:额|金额)?)|\b(?:billed|issued) {english}\b|\b{english} (?:billed|issued)\b",
        "reduced": rf"{side}(?:冲减及作废|冲减额|冲减)|\b{english} credits? and voids?",
        "net_billed": rf"{side}(?:开账净变动|净开账)|净开账{side}|\bnet billed {english}\b",
        "tax": rf"{side}(?:的)?(?:单列)?税额(?:变动)?|\b{english} tax\b|tax on {english}\b",
        "applied": rf"{side}(?:核销原额|核销总额)|\bgross (?:applied|settled) {english}\b",
        "reversed": rf"{side}(?:核销|收付)?冲回|冲回(?:的)?{side}|\b{english} reversals?\b",
        "settled": rf"(?:已|净)?核销(?:了)?(?:的|多少)?{side}|{side}(?:已(?:经)?|净)?核销(?:了|额)?|\b(?:net )?(?:settled|applied) {english}\b|\b{english} (?:settled|applied)\b",
        "offset": rf"{side}(?:其中)?预款(?:净)?抵扣|\b{english} (?:advance )?offsets?\b",
        "carried": rf"{side}(?:的)?(?:期初)?(?:转入|迁入)(?:净额|金额)?|(?:期初)?(?:转入|迁入)(?:了)?(?:多少)?(?:的)?{side}|\b{english} (?:net )?(?:carried in|brought forward)\b|\b(?:net )?(?:carried in|brought forward) {english}\b",
        "change": rf"{side}未结变动|\bchange in open {english}\b",
    }.items():
        ACTIVITY[f"postings.{name}_{code}"] = pattern


def period_key(key, text):
    report, metric = key.split(".")
    if report == "postings" and metric in COHORT_KEYS and COHORT.search(text):
        if metric.startswith("tax_"):
            metric = metric[-2:].lower() + "_tax"
        return "costs." + metric
    return key


# These are the ledger's actual aging bands. Never approximate other thresholds.
BANDS = {
    "current": r"未逾期|尚未到期|\bnot (?:yet )?overdue\b",
    "older": r"(?:超过|大于|>|over\s+|more than\s+)\s*90\s*(?:天|days?\b)",
    **{
        name: rf"(?<![\d/-]){start}\s*(?:[-–—~]|至|到|to)\s*{start + 29}\s*(?:天|days?\b)"
        for start, name in ((1, "late30"), (31, "late60"), (61, "late90"))
    },
}
AGING = {"aging": "AR", "payable_age": "AP"}
SHORT = {
    "settled": r"(?:已经|已|净)?核销(?:了|额)?|applied|settled",
    "billed": r"(?:已)?开(?:票|账|立)(?:原额|额)?|billed|issued",
    "reversed": r"核销冲回|冲回|reversals?",
    "balance": r"未结(?:余额)?|余额|未核销|outstanding|balance",
    "overdue": r"逾期(?:额)?|overdue",
}


def take_band(q, text, masked):
    from rest_framework.exceptions import ValidationError

    relevant = q.prior.get("query", {}).get("report") in AGING or re.search(
        r"应收|应付|账龄|逾期|未收|未付|\b(?:ar|ap|receivables?|payables?|overdue|aging)\b",
        masked,
        re.I,
    )
    if not relevant:
        return text, ""
    found = [(k, m) for k, v in BANDS.items() for m in re.finditer(v, masked, re.I)]
    if len(found) > 1:
        raise ValidationError(q.t("请一次选择一个账龄分档。", "Select one aging bucket at a time."))
    if not found:
        return text, ""
    key, match = found[0]
    return text[: match.start()] + " " + text[match.end() :], key


def side(report, metric):
    if report in AGING:
        return AGING[report]
    if report in {"costs", "postings"}:
        if metric in {"ar_tax", "ap_tax"}:
            return metric[:2].upper()
        if metric.endswith(("_AR", "_AP")):
            return metric[-2:]
    return ""


def contextual(q, found, marked, band, old):
    from rest_framework.exceptions import ValidationError

    report, metric = old.get("report"), old.get("metric", "")
    direction = side(report, metric)
    if band:
        if len(found) > 1 or found and found[0].split(".")[0] not in AGING:
            raise ValidationError(
                q.t("请单独查询应收或应付账龄。", "Ask separately about AR or AP aging.")
            )
        if found:
            direction = side(*found[0].split("."))
        if not direction:
            raise ValidationError(
                q.t("请先确认应收或应付方向。", "Specify receivables or payables.")
            )
        return ("aging." if direction == "AR" else "payable_age.") + band
    if not old or found:
        return ""
    if report == "costs" and re.search(
        r"生效日|凭证日期|by (?:effective|voucher) date", marked, re.I
    ):
        if metric in {"ar_tax", "ap_tax"}:
            metric = "tax_" + direction
        if metric in COHORT_KEYS:
            return "postings." + metric
    if report == "postings" and metric in COHORT_KEYS and COHORT.search(marked):
        return period_key("postings." + metric, marked)
    for request, pattern in SHORT.items():
        if re.fullmatch(
            r"\s*(?:(?:那|改查|只看|换成|改看|what about|how about|and)\s*)?(?:"
            + pattern
            + r")(?:的)?(?:呢|多少|怎么样)?[.?!。]?\s*",
            marked,
            re.I,
        ):
            if not direction:
                raise ValidationError(
                    q.t("请先指明应收或应付。", "Specify receivables or payables first.")
                )
            if request in {"balance", "overdue"}:
                return ("aging." if direction == "AR" else "payable_age.") + request
            source = (
                "costs" if report == "costs" and request in {"billed", "settled"} else "postings"
            )
            return source + "." + request + "_" + direction
    return ""
