// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { type T } from "../labels"
import { Flag } from "../ui"
import { amount } from "../billing/data"
import type { MailMark, MailPlan, PayInfo } from "./data"

export function names(t: T): Record<keyof PayInfo, string> {
  return {
    sender: t("付款人", "Payer"),
    reference: t("付款参考", "Payment reference"),
    paid_on: t("客户付款日", "Payment date"),
    currency: t("币种", "Currency"),
    amount: t("报付总额", "Reported amount"),
    customer: t("客户编号", "Customer code"),
    items: t("账单分配", "Bill allocations"),
  }
}

export function Warnings({ codes }: { codes: string[] }) {
  const { t } = useLang()
  if (!codes.length) return null
  const meaning: Record<string, string> = {
    quoted: t("已跳过引用的旧邮件", "Quoted replies skipped"),
    invalid: t("金额或币种格式待核实", "Check the currency and amount format"),
    pages: t(
      "核对全部页面或工作表，所读范围可能有限",
      "Verify every page or sheet. Extraction may be partial",
    ),
    uncertain: t("含待确认或扣费等表述", "Check conditional wording or fee deductions"),
    date: t("付款日期不明确", "Payment date is ambiguous"),
    conflict: t("有不同读数，未自动选择", "Multiple readings. Select the correct values"),
    total: t("分配合计与总额不符", "Allocations differ from the total"),
    unread: t(
      "材料未读出文字，请核对原件",
      "No readable text in part of the source. Check the original",
    ),
    unread_line: t("部分分配行未能读取", "Some allocation lines could not be read"),
    long: t("已跳过过长的行", "Long lines skipped"),
    limit: t("文字可能不完整", "Text may be incomplete"),
    duplicate: t("同一账单多次出现", "Repeated invoice references"),
    missing: t("缺少明确的付款字段或分配明细", "Missing payment or allocation details"),
  }
  return (
    <div className="rm-warnings">
      {codes.map((k) => (
        <span key={k}>{meaning[k] || k}</span>
      ))}
    </div>
  )
}

export function sectionName(t: T, label: string) {
  if (label === "subject") return t("邮件主题", "Subject")
  if (label === "body") return t("正文", "Message")
  return label
}
export function Marks({ marks, sections }: { marks: MailMark[]; sections: string[] }) {
  const { t } = useLang()
  const labels = names(t)
  if (!marks.length) return null
  return (
    <details className="rm-marks">
      <summary>
        {t("查看原文依据", "Source readings")} · {marks.length}
      </summary>
      <div className="rm-scroll">
        {marks.map((x, i) => (
          <div key={i}>
            <small>
              {sectionName(t, sections[x.section])} · {t("行 ", "Line ")}
              {x.line}　{labels[x.key]}
            </small>
            <p>{x.quote}</p>
          </div>
        ))}
      </div>
    </details>
  )
}

export function Chosen({ plan: p }: { plan: MailPlan }) {
  const { t } = useLang()
  const labels = names(t)
  return (
    <>
      {!!p.changes.length && (
        <div>
          {t("经办人修订", "Adjusted by reviewer")} · {p.changes.map((k) => labels[k]).join(" / ")}
        </div>
      )}
      <div>
        {t("核对依据", "Review evidence")} · {p.evidence}
      </div>
    </>
  )
}

export function CaptureRecord({ plan: p }: { plan: MailPlan }) {
  const { t } = useLang()
  return (
    <div className="rm-capture">
      <small>
        {t(
          "本机构登记，资料和备注仅供内部核验。",
          "Recorded by this office. Source and notes are internal.",
        )}
      </small>
      <Chosen plan={p} />
      <Warnings codes={p.warnings} />
      <Marks sections={p.sections} marks={p.marks} />
      {p.items.map((row) => (
        <div key={row.bill} className="rm-jobs">
          <Link className="link" to={"/bills/" + row.bill}>
            {row.reference}
          </Link>{" "}
          ·
          {row.jobs.map((j) => (
            <Link className="link" key={j.id} to={"/shipments/" + j.id}>
              {j.number}
            </Link>
          ))}
        </div>
      ))}
    </div>
  )
}

export function Proposal({ plan: p }: { plan: MailPlan }) {
  const { t } = useLang()
  const info = p.adopted
  return (
    <div className="rm-proposal">
      <div className="rm-counterparty">
        <span>
          <b>{p.customer.name}</b> · {p.customer.number}
        </span>
        <strong>{amount(info.amount, info.currency)}</strong>
      </div>
      <div>
        {info.sender} · {info.paid_on} · {info.reference}
      </div>
      <Chosen plan={p} />
      {!!info.note && <div>{info.note}</div>}
      <Warnings codes={p.warnings} />
      <Marks sections={p.sections} marks={p.marks} />
      {p.items.map((row) => (
        <div key={row.bill} className="rm-summary">
          <div>
            <b>{row.reference}</b> {row.number !== row.reference && <small>· {row.number}</small>}
            <small>{row.jobs.map((j) => j.number).join(" / ")}</small>
            <small>
              {t("开立", "Issued")} {row.issue_on} · {t("到期", "Due")} {row.due_on}
            </small>
          </div>
          <div className="rm-amounts">
            <div>
              <small>{t("更正后金额", "Current total")}</small>
              {amount(row.current, info.currency)}
            </div>
            <div>
              <small>{t("未核余额", "Open")}</small>
              {amount(row.balance, info.currency)}
            </div>
            <div>
              <small>{t("指定金额", "Allocated")}</small>
              <b>{amount(row.amount, info.currency)}</b>
            </div>
          </div>
        </div>
      ))}
      {!!p.matches.length && (
        <Flag>
          {p.matches.some((r) => r.can_link)
            ? t(
                "已有分配相符的收款，登记后请优先核对原流水。",
                "Matching allocations found. Check the existing receipt before posting.",
              )
            : t(
                "有相近的收款，请核实是否为同一笔。",
                "Check similar payments for a possible duplicate.",
              )}
          {p.matches.map((r) => (
            <div key={r.id}>
              {r.number} · {r.reference} · {r.paid_on} · {amount(r.amount, info.currency)}
            </div>
          ))}
        </Flag>
      )}
    </div>
  )
}
