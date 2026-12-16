# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Enquiry phases shared by the live projection, desk and explanations."""

STAGES = {
    "review": "待核对|Verify request",
    "supplement": "补件待核对|Review changes",
    "waiting": "待客户补充|Awaiting details",
    "source": "待询运价|Source rates",
    "buying": "待供应商回价|Awaiting supplier",
    "price": "待报价|Prepare quote",
    "approval": "待审批|In review",
    "revise": "待改报|Reprice",
    "release": "待出具|Ready to issue",
    "feedback": "待客户反馈|Awaiting feedback",
    "accepted": "接受待转单|Ready to convert",
    "declined": "客户拒绝待跟进|Follow up refusal",
    "expired": "报价过期待跟进|Review expired offer",
    "won": "已成交转单|Converted",
    "contract": "协议签约|Contract signed",
    "lost": "已流失|Lost",
    "archived": "已归档|Archived",
}
CLOSED = ("won", "contract", "lost", "archived")
STEPS = {
    "review": "对照原件确认客户、起讫地、货量和时限。|Check the customer, route, cargo and dates.",
    "supplement": "核对客户补件与受影响的旧方案。|Check new evidence and affected offers.",
    "waiting": "跟进缺项，收到回复后重新核对。|Obtain missing details and review the reply.",
    "source": "比选有效运价，或向供应商询价。|Compare tariffs or request supplier prices.",
    "buying": "催收回价，核实成本、时效和有效期。|Follow up on costs, transit and validity.",
    "price": "选择可用方案，复算采购成本与售价。|Select an option and verify costs and selling price.",
    "approval": "核实成本、利润和时效，等待主管审批。|Verify cost, margin and transit for approval.",
    "revise": "核对变更、重新核价并送审。|Check the changes, reprice and seek approval.",
    "release": "核实对客版本并登记出具或发布至门户。|Check the customer copy and issue it.",
    "feedback": "核实客户反馈和下次联系时间。|Check the customer's decision and follow-up.",
    "accepted": "核实接受依据及订舱委托，再确认转单。|Verify acceptance and booking instructions before conversion.",
    "declined": "核实是否需要其他方案，或注明流失原因。|Check alternatives or record the loss.",
    "expired": "核实客户意向后改报或终止。|Confirm intent and reprice or withdraw.",
}

# Follow phase() precedence. These describe a state, not a command to set it.
MEANINGS = {
    "review": "客户需求还没核对完，或尚未关联客户。经办人先确认客户要运什么、从哪里运到哪里，再找运价。|The request still needs human verification or a linked customer. The operator verifies cargo and routing before sourcing rates.",
    "supplement": "客户发来了补充资料，新版本尚未核对。旧版核对结果不能代替本次确认。|The customer supplied new details. The current revision still needs its own review.",
    "waiting": "已向客户追问，仍有问题待答或当前版本正在等补充资料。|A question is unanswered or more details are awaited for this revision.",
    "source": "客户和运输需求已核对，这一版需求还没有可用的供应商回价，也没有待回复的询价。向供应商询价后会进入“待供应商回价”。|The customer and request are verified. There is no usable supplier bid or outstanding request for these requirements. Requesting a rate moves the enquiry to Awaiting supplier.",
    "buying": "已按当前需求向供应商询价，仍在等可用回价。|Rates have been requested for these requirements. A usable supplier bid is still needed.",
    "price": "已核对需求并有可用回价，可以准备对客报价。回价须匹配当前版本，客户须启用，价格在发运时有效，预计到达符合约定期限。|A verified enquiry has a usable supplier bid. It must match the current revision, have an active customer, remain valid at dispatch and meet the delivery deadline.",
    "approval": "当前需求已有有效的报价草稿，等主管审批。只有通过审批后才能正式出具。|A current, unexpired draft needs a lead's approval before issue.",
    "revise": "报价被退回，或客户要求修改且仍需处理。|A quote was rejected or a customer revision is outstanding.",
    "release": "当前版本已有审批通过且仍有效的报价，尚未出具给客户。|An approved, valid quote for this revision has yet to be issued.",
    "feedback": "有效报价已出具，正在等客户决定。有多个方案时应逐份核实反馈。|A valid offer has been issued. Check customer decisions for each alternative.",
    "accepted": "客户已接受有效报价，仍需核实委托并转成单票。此时还不计成交转单。|A valid offer was accepted. Booking instructions and conversion to a shipment are still required for a win.",
    "declined": "客户拒绝了报价，尚未确定继续改报还是结束跟进。|The customer declined the offer. A revised offer or a recorded loss may follow.",
    "expired": "已有报价超过有效期，需要重新核对可用方案。|An offer has passed its validity date. Reassess the available options.",
    "won": "已成交转成单票。同一需求的多版报价只算一次成交。|The sale was converted into a shipment. Revisions of this enquiry count as one win.",
    "contract": "机会已签成协议，单独统计为签约。|The opportunity became a contract, counted separately from shipment conversions.",
    "lost": "这份需求已记录流失结论，计入成交率分母。|A loss has been recorded. It counts in the win-rate denominator.",
    "archived": "来件已归档，退出在办队列。归档本身不计流失。|The message left the active queue. Archiving alone does not count as a loss.",
}


def stage_list():
    zh, en = zip(*(title.split("|") for title in STAGES.values()), strict=True)
    return (
        f"工作台有 {len(STAGES)} 个阶段，由当前业务事实决定。不同询价可以走不同的路径。"
        + "、".join(zh)
        + "。|"
        + f"The desk derives one of {len(STAGES)} stages from current facts. Paths vary by enquiry. "
        + ", ".join(en)
        + "."
    )


WIN_RATE = (
    "按机构收件日期和当前结果统计，一份询价只计一次。成交率 = 成交转单 ÷（成交转单 + 流失）。"
    "在办、签约和归档不计入分母。没有转单或流失时，成交率暂无结果。|"
    "Count each enquiry once by office receipt date and current outcome. Win rate = converted ÷ (converted + lost). "
    "Open enquiries, contracts and archives are excluded. No decided outcomes means no rate."
)
