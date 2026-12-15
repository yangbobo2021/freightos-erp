// SPDX-FileCopyrightText: 2026 yangbobo2021
import {
  ArrowUpRight,
  Files,
  CalendarClock,
  ChartNoAxesCombined,
  RefreshCw,
  Sparkles,
} from "lucide-react"
import { Link, useSearchParams } from "react-router-dom"
import { useApp, useLang, useQuery } from "./api"
import { MarginBridge, type Explanation } from "./margin"
import { Prepare } from "./studio"
import { commercial, money, terminalStage, timestamp } from "./labels"
import { Card } from "./panels"
import { EffortEntries } from "./quality/effort"
import { staff } from "./labels"
import type { Job } from "./types"
import { Flag, Load } from "./ui"
import "./jobresults.css"

type Value = string | null
type Metrics = Record<string, Value>
type Period = { start: string; end: string }
type Outstanding = {
  id: number
  number: string
  item: string
  party: string
  due: string
  late: boolean
  held: boolean
  balance: string
  side: "AR" | "AP"
  bill: number | null
}
type Currency = {
  explanation: Explanation | null
  costs: Metrics
  profit: Metrics | null
  actual_reason: [string, string] | null
  bridge: Record<"gross" | "tax" | "passed", string>
  held: Record<"AR" | "AP", string>
  outstanding: Outstanding[]
  open_count: number
  charge_reports: (Period & { to: string })[]
  profit_report: string
}
type Financial = {
  quote?: { id: number; number: string } | null
  currencies: Record<string, Currency>
}
type Results = {
  stage: string
  version: number
  created: string
  as_of: string
  timing: Record<string, Value>
  service: {
    changed: boolean
    no_plan: boolean
    pending_plan: boolean
    missing_dep: boolean
    missing_arr: boolean
    etd_hit: boolean | null
    eta_hit: boolean | null
    dep_delay: number | null
    arr_delay: number | null
    dwell: number | null
    open_dwell: number | null
  }
  period: Period
  reports: { lane: string; customer: string; consol?: string }
  financial?: Financial
}

function Ask({ job, profit = false }: { job: Job; profit?: boolean }) {
  const { ask } = useApp()
  const { t } = useLang()
  const question = profit ? t("核对本票毛利", "Check job profit") : t("核对本票时效", "Check timing")
  return (
    <button
      type="button"
      className="btn ai tiny"
      onClick={() => ask({ shipment: job.id, number: job.number, question, runLocally: true })}
    >
      <Sparkles size={15} />
      {question}
    </button>
  )
}

