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
    "postings.cash_AP": r"(?:供应商)?净付款|实付(?:款|金额)?|付款(?:额|金额)|付了多少钱?|(?:net )?supplier payments?|cash paid|how much (?:have |did )?we (?:paid|pay)",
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
