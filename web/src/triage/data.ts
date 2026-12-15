// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"

export type Route = "inbox" | "air" | "ocean" | "remit" | "payable" | "pod"
export type Section = {
  kind: "subject" | "body" | "document"
  filename: string
  text: string
  part: number | null
  checksum: string | null
}
export type Citation = { kind: string; section: number; line: number; quote: string }
export type Option = { route: Route; explicit: boolean; similar: boolean; marks: Citation[] }
export type Reading = {
  filename: string
  eml: boolean
  size: number
  checksum: string
  stamp: string
  version: string
  sections: Section[]
  suggested: Route | null
  choices: Option[]
  warnings: string[]
}

export const routes = (t: T): Record<Route, [string, string]> => ({
  inbox: [
    t("客户委托", "Customer enquiry"),
    t(
      "保存原文和附件，继续核对委托与报价条件。",
      "Keep the source and check the enquiry before quoting.",
    ),
  ],
  air: [
    t("空运承运通知", "Air notice"),
    t("核对运单与航班。确认前不改运输记录。", "Check waybills and flights before applying any changes."),
  ],
  ocean: [
    t("水运承运通知", "Ocean notice"),
    t("核对船期、提单与实际到离港回执。", "Review the sailing, B/L and actual port calls."),
  ],
  pod: [
    t("承运签收回单", "Proof of delivery"),
    t(
      "匹配委托和凭单，核对实收件数及交接时间。",
      "Match orders and receipts. Verify the quantity and actual handover time.",
    ),
  ],
  remit: [
    t("客户报付", "Payment advice"),
    t(
      "核对汇款参考和账单分配，到账需另凭银行记录确认。",
      "Check the payment reference and split. Bank confirmation is separate.",
    ),
  ],
  payable: [
    t("供应商凭据", "Supplier document"),
    t("逐项对照应付费用，核实后再制单。", "Match payable charges before creating a bill."),
  ],
})
export const warningText = (t: T): Record<string, string> => ({
  qualifier: t(
    "发现否定、样例或待核实的表述。请确认实际用途。",
    "Possible negation, sample or unconfirmed information. Verify the intended use.",
  ),
  unclear: t(
    "用途依据不足，请选择办理方式并说明依据。",
    "No clear match. Choose a workflow and explain your decision.",
  ),
  conflict: t(
    "同一份资料有多种用途，请核对本次要办的业务。",
    "Several workflows match. Choose which one to handle now.",
  ),
  role: t(
    "部分线索涉及其他岗位。请联系相应同事核实。",
    "Some evidence points to a different role. Check with that team.",
  ),
  unread: t(
    "有部分内容未读到文字，请检查原件。",
    "Some sections have no readable text. Check the original.",
  ),
  pages: t(
    "表格或 PDF 仅供初步核对，请查看完整原件。",
    "Check the full spreadsheet or PDF alongside this preview.",
  ),
  long: t("过长的行未参与判断。", "Long lines were excluded from classification."),
  quoted: t("已跳过识别出的历史引文。", "Recognized quoted replies were excluded."),
  limit: t(
    "读取内容已达上限，请核对原文末尾。",
    "Reading limit reached. Check the end of the original.",
  ),
})
export const evidence = (t: T): Record<string, string> => ({
  ask: t("询价或委托", "Request"),
  shipment: t("货运资料", "Cargo"),
  air: t("航空信息", "Air service"),
  ocean: t("水运信息", "Vessel"),
  changed: t("变更说明", "Change"),
  actual: t("实船动态", "Actual call"),
  receipt: t("签收凭单", "Delivery receipt"),
  signed: t("实收记录", "Handover record"),
  tracking: t("委托或跟踪号", "Order or tracking"),
  paid: t("已付款说明", "Payment statement"),
  payment: t("付款信息", "Payment details"),
  invoice: t("账单引用", "Bill reference"),
  supplier: t("供应商信息", "Supplier"),
  due: t("请款或到期日", "Payment terms"),
  amount: t("币种或金额", "Amount"),
  qualifier: t("需核实的表述", "Check wording"),
})

export function sectionName(t: T, s: Section) {
  if (s.kind === "subject") return t("邮件主题", "Subject")
  if (s.kind === "body") return t("正文", "Body")
  return (s.part != null ? t("附件 ", "Attachment ") + s.part + " · " : "") + s.filename
}
export const target = (which: Route) =>
  which === "inbox"
    ? "inbox"
    : which === "payable"
      ? "payables"
      : which === "remit"
        ? "receipts/extract"
        : "carrier-notices"

export function payload(
  file: File | undefined,
  body: string,
  values: Record<string, string> = {},
  payable = false,
) {
  if (!file) return { ...values, [payable ? "text" : "body"]: body }
  const form = new FormData()
  form.append("file", file)
  for (const [key, value] of Object.entries(values)) form.append(key, value)
  return form
}