function Timing({ data, job }: { data: Results; job: Job }) {
  const { t } = useLang()
  const { timing: v, service: s, period, reports } = data
  function status(actual: Value, late: number | null, pending: boolean) {
    return !actual
      ? pending
        ? t("回执待核", "Verify receipt")
        : t("待登记", "Pending")
      : late === null
        ? t("缺原计划", "No initial plan")
        : late === 0
          ? t("准点", "On time")
          : t("晚 " + late + " 天", late === 1 ? "1 day late" : late + " days late")
  }
  const rows = [
    [
      t("启运", "Departure"),
      v.initial_etd,
      v.etd,
      v.departed,
      status(v.departed, s.dep_delay, s.missing_dep),
      s.missing_dep || !!s.dep_delay,
    ],
    [
      t("到达", "Arrival"),
      v.initial_eta,
      v.eta,
      v.arrived,
      status(v.arrived, s.arr_delay, s.missing_arr),
      s.missing_arr || !!s.arr_delay,
    ],
  ] as const
  return (
    <Card
      title={
        <>
          <CalendarClock size={17} />
          {t("运输时效", "Service performance")}
        </>
      }
      actions={<Ask job={job} />}
    >
      <div className="job-result-timing">
        {rows.map(([label, plan, latest, actual, outcome, alert]) => (
          <div key={label}>
            <div className="job-result-top">
              <b>{label}</b>
              <span className={alert ? "negative" : actual ? "accent" : "muted"}>{outcome}</span>
            </div>
            <dl>
              <div>
                <dt>{t("原计划", "Initial")}</dt>
                <dd>{plan || "—"}</dd>
              </div>
              <div>
                <dt>{t("最新计划", "Latest")}</dt>
                <dd>{latest || "—"}</dd>
              </div>
              <div>
                <dt>{t("实际", "Actual")}</dt>
                <dd>{actual || "—"}</dd>
              </div>
            </dl>
          </div>
        ))}
      </div>
      <div className="job-result-context">
        <span>
          {t("签收", "Delivered")} · <b>{v.delivered || "—"}</b>
        </span>
        {s.dwell !== null && (
          <span>
            {t("到达至签收", "Arrival to delivery")} ·{" "}
            <b>
              {s.dwell} {t("天", "days")}
            </b>
          </span>
        )}
        {s.open_dwell !== null && (
          <span>
            {t("到达后待签收", "Awaiting delivery")} ·{" "}
            <b>
              {s.open_dwell} {t("天", "days")}
            </b>
          </span>
        )}
        {s.changed && <span>{t("计划有变动", "Schedule changed")}</span>}
      </div>
      <p className="job-result-note">
        {s.no_plan
          ? t(
              "尚未关联集运，暂不能核对原计划。",
              "No consolidation is linked. Initial timing is unavailable.",
            )
          : s.pending_plan
            ? t(
                "整票计划待确认。请核对已确认的分批舱位。",
                "Full-shipment timing pending. Review confirmed allocations.",
              )
            : t(
                "按机构日期与原计划比较。缺少计划或实际日期时不判定准点。",
                "Compared with the initial plan in office dates. Both planned and actual dates are needed.",
              )}
      </p>
      <div className="job-result-row">
        <small>
          {t("同月建单", "Jobs opened")} · {period.start} – {period.end}
        </small>
        <div className="actions">
          <Link className="link" to={reports.lane}>
            {t("同线路时效", "Lane performance")}
            <ArrowUpRight size={14} />
          </Link>
          <Link className="link" to={reports.customer}>
            {t("同客户货量", "Customer volume")}
            <ArrowUpRight size={14} />
          </Link>
          {reports.consol && (
            <Link className="link" to={reports.consol}>
              {t("同集运货量", "Consolidation volume")}
              <ArrowUpRight size={14} />
            </Link>
          )}
        </div>
      </div>
    </Card>
  )
}

function displayMoney(code: string, value: Value) {
  return value == null ? "—" : money(value, code)
}
function layout(amounts: Value[], code: string) {
  const size = Math.max(...amounts.map((value) => displayMoney(code, value).length))
  return "job-result-amounts" + (size > 14 ? " long" : size > 8 ? " wide" : "")
}

