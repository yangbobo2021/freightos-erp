# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rank forwarding correspondence locally. A reference, filename or similar wording is never sufficient."""

import math
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache

from ..notices.reading import REPLY

VERSION = "intake-4"
ROUTES = ("inbox", "air", "ocean", "remit", "payable", "pod")
# Short, authored phrases. No customer text is used to train this index.
EXAMPLES = {
    "inbox": (
        "能否安排从上海至鹿特丹的整柜运输，请报运费",
        "这批货已经备好，烦请提供空运价格和时效",
        "附件是装箱清单，请协助订舱并确认提货日期",
        "咨询这票门到门运输的费用，货物毛重和箱数如下",
        "Please quote freight and advise transit time for this shipment",
        "Could you arrange collection for our shipment and offer your best rate",
        "We would like to book cargo as per attached packing list",
        "Request for quotation door to door air freight",
    ),
    "air": (
        "航空公司通知航班取消，货物改配次日航班",
        "原航班延误，航空主运单变更后的起降时间如下",
        "航空货运改期通知，原转机安排需要调整",
        "请注意航班推迟起飞，原计划作废",
        "Please note flight delay and revised arrival for air waybill",
        "Carrier flight was cancelled and the booking has been reprotected",
        "Air cargo schedule change notification for flight",
        "Flight rescheduled after offload updated departure",
    ),
    "ocean": (
        "船公司通知跳港，新的船名航次及开航时间如下",
        "船期顺延，截关时间已调整，原订舱不变",
        "请查收海运订舱变更通知，实际开航和到港回执",
        "班轮停航，货物将改装下一航次",
        "Revised sailing schedule for vessel and voyage",
        "Container booking rolled to the next vessel with a new closing time",
        "Notice of blank sailing port omission issued by the shipping line",
        "Actual departure and arrival for ocean bill of lading",
    ),
    "pod": (
        "承运回单，实收件数及签收人，签收时间和凭单号如下",
        "派送签收回单，随附实收凭据",
        "Proof of delivery with tracking number, signed by and pieces received",
        "Attached signed delivery receipt and actual delivery time",
    ),
    "remit": (
        "我司已付款，请查收银行回单和逐张核销明细",
        "附汇款通知，本次转账涉及以下发票",
        "请将这笔来款按所列金额冲抵账单",
        "已安排付款，转账流水和金额如下",
        "Please find attached remittance advice for the following invoices",
        "We have transferred the funds please allocate payment to these invoices",
        "Our bank transfer has been sent see breakdown of amounts paid",
        "Payment confirmation by payer with allocation",
    ),
    "payable": (
        "附上我司开出的运输费用账单，请核对并安排付款",
        "以下为承运服务商应付账单和对应费用明细",
        "供应商账单请于到期日前支付含税金额",
        "贷项通知用于冲减原应付发票",
        "Supplier invoice for freight charges please settle by due date",
        "Please find our invoice for services rendered payment due",
        "Attached is a credit note against the original invoice",
        "Vendor account amount due invoice number and tax total",
    ),
}


