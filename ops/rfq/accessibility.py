# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Share the desk's availability tests with every client, including guided navigation."""

from ..application.clarify import REQUIRED

CLOSED = "询价已结束。|The enquiry is closed."
CLIENT = "请先核对有效客户。|Verify an active customer first."
CARGO = "请先核对路线、品名、货类、装载单元及数量。|Verify route, goods, cargo type, packaging and quantity."
WAIT = "等待客户补件，请先核对补件。|The customer needs to supply the missing details."
REVISE = "已有待改报的报价，请从原报价修订。|A revision is pending. Revise the existing offer."
NO_BIDS = "尚未登记供应商询价。|No supplier request has been recorded."
PENDING = "没有等待答复的供应商询价。|There is no pending supplier request."
INELIGIBLE = "当前没有可采用的回价，请核对时效、有效期和需求版本。|Check arrival, validity and requirement version. There is no eligible bid."


def commercial_ready(item):
    return bool(item.reviewed_by_id and item.customer_id and item.customer.active)


def procurement_ready(item):
    return commercial_ready(item) and all(item.fields.get(k) for k in REQUIRED)


def availability(row):
    """These gates display an entry. Posting always rechecks the actual business action."""
    block = ""
    if not row["active"]:
        block = CLOSED
    elif not row["reviewed"] or not row["customer_active"]:
        block = CLIENT
    costs = block
    if not costs and row["stage"] == "waiting":
        costs = WAIT
    if not costs and any(q["revision_needed"] for q in row["offers"]):
        costs = REVISE
    procurement = block or ("" if row["supplier_draft"].get("zh") else CARGO)
    bids = row["bids"]
    reasons = {
        "follow": "" if row["active"] else CLOSED,
        "rates": costs,
        "supplier": procurement,
        "reply": procurement or ("" if any(b["block"] == "pending" for b in bids) else PENDING),
        "compare": "" if bids else NO_BIDS,
        "select": block
        or (
            ""
            if any(
                not b["block"] and not any(x["state"] != "void" for x in b["used"]) for b in bids
            )
            else INELIGIBLE
        ),
    }
    return {k: v.split("|") for k, v in reasons.items() if v}
