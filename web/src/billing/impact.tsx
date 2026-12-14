// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowRight, ChevronDown, RefreshCw, Sparkles } from "lucide-react"
import { Link } from "react-router-dom"
import { useApp, useLang } from "../api"
import { money, timestamp } from "../labels"
import "./impact.css"

type Amounts = {
  estimate: string
  original_gross: string
  credit: string
  gross: string
  tax: string
  net: string
  gross_delta: string
  net_delta: string
  impact: string
}
type Values = Amounts & { revenue: string; cost: string; baseline: string; after: string }
type Entry = Amounts & {
  charge: number
  number: string
  item: string
  accrued: string | null
  sources: number[]
}
type Job = Values & {
  id: number
  number: string
  customer: string
  house: string
  master: string
  other_currencies: string[]
  turns_negative: boolean
  report: string
  lines: Entry[]
}
export type Impact = {
  version: number
  number: string
  proof: string
  posted: boolean
  pending_credit: boolean
  as_of: string
  direction: "AP" | "AR"
  currency: string
  declines: number
  turns_negative: number
  other_currencies: string[]
  source: number | null
  totals: Values
  jobs: Job[]
  original: null | { at: string; confirmed: boolean; totals: Values; jobs: Job[] }
}

function Delta({ value, code }: { value: string; code: string }) {
  const color = Number(value) < 0 ? "ip-negative" : Number(value) > 0 ? "ip-positive" : ""
  return (
    <strong className={"ip-delta " + color}>
      {Number(value) > 0 ? "+" : ""}
      {money(value, code)}
    </strong>
  )
}

function Move({ value, code }: { value: Values; code: string }) {
  const { t } = useLang()
  return (
    <span className="ip-move">
      <span>{money(value.baseline, code)}</span>
      <ArrowRight size={14} aria-label={t("变为", "to")} />
      <b>{money(value.after, code)}</b>
    </span>
  )
}

function JobTrail({ job: j, data: d }: { job: Job; data: Impact }) {
  const { t } = useLang()
  const f = (v: string) => money(v, d.currency)
  const previous = d.original?.jobs.find((x) => x.id === j.id)
  return (
    <details className="ip-job">
      <summary>
        <div className="ip-id">
          <b>{j.number}</b>
          {j.turns_negative && <span className="ip-loss">{t("转负", "Turns negative")}</span>}
          <small>{[j.customer, j.house].filter(Boolean).join(" · ")}</small>
          {j.other_currencies.length > 0 && (
            <small>
              {t("另计", "Separate")} · {j.other_currencies.join(", ")}
            </small>
          )}
        </div>
        <Move value={j} code={d.currency} />
        <Delta value={j.impact} code={d.currency} />
        <ChevronDown size={15} aria-hidden />
      </summary>
      <div className="ip-trail">
        <div className="ip-breakdown">
          <span>
            {t("收入", "Revenue")} {f(j.revenue)} − {t("成本", "Cost")} {f(j.cost)} = <b>{f(j.after)}</b>
          </span>
          <Link className="link" to={"/shipments/" + j.id + "?tab=charges"}>
            {t("单票费用", "Job charges")} ↗
          </Link>
          {j.report ? (
            <Link className="link" to={j.report}>
              {d.posted
                ? t("当前经营分析", "Live analysis")
                : t("当前报表仍按预估", "Live report uses estimates")}{" "}
              ↗
            </Link>
          ) : (
            <span>{t("当前已无该原币有效费用", "No active charges left in this currency")}</span>
          )}
        </div>
        {j.lines.map((x) => (
          <div className="ip-entry" key={x.charge}>
            <div>
              <Link className="link" to={"/charges/" + x.charge}>
                {x.number}
              </Link>{" "}
              · {x.item}
              {x.sources.length > 0 && d.source && (
                <Link className="link ip-row" to={"/payables/" + d.source}>
                  {t("原件行", "Source lines")} {x.sources.join(", ")} ↗
                </Link>
              )}
              {x.accrued && (
                <small>
                  {t("预估已含预提", "Estimate includes accrual")} · {x.accrued}
                </small>
              )}
              {Number(x.credit) > 0 && (
                <small>
                  {t("原额", "Original")} {f(x.original_gross)} − {t("更正", "Credit")} {f(x.credit)} ={" "}
                  {f(x.gross)}
                </small>
              )}
              <small>
                {t("预估", "Estimate")} {f(x.estimate)} · {t("含税", "Gross")} {f(x.gross)} −{" "}
                {t("税额", "Tax")} {f(x.tax)} = {t("未税", "Net")} {f(x.net)}
              </small>
            </div>
            <Delta value={x.impact} code={d.currency} />
          </div>
        ))}
        {previous && (
          <div className="ip-then">
            {t("入账时测算", "At posting")} <Move value={previous} code={d.currency} />{" "}
            <Delta value={previous.impact} code={d.currency} />
          </div>
        )}
      </div>
    </details>
  )
}