function Profit({ code, unit, quote }: { code: string; unit: Currency; quote: Financial["quote"] }) {
  const { t } = useLang()
  const { bridge: b, profit: p } = unit
  const actual = p?.actual_profit != null
  const pair = [
    [t("成交报价", "Quoted"), "quoted_sell", "quoted_buy", "quoted_profit"],
    [t("已开", "Billed"), "billed_revenue", "billed_cost", "billed_profit"],
    [t("待开", "Unbilled"), "estimated_revenue", "estimated_cost", "estimated_profit"],
    [
      actual ? t("整票实际", "Actual") : t("当前预计", "Projected"),
      "revenue",
      "cost",
      actual ? "actual_profit" : "profit",
    ],
    [t("较报价", "vs quote"), "revenue_delta", "cost_delta", "profit_delta"],
  ]
  const display = (n: Value) => displayMoney(code, n)
  return (
    <div className="job-result-net">
      <div className="job-result-top">
        <strong>
          {t("业务毛利", "Gross profit")} · {code}
        </strong>
        {quote && (
          <Link className="link" to={"/quotes/" + quote.id}>
            {quote.number}
            <ArrowUpRight size={14} />
          </Link>
        )}
      </div>
      {p ? (
        <table
          aria-label={t("毛利核对", "Profit reconciliation")}
          className={layout(Object.values(p), code)}
        >
          <thead>
            <tr>
              <th>{t("口径", "Basis")}</th>
              <th>{t("收入", "Sales")}</th>
              <th>{t("成本", "Cost")}</th>
              <th>{t("毛利", "Profit")}</th>
            </tr>
          </thead>
          <tbody>
            {pair.map(([caption, sale, cost, result]) => (
              <tr key={sale} className={sale === "revenue" ? "job-result-projection" : ""}>
                <th scope="row">{caption}</th>
                {[sale, cost, result].map((key, i) => (
                  <td
                    key={i}
                    data-label={[t("收入", "Sales"), t("成本", "Cost"), t("毛利", "Profit")][i]}
                    className={p[key]?.startsWith("-") ? "negative" : ""}
                  >
                    {display(p[key])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="job-result-note">
          {t(
            "此币种没有成交报价或可计入毛利的项目。",
            "No quote or eligible profit lines in this currency.",
          )}
        </p>
      )}
      <dl className="job-result-reconcile">
        <div>
          <dt>{t("含税收支差额", "Gross AR less AP")}</dt>
          <dd>{display(b.gross)}</dd>
        </div>
        <div>
          <dt>{t("减 · 代收减代付", "Less net pass-throughs")}</dt>
          <dd>{display(b.passed)}</dd>
        </div>
        <div>
          <dt>{t("减 · 业务应收税额与应付税额之差", "Less net business tax")}</dt>
          <dd>{display(b.tax)}</dd>
        </div>
        <div>
          <dt>
            {actual
              ? t("实际业务毛利", "Actual gross profit")
              : t("预计业务毛利", "Projected gross profit")}
          </dt>
          <dd className={p?.profit?.startsWith("-") ? "negative" : "accent"}>
            {p ? display(actual ? p.actual_profit : p.profit) : "—"}
          </dd>
        </div>
      </dl>
      <p className="job-result-note">
        {actual
          ? t(
              "应收和应付均已开齐。实际毛利按未税收入减未税成本计算，剔除代收代付。收付余额另列。",
              "Both AR and AP are fully billed. Actual profit uses net revenue less net cost, excluding pass-throughs. Open balances are shown separately.",
            )
          : t(
              "预计数含未开费用。业务毛利扣除已登记税额，剔除代收代付。",
              "Projected figures include estimates. Profit excludes registered tax and pass-throughs.",
            )}
      </p>
      {!!p && (
        <Link className="link" to={unit.profit_report}>
          {t("核对本票毛利报表", "Verify profit in analytics")}
          <ArrowUpRight size={15} />
        </Link>
      )}
    </div>
  )
}

function Settlements({ unit, code, job }: { unit: Currency; code: string; job: Job }) {
  const { t } = useLang()
  const c = unit.costs
  const pair = [
    [t("待开", "Unbilled"), "estimated"],
    [t("已开立", "Billed"), "billed"],
    [t("已核销", "Applied"), "settled"],
    [t("未结", "Outstanding"), "unpaid"],
    [t("其中逾期", "Overdue"), "overdue"],
    [t("其中暂停", "Held"), "held"],
  ]
  return (
    <div className="job-result-settled">
      <div className="job-result-top">
        <strong>
          {t("含税收付", "Gross balances")} · {code}
        </strong>
        <Link className="link" to={"/bills?shipment=" + job.id}>
          {t("核对账单", "Review bills")}
          <ArrowUpRight size={14} />
        </Link>
      </div>
      <table
        aria-label={t("收付核对", "Payment reconciliation")}
        className={layout([...Object.values(c), ...Object.values(unit.held)], code)}
      >
        <thead>
          <tr>
            <th>{t("状态", "Status")}</th>
            <th>{t("应收", "AR")}</th>
            <th>{t("应付", "AP")}</th>
          </tr>
        </thead>
        <tbody>
          {pair.map(([title, key]) => (
            <tr key={key} className={key === "unpaid" ? "job-result-projection" : ""}>
              <th scope="row">{title}</th>
              {(["AR", "AP"] as const).map((side) => {
                const v = key === "held" ? unit.held[side] : c[key + "_" + side]
                return (
                  <td
                    key={side}
                    data-label={side === "AR" ? t("应收", "AR") : t("应付", "AP")}
                    className={["overdue", "held"].includes(key) && Number(v) > 0 ? "negative" : ""}
                  >
                    {displayMoney(code, v)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <dl className="job-result-reconcile">
        <div>
          <dt>{t("待开应付中已预提", "Accrued within unbilled AP")}</dt>
          <dd>{displayMoney(code, c.accrued)}</dd>
        </div>
        <div>
          <dt>{t("已开应付净成本较预估差额", "Net AP vs retained estimate")}</dt>
          <dd>{unit.profit ? displayMoney(code, unit.profit.ap_delta) : "—"}</dd>
        </div>
      </dl>
      <p className="job-result-note">
        {t(
          "按本票分摊。逾期和暂停可能重叠。预提已含在待开应付中，成本差额只比较留有原预估的业务费用。",
          "This shipment’s share only. Overdue and held balances can overlap. Accruals are part of unbilled AP. Net variance uses business lines with retained estimates.",
        )}
      </p>
      <div className="actions">
        {unit.charge_reports.map((r) => (
          <Link className="link" to={r.to} key={r.start}>
            {t("核对费用报表", "Review charges")}
            {unit.charge_reports.length > 1 ? " · " + r.start.slice(0, 4) : ""}
            <ArrowUpRight size={15} />
          </Link>
        ))}
      </div>
    </div>
  )
}

function Balances({ code, unit }: { code: string; unit: Currency }) {
  const { t } = useLang()
  if (!unit.open_count) return null
  return (
    <div className="job-result-open">
      <div className="job-result-row">
        <b>
          {t("未结费用", "Outstanding charges")} · {unit.open_count}
        </b>
        <Link className="link" to={"?tab=charges&currency=" + encodeURIComponent(code)}>
          {t("查看本币种费用", "Charges in this currency")}
          <ArrowUpRight size={14} />
        </Link>
      </div>
      <p className="job-result-note">
        {t(
          "优先列出暂停的费用，再按到期日排列。每币种最多展示六项。",
          "Held lines first, then by due date. Showing up to six per currency.",
        )}
      </p>
      <ul>
        {unit.outstanding.map((row) => (
          <li key={row.id}>
            <div>
              <Link className="link" to={"/charges/" + row.id}>
                {row.number} · {row.item}
              </Link>
              <small>{row.party}</small>
            </div>
            <div>
              <strong>
                {row.side === "AR" ? t("应收", "AR") : t("应付", "AP")} · {code}{" "}
                {money(row.balance, code)}
              </strong>
              <small className={row.late || row.held ? "negative" : ""}>
                {row.due} · {row.late ? t("逾期", "Late") : t("到期日", "Due")}
                {row.held ? t(" · 暂停", " · Held") : ""}
              </small>
            </div>
            <Link className="link" to={row.bill ? "/bills/" + row.bill : "/charges/" + row.id}>
              {row.bill ? t("整张账单", "Full bill") : t("收付记录", "Payments")}
              <ArrowUpRight size={14} />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Finance({ job, data }: { job: Job; data: Financial }) {
  const { t } = useLang()
  const { workspace } = useApp()
  const [params, setParams] = useSearchParams()
  const codes = Object.keys(data.currencies)
  const current = params.get("currency")
  const code =
    current && codes.includes(current)
      ? current
      : codes.includes(workspace.base_currency)
        ? workspace.base_currency
        : codes[0]
  if (!code)
    return (
      <Card
        title={t("单票收支", "Job earnings")}
        actions={
          <Link className="link" to="?tab=charges">
            {t("查看费用", "Charges")}
            <ArrowUpRight size={14} />
          </Link>
        }
      >
        <p className="job-result-note">
          {t("尚无有效费用或成交报价。", "No active charges or accepted quote.")}
        </p>
      </Card>
    )
  const unit = data.currencies[code]
  const p = unit.profit
  const summary = [
    p?.actual_profit != null
      ? [t("实际业务毛利", "Actual gross profit"), p.actual_profit]
      : [t("预计业务毛利", "Projected profit"), p?.profit],
    p?.actual_margin_pct != null
      ? [t("实际毛利率", "Actual gross margin"), p.actual_margin_pct]
      : [t("预计毛利率", "Projected margin"), p?.margin_pct],
    [t("未结应收", "Open AR"), unit.costs.unpaid_AR],
    [t("未结应付", "Open AP"), unit.costs.unpaid_AP],
  ]
  return (
    <Card
      title={
        <>
          <ChartNoAxesCombined size={17} />
          {t("单票收支", "Job earnings")}
        </>
      }
      actions={<Ask job={job} profit />}
    >
      <div className="job-result-row job-result-currency">
        <label>
          {t("结果币种", "Result currency")}
          <select
            value={code}
            onChange={(e) => setParams({ tab: "results", currency: e.target.value }, { replace: true })}
          >
            {codes.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </label>
        <span>
          {t("按原币分别核对", "Review each original currency separately")}
          {codes.length > 1 && " · " + codes.join(" / ")}
        </span>
      </div>
      {unit.actual_reason && (
        <p className="job-result-note">
          {t("整票实际毛利待核", "Actual job profit unavailable")} · {t(...unit.actual_reason)}
        </p>
      )}
      <dl className="job-result-numbers">
        {summary.map(([label, value], index) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd
              data-wide={value && money(value, code).length > 11 ? "" : undefined}
              className={value?.startsWith("-") ? "negative" : index === 0 ? "accent" : ""}
            >
              {value == null ? "—" : index === 1 ? value + "%" : money(value, code)}
            </dd>
          </div>
        ))}
      </dl>
      <div className="job-result-columns">
        <Profit unit={unit} code={code} quote={data.quote} />
        <Settlements unit={unit} code={code} job={job} />
      </div>
      {unit.explanation && p && (
        <MarginBridge
          key={code}
          value={{
            currency: code,
            quote: data.quote ?? null,
            quoted: p.quoted_profit,
            profit: p.profit!,
            difference: p.profit_delta,
            report: unit.profit_report,
            explanation: unit.explanation,
          }}
          action={
            !terminalStage(job.stage) &&
            (unit.explanation.lower || unit.explanation.loss) && (
              <Prepare input={{ shipment: job.id, profit_currency: code }} />
            )
          }
        />
      )}
      <Balances unit={unit} code={code} />
    </Card>
  )
}

export default function JobResults({ job }: { job: Job }) {
  const { t } = useLang()
  const { workspace, refresh } = useApp()
  const { loading, error, data, retry } = useQuery<Results>("shipments/" + job.id + "/outcome")
  if (!data || loading) return <Load error={error} retry={retry} />
  if (data.version !== job.version || data.stage !== job.stage)
    return (
      <Flag danger>
        {t("单票记录已更新，请先刷新。", "The shipment has changed.")}{" "}
        <button className="plain link" type="button" onClick={refresh}>
          {t("刷新业务", "Refresh shipment")}
        </button>
      </Flag>
    )
  if (data.stage === "cancelled")
    return (
      <Flag>{t("本票已取消，不计入经营统计。", "This cancelled job is excluded from results.")}</Flag>
    )
  return (
    <section className="job-results stack" aria-label={t("单票表现", "Job results")}>
      <div className="job-result-row job-result-meta">
        <span>
          {t("建单", "Opened")} · {data.created}
        </span>
        <div className="actions">
          <span>
            {timestamp(data.as_of)} · {workspace.time_zone}
          </span>
          <Link className="link" to={"?tab=proof"}>
            <Files size={14} />
            {t("回查本票凭据", "Trace shipment evidence")}
          </Link>
          <button className="plain link" type="button" onClick={retry}>
            <RefreshCw size={14} />
            {t("刷新结果", "Refresh results")}
          </button>
        </div>
      </div>
      <Timing data={data} job={job} />
      {(staff.includes(workspace.role) || workspace.role === "auditor") && <EffortEntries job={job} />}
      {data.financial && commercial.includes(workspace.role) && (
        <Finance job={job} data={data.financial} />
      )}
    </section>
  )
}