def folded(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def grams(text):
    for word in re.findall(r"[a-z]+|[\u3400-\u9fff]+", text):
        if len(word) < 2:
            continue
        if word.isascii():
            yield word
            word = "^" + word + "$"
            n = 3
        else:
            n = 2
        for i in range(len(word) - n + 1):
            yield word[i : i + n]


def weighted(counts, idf):
    vec = {w: (1 + math.log(n)) * idf[w] for w, n in counts.items() if w in idf}
    norm = math.sqrt(sum(v * v for v in vec.values()))
    return {w: v / norm for w, v in vec.items()}


@lru_cache(maxsize=1)
def index():
    documents = [
        (key, Counter(grams(folded(t)))) for key, examples in EXAMPLES.items() for t in examples
    ]
    freq = Counter(w for _, row in documents for w in row)
    idf = {w: 1 + math.log((1 + len(documents)) / (1 + f)) for w, f in freq.items()}
    return idf, [(k, weighted(row, idf)) for k, row in documents]


def similarity(lines):
    idf, vectors = index()
    current = weighted(Counter(g for line in lines for g in grams(line)), idf)
    best = defaultdict(float)
    for route, example in vectors:
        best[route] = max(best[route], sum(v * current.get(w, 0) for w, v in example.items()))
    return best


# Every suggested route must also have explicit evidence matching a supported office procedure.
PATTERNS = {
    "ask": (
        r"询价|订舱委托|运输委托|请求报价|请(?:协助|帮忙|帮我|安排)?(?:报(?:价|运费)|询价|订舱|安排运输)"
        r"|(?:请给|请提供|麻烦|烦请).{0,22}(?:报价|报运费|运价|订舱|安排运输)|求报价"
        r"|\b(?:rfq|booking request|request for (?:a )?(?:quote|quotation)"
        r"|(?:please|kindly) (?:quote(?! (?:the |our |this )?(?:invoice|ref(?:erence)?)\b)"
        r"|(?:book|arrange) (?:the |our |a )?(?:space|cargo|freight|transport|shipment|pickup|collection|trucking|delivery|containers?)"
        r"|provide (?:a )?(?:quote|rate))|(?:can|could) you book (?:space|cargo|a shipment)"
        r"|(?:need|request) (?:a )?(?:freight )?rate for|best (?:freight )?rate|freight quotation)\b"
    ),
    "receipt": r"签收回单|签收凭单|签收凭证|签收证明|签收单号|凭单号|\b(?:proof of delivery|signed delivery receipt|delivery receipt|pod (?:number|ref|no\.?))\b",
    "signed": r"签收(?:人|时间|时刻)|实收件数|已签收|\b(?:signed by|received by|received pieces|pieces received|delivered at|signed at)\b",
    "tracking": r"承运委托号|追踪号|跟踪号|\b(?:carrier order|tracking (?:number|no|ref)|consignment ref)\b",
    "qualifier": (
        r"签收失败|(?:未|没有|尚未|是否)签收|拒收|预计签收|待签收|拒签|短少|残损|"
        r"\b(?:not (?:yet )?(?:signed|delivered)|delivery failed|refused|damaged|estimated delivery)\b|"
        r"模板|示例|样表|样例|待核实|待确认|暂勿|请勿|是否.{0,8}(?:付款|汇款|延误|取消|变更|订舱)"
        r"|(?:尚未|没有|并未|未|无需|不必|未曾|不要|并无).{0,4}(?:延误|变更|改期|调整|取消|付款|汇款|支付|到账|报价|订舱)"
        r"|\b(?:no (?:flight |schedule )?(?:change|delay|cancellation)s?|template|example only|sample (?:invoice|form)"
        r"|(?:not|never|hasn['’]t|isn['’]t|wasn['’]t|don['’]t) (?:yet )?(?:been )?"
        r"(?:paid|received|changed|delayed|cancelled|canceled|quote|book|remit|post|pay)"
        r"|(?:awaiting|pending) confirmation|unconfirmed|not for payment)\b"
    ),
    "shipment": r"装箱单|箱单|件数|件毛体|毛重|备货|出货|起运|目的港|起运港|货物|托运人|空运进口|空运出口|海运出口|海运进口|\b(?:gross weight|cbm|kgs?|cartons?|cargo|pallets?|consignee|shipper|packing list|shipment|cargo ready|pol|pod)\b",
    "air": r"航班|航司|航空公司|航空主运单|主运单号?|分运单号?|空运|\b(?:flight|airline|flt|[mh]?/?awb|air waybill)\b|\b[a-z0-9]{2,3} ?\d{1,5} ?[a-z]{3}[-→/][a-z]{3}\b",
    "ocean": r"船舶|船名|船期|船公司|航次|提单号|订舱号|水运|海运|班轮|开船|截关|\b(?:vessel|sailing|voy(?:age)?|[mh]?b/?l|[mh]/b/l|port omission|shipping line|container)\b",
    "changed": r"延误|延迟|改配|改期|变更|调整|改签|改船|换船|顺延|甩柜|停航|跳港|取消|新(?:的)?(?:航班|船期|船名|航次|截关|eta|etd)|\b(?:delayed?|delays?|amended|update[ds]?|revised|rolled|offload(?:ed)?|rescheduled?|change[d]?|cancelled|canceled|cancellation|blank sailing|new (?:et[ad]|vessel|voyage|flight))\b",
    "actual": r"实际(?:开航|离港|开船|启航|到港|抵港)|\b(?:atd|ata|actual (?:vessel |time of )?(?:departure|arrival|sailing))\b",
    "paid": r"(?:我司|我们)?已(?:经)?(?:支付|汇款|转账|付款)|付款通知|汇款通知|付款凭证|银行回单|本次付款|\b(?:remittance advice|payment advice|payment confirmation|we (?:have )?(?:paid|transferred|remitted)|amount (?:paid|remitted)|funds sent|transfer confirmation)\b",
    "payment": r"(?:付款|支付|汇款|转账)(?:人|方|参考|编号|流水|日期|金额)|\b(?:payer|remitter|paid on|(?:payment|transfer|bank|remittance) (?:id|no|ref(?:erence)?|date))\b",
    "invoice": r"(?:账单|发票)(?:编号|号码|号)?(?:\s|[:=#]|[a-z0-9])|\binv(?:oice)?s?\b|\bbill (?:number|no|ref)\b",
    "supplier": r"供应商|收款单位|贷项通知|应付(?:发票|账单|金额|费用)|向我司支付|\b(?:vendor|supplier|issued by|credit note|accounts payable)\b",
    "due": r"到期日|应付总额|请.{0,8}(?:安排付款|支付|结清)|付款期限|含税(?:金额|总额)|\b(?:due date|amount due|total due|balance due|payment due|please (?:pay|settle)|terms:? net)\b",
    "amount": r"(?:总额|合计|金额|分配明细)|\b(?:amount|total|allocation|balance|currency|ccy)\b|\b[a-z]{3}\s+[\d.,]+\b",
}
RULES = {k: re.compile(v) for k, v in PATTERNS.items()}


def lines_of(sections, warnings):
    for i, part in enumerate(sections):
        quoted = False
        if not part["text"].strip() and part["kind"] not in ("body", "subject"):
            warnings.add("unread")
        for n, original in enumerate(part["text"].splitlines(), 1):
            text = folded(original)
            if not text:
                continue
            if quoted or text.startswith(">") or REPLY.search(text):
                warnings.add("quoted")
                if not text.startswith(">"):
                    quoted = True
                continue
            if len(text) > 1000:
                warnings.add("long")
                continue
            yield text, dict(section=i, line=n, quote=original.strip())


def rank(sections, allowed, warnings):
    signals = {}
    source = []
    for text, where in lines_of(sections, warnings):
        source.append(text)
        for name, pattern in RULES.items():
            if name not in signals and (match := pattern.search(text)):
                quote = where["quote"]
                # Never display normalized spelling as a quotation. Folding can expand
                # characters, so use the full original line if offsets are ambiguous.
                if len(quote) > 260 and len(quote) == len(text):
                    offset = max(0, match.start() - 12)
                    window = quote[offset : offset + 260]
                    if match.group() in folded(window):
                        quote = window
                signals[name] = dict(where, kind=name, quote=quote)

    hints = similarity(source)
    facts = set(signals)
    evidence = {
        "inbox": ("ask", "shipment"),
        "air": ("air", "changed"),
        "ocean": ("ocean", "changed", "actual"),
        "pod": ("receipt", "signed", "tracking"),
        "remit": ("payment", "paid", "invoice", "amount"),
        "payable": ("supplier", "due", "invoice", "amount"),
    }

    def has(*need):
        return set(need) <= facts

    reasons = {
        "inbox": has("ask") or (has("shipment") and hints["inbox"] >= 0.50),
        "air": has("air", "changed"),
        "pod": has("signed") and bool(facts & {"receipt", "tracking"}),
        "ocean": has("ocean") and bool(facts & {"changed", "actual"}),
        "remit": has("payment", "invoice")
        or (has("paid") and bool(facts & {"payment", "invoice", "amount"})),
        "payable": (has("supplier") and bool(facts & {"invoice", "due", "amount"}))
        or has("invoice", "due", "amount"),
    }
    strong = [k for k in ROUTES if reasons[k]]
    withheld = any(k not in allowed for k in strong)
    if withheld:
        warnings.add("role")
    if len(strong) > 1:
        warnings.add("conflict")
    if not strong:
        warnings.add("unclear")
    if "qualifier" in facts:
        warnings.add("qualifier")
    recommendation = (
        strong[0] if len(strong) == 1 and not withheld and "qualifier" not in facts else None
    )

    def relevant(key):
        return [signals[f] for f in (*evidence[key], "qualifier") if f in signals]

    ordered = sorted(
        allowed, key=lambda k: (not reasons[k], -hints[k], -len(relevant(k)), ROUTES.index(k))
    )
    suggestions = []
    for key in ordered:
        found = relevant(key)
        suggestions.append(
            dict(route=key, explicit=reasons[key], similar=hints[key] >= 0.27, marks=found)
        )
    return recommendation, suggestions