function Scope({ data: d }: { data: Impact }) {
  const { t } = useLang()
  return (
    <div className="ip-note">
      {d.other_currencies.length > 0 && (
        <p>
          {t("仅显示", "Only")} {d.currency} · {t("未折算", "Excludes")} {d.other_currencies.join(", ")}
        </p>
      )}
      {d.pending_credit && <p>{t("待审更正尚未计入。", "Pending credits are excluded.")}</p>}
      {t(
        "仅将本单预估替换为未税额，其余费用按当前值。含未开账预估，剔除代收代付。",
        "Only this bill’s estimates change to net amounts. Other charges stay at current values, including unbilled estimates and excluding pass-throughs.",
      )}
    </div>
  )
}

export function ApprovalImpact({ data: d }: { data: Impact }) {
  const { t } = useLang()
  return (
    <div className="ip-vote">
      <span>
        {t("预计业务毛利", "Projected gross profit")} · {d.currency}
      </span>
      <div>
        <Move value={d.totals} code={d.currency} />
        <Delta value={d.totals.impact} code={d.currency} />
      </div>
      {!!d.declines && (
        <p>
          {d.declines} {t("票下降，降幅最大", "down, largest drop")} · {d.jobs[0].number}{" "}
          <Delta value={d.jobs[0].impact} code={d.currency} />
        </p>
      )}
      {!!d.turns_negative && (
        <p className="ip-negative">
          {d.turns_negative} {t("票预计毛利转负", "job(s) turn negative")}
        </p>
      )}
      <Scope data={d} />
    </div>
  )
}

export function MarginImpact({
  data: d,
  reload,
  busy,
}: {
  data: Impact
  reload: () => void
  busy: boolean
}) {
  const { t } = useLang()
  const { ask } = useApp()
  const c = d.currency
  const v = d.totals
  return (
    <section className="card ip-card">
      <div className="ip-head">
        <h2>{t("账单对毛利的影响", "Bill impact on gross profit")}</h2>
        <span className={"ip-scope" + (d.posted ? " posted" : "")}>
          {d.posted ? t("已入账", "Posted") : t("入账前测算", "Before posting")} · {c}
        </span>
        <div className="ip-tools">
          <button
            type="button"
            onClick={reload}
            disabled={busy}
            title={timestamp(d.as_of)}
            aria-label={t("重新核算毛利", "Recalculate gross profit")}
          >
            <RefreshCw size={14} className={busy ? "spin" : ""} />
          </button>
          <button
            type="button"
            className="link"
            onClick={() =>
              ask({
                runLocally: true,
                question:
                  d.number + " " + t("对毛利有什么影响？", "What is the impact on gross profit?"),
              })
            }
          >
            <Sparkles size={14} />
            {t("解释变化", "Explain changes")}
          </button>
        </div>
      </div>
      <div className="ip-metrics">
        <div>
          <span>{t("预计业务毛利", "Projected gross profit")}</span>
          <div className="ip-main">
            <Move value={v} code={c} />
            <Delta value={v.impact} code={c} />
          </div>
        </div>
        <div>
          <span>{t("含税额与预估之差", "Gross vs estimate")}</span>
          <b>{money(v.gross_delta, c)}</b>
        </div>
        <div>
          <span>
            {d.direction === "AP"
              ? t("未税成本与预估之差", "Net cost vs estimate")
              : t("未税收入与预估之差", "Net revenue vs estimate")}
          </span>
          <b>{money(v.net_delta, c)}</b>
        </div>
      </div>
      <details className="ip-list">
        <summary>
          <ChevronDown size={16} aria-hidden />
          <b>
            {t("逐票核对", "Review by job")} · {d.jobs.length}
          </b>
          {d.declines > 0 && (
            <span>
              {d.declines} {t("票下降", "down")} · {t("降幅最大", "Largest drop")} {d.jobs[0].number}{" "}
              <Delta value={d.jobs[0].impact} code={c} />
            </span>
          )}
          {d.turns_negative > 0 && (
            <span className="ip-loss">
              {d.turns_negative} {t("票转负", "turn negative")}
            </span>
          )}
        </summary>
        <div className="ip-inside">
          <div className="ip-breakdown">
            <span>
              {t("预估", "Estimate")} {money(v.estimate, c)}
            </span>
            {Number(v.credit) > 0 && (
              <span>
                {t("原额", "Original")} {money(v.original_gross, c)} − {t("更正", "Credit")}{" "}
                {money(v.credit, c)}
              </span>
            )}
            <span>
              {t("含税", "Gross")} {money(v.gross, c)} − {t("税额", "Tax")} {money(v.tax, c)} ={" "}
              {t("未税", "Net")} {money(v.net, c)}
            </span>
          </div>
          {d.jobs.map((j) => (
            <JobTrail job={j} data={d} key={j.id} />
          ))}
          {d.posted && (
            <div className="ip-then">
              {d.original ? (
                <>
                  {timestamp(d.original.at)} ·{" "}
                  {d.original.confirmed
                    ? t("复核确认的测算", "Reviewed at posting")
                    : t("入账时系统测算", "Calculated at posting")}
                  <Move value={d.original.totals} code={c} />
                  <Delta value={d.original.totals.impact} code={c} />
                </>
              ) : (
                t("未留存入账时测算。", "No posting comparison on file.")
              )}
            </div>
          )}
        </div>
      </details>
      <Scope data={d} />
    </section>
  )
}
