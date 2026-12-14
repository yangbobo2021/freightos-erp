// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Summary, Line } from "../../billing/data"
import type { PromiseRecord, Advice } from "../../collections/data"
import type { Choice } from "../../decisions"
import type { Vocabulary } from "../../movement"

type Ref = { id: number; number: string }
export type LedgerView = {
  bill: Pick<
    Summary,
    | "id"
    | "number"
    | "reference"
    | "currency"
    | "party"
    | "direction"
    | "state"
    | "balance"
    | "estimate"
    | "current"
    | "tax"
    | "credit"
    | "amount"
    | "variance"
    | "jobs"
    | "items"
    | "paid"
    | "due_on"
    | "issue_on"
  >
  account: null | {
    balance: string
    collectible: string
    held: string
    current: string
    overdue: string
    owner: number | null
    owner_name: string
    follow_on: string | null
    advice: Advice
    promise: PromiseRecord | null
    to: string
    draft: Record<"zh" | "en", string> | null
  }
  history: {
    count: number
    minimum: number
    window: number
    limit: number
    scanned: number
    kind: string
    metric: string | null
    current: string | null
    on_time: number | null
    examples: (Ref & { value: boolean | string; due: string })[]
  }
  allocation: null | {
    amount: string
    items: { number: string; charge: number; amount: string; shipment: string; item: string }[]
  }
  lines: (Omit<Line, "reason" | "note" | "shipment" | "payments"> & { job: string; job_id: number })[]
  reports: (Ref & { amount: string; bill: string; paid_on: string; reference: string })[]
  reserved: (Ref & { amount: string; charge: string; state: string })[]
  advances: (Ref & { remaining: string; shipment: string; pending_refund: boolean })[]
  statements: Ref[]
  gateway?: {
    number: string
    to: string
    adjustment: boolean
    ar: string
    ap: string
    pending: { number: string; side: "AR" | "AP"; amount: string } | null
    lines: {
      number: string
      side: "AR" | "AP"
      open: string
      held: boolean
      to: string
      change: boolean
      due: string
    }[]
  }
  document: number | null
  block: string
  actions: (Choice & { title: [string, string]; due_on: string; code: string })[]
}
export type Settlement = Ref & {
  direction: string
  state: string
  currency: string
  original: string
  paid: string
  balance: string
  credit: string
  settled: boolean
  output?: Ref & {
    to: string
    state: string
    amount?: string
    planned_on?: string
    due?: string
    owner?: string
    active?: boolean
  }
  promise?: PromiseRecord | null
  account?: string
  collectible?: string
}

export const explanations: Vocabulary = {
  draft: ["核对原始凭据，完成账单送审。", "Check sources and submit the bill for review."],
  review: ["账单待独立复核，尚未入账。", "Awaiting independent review. No posting yet."],
  returned: ["查看退回原因后修订草稿。", "Review the return reason before editing."],
  cancelled: ["账单已撤销。", "This bill was cancelled."],
  void: ["已冲销，请核对原始更正记录。", "Reversed. See the original correction."],
  adjusting: [
    "更正待审，先确认调整后的余额。",
    "A credit is pending. Verify the adjusted balance first.",
  ],
  held: ["账单有异议，先核实凭据和处理期限。", "Resolve the dispute before settlement."],
  reported: [
    "客户已报付，先核实银行流水和账单分配。",
    "A client reported a payment. Check bank proof and allocation before following up.",
  ],
  statement: [
    "客户对账有差异，请先核实相关期间。",
    "Review the disputed statement period before following up.",
  ],
  reserved: [
    "已有付款申请占用费用，请从原申请核对。",
    "Charges are reserved. Check the existing payment request.",
  ],
  advance: [
    "同一单票有预款余额，先核实抵扣或退回状态。",
    "Review advances, available offsets and pending refunds on the linked job.",
  ],
  split: [
    "未结项目超过 100 行，请按费用分批办理。",
    "More than 100 open items. Process the charges in batches.",
  ],
  settled: ["本单无未结余额。", "No balance remains on this bill."],
  gateway_review: [
    "该往来方有一笔分润调整待核准。请先核对差额。",
    "This party has a pending hub adjustment. Check the proposed amount first.",
  ],
  gateway_dispute: [
    "同一分润中有异议或冲销待审。请先核对关联账单。",
    "A related bill is disputed or awaiting reversal. Check the allocation first.",
  ],
  gateway_both: [
    "同一分润中既有应收又有应付。请核实双方约定，系统不会自动抵扣。",
    "Both directions have open amounts. Check the agreement. No offset has been applied.",
  ],
  payable: [
    "按本单未核销的费用准备付款申请。",
    "Prepare a request for the remaining charges on this bill.",
  ],
  variance: [
    "实开金额与预估有差额，请逐行核实后申请。",
    "Check differences against the original estimates before requesting payment.",
  ],
  expected: [
    "客户已承诺付款，到期前核对实际收款。",
    "Monitor receipts against the existing commitment.",
  ],
  part: ["只收到部分承诺金额，核对剩余款项。", "Only part of the promised amount was received."],
  missed: ["承诺日已过，到账金额未达到承诺。", "The deadline has passed with a shortfall."],
  reconcile: [
    "账款与承诺有差异，请核实收款及更正。",
    "The account no longer matches the promise. Check receipts and corrections.",
  ],
  inactive: [
    "原责任人的财务权限已变化，需重新分派。",
    "The previous owner is unavailable. Assign another finance colleague.",
  ],
  hold: ["账款暂停核销，先核实异议。", "Review outstanding holds first."],
  aged: ["可催金额逾期已超过 60 天。", "Collectible items are over 60 days past due."],
  due: [
    "核对逾期余额和最近的跟进安排。",
    "Review the overdue balance and the latest scheduled follow-up.",
  ],
  zero: [
    "整户该币种余额为零，可核实是否结束跟进。",
    "No outstanding balance for this currency. Review for closure.",
  ],
  early: ["本单未逾期。", "This bill is not overdue."],
}
