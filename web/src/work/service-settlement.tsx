// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowDownLeft, ArrowUpRight, ChartColumn, Sparkles } from "lucide-react"
import { useApp, useLang } from "../api"
import { money, states } from "../labels"
import "./service-settlement.css"

type Balance = {
  currency: string
  side: "AR" | "AP"
  confirmed: string
  unbilled: string
  billed: string
  tax: string
  variance: string
  settled: string
  open: string
  late: string
  held: string
  void: string
}
type Entry = Balance & {
  number: string
  item: string
  party: string
  to: string
  state: string
  due: string
  invoice: string
  bill: string
  link: string
  bill_state: string
  prior: { number: string; to: string }[]
}
export type Settlement = {
  status: "included" | "fulfilled"
  groups: (Balance & { report?: string })[]
  lines: Entry[]
}
const nonzero = (n: string) => /[1-9]/.test(n)

function Side({ group, lines }: { group: Settlement["groups"][number]; lines: Entry[] }) {
  const { t } = useLang()
  const ar = group.side === "AR"
  const value = (n: string) => money(n, group.currency)
  const changed = nonzero(group.variance)
  const heading = ar ? t("应收", "Receivables") : t("应付", "Payables")
  const caption = ar ? t("待收", "To collect") : t("待付", "To pay")
  return (
    <div className="case-side" data-side={group.side}>
      <div className="cs-amount">
        <span>
          {ar ? <ArrowDownLeft size={15} /> : <ArrowUpRight size={15} />}
          {heading}
        </span>
        <span>
          {caption}
          <b>{value(group.open)}</b>
        </span>
      </div>
      <dl>
        <div>
          <dt>{t("确认版金额", "Confirmed")}</dt>
          <dd>{value(group.confirmed)}</dd>
        </div>
        <div>
          <dt>{t("尚未开账", "Unbilled")}</dt>
          <dd>{value(group.unbilled)}</dd>
        </div>
        <div>
          <dt>{t("已开含税", "Billed gross")}</dt>
          <dd>{value(group.billed)}</dd>
        </div>
        <div>
          <dt>{t("已核销", "Settled")}</dt>
          <dd>{value(group.settled)}</dd>
        </div>
      </dl>
      <div className="cs-extras">
        {nonzero(group.tax) && (
          <span>
            {t("其中税额", "Included tax")} {value(group.tax)}
          </span>
        )}
        {changed && (
          <span>
            {t("较确认版差额", "Gross vs confirmed")} {group.variance.startsWith("-") ? "" : "+"}
            {value(group.variance)}
          </span>
        )}
        {nonzero(group.void) && (
          <span>
            {t("作废原额", "Voided basis")} {value(group.void)}
          </span>
        )}
        {nonzero(group.late) && (
          <b>
            {t("其中逾期", "Overdue")} {value(group.late)}
          </b>
        )}
        {nonzero(group.held) && (
          <b>
            {t("其中暂停", "On hold")} {value(group.held)}
          </b>
        )}
      </div>
      <details>
        <summary>
          {t("费用明细", "Charges")} · {lines.length}
        </summary>
        {lines.map((entry) => {
          const amount =
            entry.state === "estimated"
              ? entry.unbilled
              : entry.state === "void"
                ? entry.void
                : entry.billed
          return (
            <div className="cs-fee" key={entry.number}>
              <span>
                <Link className="link" to={entry.to}>
                  {entry.number} · {entry.item}
                </Link>
                <b>{value(amount)}</b>
              </span>
              <small>{entry.party}</small>
              {entry.prior.length > 0 && (
                <small>
                  {t("重开前", "Reissued from")}{" "}
                  {entry.prior.map((p) => (
                    <Link className="link" key={p.to} to={p.to}>
                      {p.number}{" "}
                    </Link>
                  ))}
                </small>
              )}
              <span>
                {entry.link ? (
                  <Link className="link" to={entry.link}>
                    {entry.bill} · {t("整张账单", "Full bill")}
                  </Link>
                ) : (
                  <span>{entry.invoice}</span>
                )}
                <small>{states[entry.state] ? t(...states[entry.state]) : entry.state}</small>
              </span>
              {entry.due && entry.state !== "void" && (
                <small>
                  {t("到期", "Due")} {entry.due} · {t("已核销", "Settled")} {value(entry.settled)} ·{" "}
                  {caption} {value(entry.open)}
                </small>
              )}
            </div>
          )
        })}
      </details>
      {group.report && (
        <Link className="link cs-report" to={group.report}>
          <ChartColumn size={14} />
          {ar ? t("核对工单应收", "Reconcile AR") : t("核对工单应付", "Reconcile AP")}
        </Link>
      )}
    </div>
  )
}

export function ServiceSettlement({ number, result }: { number: string; result: Settlement }) {
  const { ask } = useApp()
  const { t } = useLang()
  const [selected, choose] = useState("")
  const currencies = Array.from(new Set(result.groups.map((r) => r.currency)))
  const code = currencies.includes(selected) ? selected : currencies[0]
  if (result.status === "included")
    return (
      <p className="case-included">
        {t(
          "本项已包含在原约定内，没有新增收付。",
          "Included in the existing agreement. No new charges.",
        )}
      </p>
    )
  return (
    <section className="case-settlement card" aria-label={t("本工单收付", "Service balances")}>
      <div className="cs-top">
        <h2>{t("本工单收付", "Service balances")}</h2>
        <div>
          {currencies.length > 1 ? (
            <select
              className="field"
              value={code}
              aria-label={t("工单币种", "Service currency")}
              onChange={(e) => choose(e.target.value)}
            >
              {currencies.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          ) : (
            <b>{code}</b>
          )}
          <button
            type="button"
            className="btn ai"
            onClick={() =>
              ask({
                runLocally: true,
                question: t(
                  number + " " + code + " 工单收付",
                  number + " " + code + " service payments",
                ),
              })
            }
          >
            <Sparkles size={15} />
            {t("核对收付", "Review balances")}
          </button>
        </div>
      </div>
      <div className="cs-grid">
        {result.groups
          .filter((g) => g.currency === code)
          .sort((a, b) => (a.side === b.side ? 0 : a.side === "AR" ? -1 : 1))
          .map((g) => (
            <Side
              group={g}
              key={g.side + code}
              lines={result.lines.filter((l) => l.currency === code && l.side === g.side)}
            />
          ))}
      </div>
      <small>
        {t(
          "仅计本工单分摊。待收、待付按已开金额减已核销计算。较确认版差额按已开行对比确认版。",
          "Only this service’s share. Open amounts equal billed gross less settled. Variance compares billed lines with the confirmed plan.",
        )}
      </small>
    </section>
  )
}
