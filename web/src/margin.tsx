// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, ChevronRight, ListFilter } from "lucide-react"
import { Link } from "react-router-dom"
import type { ReactNode } from "react"
import { useLang } from "./api"
import { money, states } from "./labels"
import "./margin.css"

type Value = string | null
type Receipt = { id: number; number: string }
type Effects = Record<"basis" | "issue" | "revision" | "tax", Value>
type Fee = Receipt & {
  amount: string
  tax: string
  net: string
  state: string
  party: string
  bill:
    | (Receipt & { revision: number; sequence: number; estimate: string; amount: string; tax: string })
    | null
}
type Group = {
  side: "AR" | "AP"
  item: string
  quoted: Value
  net: string
  change: Value
  contribution: string
  impact: Effects
  offer: { sequence: number; amount: string }[]
  fees: Fee[]
}
export type Explanation = {
  quoted: boolean
  lower: boolean
  loss: boolean
  baseline: string
  impact: Effects
  groups: Group[]
}
export type Margin = {
  currency: string
  quote: Receipt | null
  quoted: Value
  profit: string
  difference: Value
  report: string
  explanation: Explanation
}
const effects = {
  basis: ["计费基数差", "Basis vs quote"],
  issue: ["开立差额", "At billing"],
  revision: ["后续更正", "Corrections"],
  tax: ["税额影响", "Tax effect"],
} satisfies Record<keyof Effects, [string, string]>
const keys = Object.keys(effects) as (keyof Effects)[]
function signed(n: Value, code: string) {
  if (n == null) return "—"
  return (Number(n) > 0 ? "+" : "") + money(n, code)
}
function tone(n: Value) {
  return Number(n) < 0 ? "negative" : Number(n) > 0 ? "accent" : ""
}
function Drivers({ impact, code, small = false }: { impact: Effects; code: string; small?: boolean }) {
  const { t } = useLang()
  const available = keys.filter((k) => impact[k] != null && (!small || Number(impact[k]) !== 0))
  if (!available.length) return null
  const maximum = Math.max(...available.map((k) => Math.abs(Number(impact[k])))) || 1
  return (
    <dl className={small ? "mr-effects mr-compact" : "mr-effects"}>
      {available.map((k) => {
        const n = impact[k]
        const percentage = (50 * Math.abs(Number(n))) / maximum
        return (
          <div key={k}>
            <dt>{t(...effects[k])}</dt>
            <dd className={tone(n)}>{signed(n, code)}</dd>
            {!small && (
              <span aria-hidden="true" className="mr-track">
                <i
                  style={{
                    width: percentage + "%",
                    left: (Number(n) < 0 ? 50 - percentage : 50) + "%",
                    background: Number(n) < 0 ? "var(--red)" : "var(--teal)",
                  }}
                />
              </span>
            )}
          </div>
        )
      })}
    </dl>
  )
}
function Source({ f, code }: { f: Fee; code: string }) {
  const { t } = useLang(),
    b = f.bill
  return (
    <li>
      <div>
        <Link to={"/charges/" + f.id} className="link">
          {f.number}
          <ArrowUpRight size={13} />
        </Link>
        <span>
          {f.party} · {t(...states[f.state])}
        </span>
        {b ? (
          <Link className="link" to={"/bills/" + b.id}>
            {b.number} · {t("第 " + b.revision + " 版", "Rev " + b.revision)} · #{b.sequence}
            <ArrowUpRight size={13} />
          </Link>
        ) : (
          <span>{t("按当前费用计入基数", "Current amount used as basis")}</span>
        )}
      </div>
      <div className="mr-equation">
        {b && (
          <span>
            {t("开立前", "Before billing")} {money(b.estimate, code)} · {t("开立", "Billed")}{" "}
            {money(b.amount, code)}
          </span>
        )}
        <span>
          {t("现额", "Current")} {money(f.amount, code)} − {t("税额", "Tax")} {money(f.tax, code)} ={" "}
          <b>{money(f.net, code)}</b>
        </span>
      </div>
    </li>
  )
}
function Lines({ g, code, quote }: { g: Group; code: string; quote: Receipt | null }) {
  const { t } = useLang()
  const v = g.change ?? g.contribution
  return (
    <details className="mr-line">
      <summary>
        <span className="mr-item">
          <ChevronRight size={15} />
          <small>{g.side === "AR" ? t("应收", "AR") : t("应付", "AP")}</small>
          {g.item}
        </span>
        {g.quoted !== null && <span>{money(g.quoted, code)}</span>}
        <span>{money(g.net, code)}</span>
        <b className={tone(v)}>{signed(v, code)}</b>
      </summary>
      <div className="mr-detail">
        <Drivers impact={g.impact} code={code} small />
        <ul>
          {quote &&
            g.offer.map((o) => (
              <li key={o.sequence}>
                <div>
                  <Link to={"/quotes/" + quote.id} className="link">
                    {quote.number} · #{o.sequence}
                    <ArrowUpRight size={13} />
                  </Link>
                  <span>{t("成交报价", "Accepted quote")}</span>
                </div>
                <b>{money(o.amount, code)}</b>
              </li>
            ))}
          {g.fees.map((f) => (
            <Source key={f.id} f={f} code={code} />
          ))}
        </ul>
      </div>
    </details>
  )
}
export function MarginBridge({
  value,
  action,
  snapshot = false,
}: {
  value: Margin
  action?: ReactNode
  snapshot?: boolean
}) {
  const { t } = useLang(),
    { currency: code, explanation: x, quote, difference, profit } = value
  const heading = x.quoted ? t("毛利差异来源", "Profit changes") : t("毛利构成", "Profit breakdown")
  const net = x.quoted ? difference : profit
  const show = x.quoted || keys.some((k) => Number(x.impact[k]) !== 0)
  return (
    <section className="mr-bridge" aria-label={heading}>
      <header>
        <h3>
          <ListFilter size={16} />
          {heading} · {code}
          <strong className={tone(net)}>{signed(net, code)}</strong>
        </h3>
        {action}
      </header>
      {snapshot && (
        <p>
          {t(
            "以下为研判时的凭据。打开原记录可核对最新版本。",
            "Figures saved at review. Open a record to check its latest version.",
          )}
        </p>
      )}
      {show && <Drivers impact={x.impact} code={code} />}
      <p>
        {x.quoted
          ? t(
              "正数增加毛利，负数减少毛利。按收付方向和费用名称汇总，展开可逐笔核对。",
              "Positive amounts add to profit. Expand a group to check individual lines by side and exact name.",
            )
          : t(
              "没有同币种成交报价。下列费用按净额计算对毛利的贡献。",
              "No accepted quote in this currency. Contributions use net amounts.",
            )}
      </p>
      <div className={"mr-table" + (x.quoted ? "" : " mr-actual")}>
        <div className="mr-head" aria-hidden="true">
          <span>{t("费用项目", "Item")}</span>
          {x.quoted && <span>{t("成交报价", "Quoted")}</span>}
          <span>{t("当前净额", "Current net")}</span>
          <span>{x.quoted ? t("毛利变化", "Change") : t("毛利贡献", "Contribution")}</span>
        </div>
        {x.groups.map((g) => (
          <Lines key={g.side + g.item} code={code} quote={quote} g={g} />
        ))}
      </div>
      {x.quoted && (
        <footer>
          <span>
            {t("报价毛利", "Quoted profit")} <b>{money(value.quoted!, code)}</b>
          </span>
          <span>
            {t("预计业务毛利", "Projected profit")} <b>{money(profit, code)}</b>
          </span>
        </footer>
      )}
    </section>
  )
}
