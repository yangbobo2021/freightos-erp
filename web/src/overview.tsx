// SPDX-FileCopyrightText: 2026 yangbobo2021
import { milli, amount } from "./prices"
import { PlanningBox } from "./studio"
import { commercial, sales } from "./labels"
import { lazy, Suspense, useState, useEffect } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import {
  ArrowRight,
  Boxes,
  CalendarDays,
  ChevronRight,
  CircleCheck,
  ClipboardCheck,
  FileWarning,
  Inbox,
  Maximize2,
  Receipt,
  RefreshCw,
  Ship,
  Sparkles,
  Timer,
  Wallet,
  Files,
  type LucideIcon,
} from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "./api"
import { count, day, decisionPath, decisions, desk, fields, money, dateShort, port } from "./labels"
import { Add, Empty, Heading, Lane, Load, Pager } from "./ui"
import type { Analytics as Stats, Decision, Page, RouteTotal, Totals } from "./types"
import { Related } from "./collection"
import "./overview.css"
const RouteMap = lazy(() => import("./route-map").then((m) => ({ default: m.RouteMap })))

function Attention({ item }: { item: Decision }) {
  const { t } = useLang()
  const Icon = {
    eta: Ship,
    cutoff: Timer,
    approval: Files,
    mismatch: FileWarning,
    overdue: Receipt,
    task: ClipboardCheck,
    mail: Inbox,
  }[item.kind]
  const first = item.issues?.[0]
  const message = first
    ? t(...fields[first.field]) + " · " + [...new Set(first.values.map((v) => v.value))].join(" / ")
    : item.customer
  return (
    <Link className={"attention p" + item.priority} to={decisionPath(item)}>
      <div className="attention-icon">
        <Icon size={18} />
      </div>
      <div className="attention-body">
        <strong>{item.title || t(...decisions[item.kind])}</strong>
        <small>
          {item.number}
          {message && " · " + message}
        </small>
      </div>
      {item.due && (
        <span className="due">{item.due === day() ? t("今天", "Today") : dateShort(item.due)}</span>
      )}
      <ChevronRight size={16} />
    </Link>
  )
}
function Legend() {
  const { t } = useLang()
  return (
    <div className="legend">
      <span>{t("有在途业务", "In transit")}</span>
      <span>{t("其他活跃航线", "Other open routes")}</span>
    </div>
  )
}
function Metric({
  title,
  value,
  foot,
  Icon,
  tone,
  path,
}: {
  title: string
  value: string
  foot: string
  Icon: LucideIcon
  tone: string
  path: string
}) {
  return (
    <Link to={path} className={"card metric " + tone}>
      <div>
        <span>{title}</span>
        <strong>{value}</strong>
        <small>{foot}</small>
      </div>
      <div className="metric-icon">
        <Icon size={21} />
      </div>
    </Link>
  )
}

function FirstShipment() {
  const { overview, workspace, open } = useApp(),
    { t } = useLang()
  const ready = overview?.first_job
  if (!ready || !desk.includes(workspace.role)) return null
  const items = [
    {
      kind: "customers" as const,
      text: t("建立客户档案", "Add a customer"),
      summary: t("维护联系人和账期", "Contacts and payment terms"),
    },
    {
      kind: "inbox" as const,
      text: t("导入客户委托", "Import an enquiry"),
      summary: t("粘贴原文或上传 EML", "Paste a message or upload EML"),
    },
    ...(sales.includes(workspace.role)
      ? [
          {
            kind: "quotes" as const,
            text: t("准备第一份报价", "Prepare a quote"),
            summary: t("使用已复核委托或手工询价", "Use reviewed data or start fresh"),
          },
        ]
      : []),
  ]
  return (
    <section className="card first-job">
      <div className="section-header">
        <h2>{t("开始第一票业务", "Your first shipment")}</h2>
        <small>
          {items.filter((item) => ready[item.kind]).length} / {items.length}
        </small>
      </div>
      <div className="starter-actions">
        {items.map((item, i) => {
          const done = ready[item.kind]
          const body = (
            <>
              <b>{done ? <CircleCheck size={18} /> : i + 1}</b>
              <div>
                <strong>{item.text}</strong>
                <small>{item.summary}</small>
              </div>
              <ChevronRight size={16} />
            </>
          )
          const target = item.kind === "quotes" && ready.inbox && !done ? "inbox" : item.kind
          return done || target !== item.kind ? (
            <Link key={item.kind} to={"/" + target}>
              {body}
            </Link>
          ) : (
            <button key={item.kind} onClick={() => open({ kind: item.kind })}>
              {body}
            </button>
          )
        })}
      </div>
    </section>
  )
}

export function Dashboard() {
  const { overview: data, open, ask, workspace, refresh, ports } = useApp(),
    { lang, t } = useLang()
  const navigate = useNavigate()
  const [recent, setRecent] = useState("")
  if (!data) return <Load />
  const cur = data.totals[workspace.base_currency]
    ? workspace.base_currency
    : Object.keys(data.totals)[0] || workspace.base_currency
  const difference = money(data.totals[cur]?.margin || "0", cur)
  const missing = data.routes.filter((r) => !ports[r.origin] || !ports[r.destination]).length
  const chosen = (row: RouteTotal) =>
    navigate("/map?" + queryString({ origin: row.origin, destination: row.destination }))
  return (
    <>
      <Heading
        title={t("运营总览", "Operations overview")}
        subtitle={
          <>
            <CalendarDays size={14} />
            {new Intl.DateTimeFormat(lang === "zh" ? "zh-CN" : "en-US", {
              year: "numeric",
              month: "long",
              day: "numeric",
              weekday: "long",
              timeZone: "UTC",
            }).format(new Date(data.date + "T12:00:00Z"))}
            <button className="sync" title={t("刷新数据", "Refresh")} onClick={refresh}>
              <RefreshCw size={13} />
            </button>
          </>
        }
        actions={
          <>
            <button className="btn ai" onClick={() => ask()}>
              <Sparkles size={16} />
              {t("业务助手", "Assistant")}
            </button>
            {desk.includes(workspace.role) && (
              <Add onClick={() => open({ kind: "shipments" })}>{t("新建单票", "New shipment")}</Add>
            )}
          </>
        }
      />
      <div className="stack dashboard">
        <PlanningBox compact />
        <FirstShipment />
        <div className="metrics">
          <Metric
            title={t("活跃单票", "Open shipments")}
            value={count(data.active)}
            foot={t("本月新增 " + data.new + " 票", data.new + " new this month")}
            Icon={Ship}
            tone="green"
            path="/shipments?open=1"
          />
          <Metric
            title={t("在途集装箱", "Boxes in transit")}
            value={count(data.boxes)}
            foot={t("涉及 " + data.sea + " 票业务", data.sea + " shipments")}
            Icon={Boxes}
            tone="blue"
            path="/shipments?stage=departed"
          />
          <Metric
            title={t("未完成任务", "Open tasks")}
            value={count(data.tasks)}
            foot={t("今日及逾期 " + data.due + " 项", data.due + " due by today")}
            Icon={ClipboardCheck}
            tone="orange"
            path="/tasks?open=true"
          />
          {commercial.includes(workspace.role) ? (
            <Metric
              title={t("本月含税收支差额", "Gross AR less AP")}
              value={(cur === "USD" ? "$" : cur === "CNY" ? "¥" : "") + difference}
              foot={t("按本月新增费用 · ", "New charges · ") + cur}
              Icon={Wallet}
              tone="violet"
              path="/analytics/summary"
            />
          ) : (
            <Metric
              title={t("待复核单证", "Pending documents")}
              value={count(data.review)}
              foot={t("查看单证中心", "Review documents")}
              Icon={Files}
              tone="violet"
              path="/documents?state=pending"
            />
          )}
        </div>
        <div className="board-main">
          <section className="card network">
            <div className="card-header">
              <h2>
                {t("全球航线", "Global routes")}
                <small>
                  {data.routes.length} {t("条计划航线", "planned lanes")}
                </small>
              </h2>
              <Link className="icon" to="/map" aria-label={t("打开地图", "Full map")}>
                <Maximize2 />
              </Link>
            </div>
            <Suspense fallback={<Load />}>
              <RouteMap routes={data.routes} onSelect={chosen} />
            </Suspense>
            <div className="map-caption">
              <Legend />
              <small>
                {missing ? t(missing + " 条未定位", missing + " unmapped") : t("示意航线", "Schematic")}
              </small>
            </div>
          </section>
          <section className="card priority">
            <div className="card-header">
              <h2>
                {t("待处理事项", "Action center")}
                <span className="bubble">{data.attention}</span>
              </h2>
              <Link to="/decisions" className="plain link">
                {t("查看全部", "View all")}
                <ArrowRight size={14} />
              </Link>
            </div>
            <div className="queue">
              {data.alerts.slice(0, 5).map((item) => (
                <Attention key={item.kind + item.id} item={item} />
              ))}
              {!data.alerts.length && (
                <div className="status-box">
                  <CircleCheck color="#009681" />
                  {t("已全部处理", "All caught up")}
                </div>
              )}
            </div>
          </section>
        </div>
        <section className="card latest">
          <div className="card-header">
            <h2>{t("近期业务", "Recent shipments")}</h2>
            <div className="actions">
              <div className="switcher">
                {[
                  ["", t("全部", "All")],
                  ["departed", t("运输中", "In transit")],
                  ["draft", t("待订舱", "Unbooked")],
                ].map(([id, text]) => (
                  <button
                    key={id}
                    className={id === recent ? "chosen" : ""}
                    onClick={() => setRecent(id)}
                  >
                    {text}
                  </button>
                ))}
              </div>
              <Link className="plain link" to="/shipments">
                {t("查看全部", "View all")}
                <ChevronRight size={14} />
              </Link>
            </div>
          </div>
          <Related kind="shipments" filters={{ stage: recent }} limit={6} compact />
        </section>
      </div>
    </>
  )
}

export function Decisions() {
  const { t } = useLang()
  const [params, set] = useSearchParams()
  const page = Number(params.get("page") || 1)
  const priority = params.get("priority") || ""
  const result = useQuery<Page<Decision>>("decisions?" + queryString({ page, priority }))
  return (
    <>
      <Heading
        title={t("待处理事项", "Action center")}
        subtitle={t(
          "按紧急程度与日期排序，处理后自动更新。",
          "Sorted by priority and date. Resolved items clear automatically.",
        )}
      />
      <section className="card">
        <div className="card-header">
          <div className="switcher">
            {[t("全部", "All"), t("紧急", "Critical"), t("关注", "Priority"), t("常规", "Routine")].map(
              (name, i) => (
                <button
                  className={(i === 0 ? "" : String(i - 1)) === priority ? "chosen" : ""}
                  key={i}
                  onClick={() => set(i ? { priority: String(i - 1) } : {})}
                >
                  {name}
                </button>
              ),
            )}
          </div>
        </div>
        {result.data ? (
          <>
            {result.data.results.map((row) => (
              <Attention item={row} key={row.kind + row.id} />
            ))}
            {!result.data.count && <Empty>{t("已全部处理", "Nothing pending")}</Empty>}
            <Pager
              page={page}
              total={result.data.count}
              onPage={(n) => set({ priority, page: String(n) })}
            />
          </>
        ) : (
          <Load {...result} />
        )}
      </section>
    </>
  )
}
export function NetworkPage() {
  const { overview: data, ports } = useApp(),
    { t, lang } = useLang()
  const [params, set] = useSearchParams()
  if (!data) return <Load />
  const selected = data.routes.find(
    (r) => r.origin === params.get("origin") && r.destination === params.get("destination"),
  )
  const choose = (r: RouteTotal) =>
    set(selected === r ? {} : { origin: r.origin, destination: r.destination }, { replace: true })
  return (
    <>
      <Heading
        title={t("航线地图", "Route map")}
        subtitle={t(
          "根据单票起讫地绘制，连线表示计划航线。",
          "Routes connect planned port pairs. Vessel positions are unavailable.",
        )}
      />
      <div className="stack">
        <section className="card network-page">
          <div className="network">
            <Suspense fallback={<Load />}>
              <RouteMap routes={data.routes} onSelect={choose} selected={selected} large />
            </Suspense>
            <div className="map-caption">
              <Legend />
            </div>
          </div>
          <div className="routes">
            <h3>
              {t("活跃航线", "Active routes")} · {data.routes.length}
            </h3>
            {data.routes.map((r) => (
              <button
                key={r.origin + r.destination}
                className={r === selected ? "chosen" : ""}
                onClick={() => choose(r)}
              >
                <span>
                  <strong>
                    <Lane from={r.origin} to={r.destination} />
                  </strong>
                  <small>
                    {!ports[r.origin] || !ports[r.destination]
                      ? t("未定位", "Unmapped")
                      : r.origin + " – " + r.destination}
                  </small>
                </span>
                <b>{r.count}</b>
              </button>
            ))}
            {!data.routes.length && <Empty />}
          </div>
        </section>
        <section className="card">
          <div className="card-header">
            <h2>
              {selected
                ? port(ports, lang, selected.origin) + " → " + port(ports, lang, selected.destination)
                : t("活跃单票", "Open shipments")}
            </h2>
            {selected && (
              <button className="plain link" onClick={() => set({})}>
                {t("清空筛选", "Clear filter")}
              </button>
            )}
          </div>
          <Related
            key={selected?.origin + "-" + selected?.destination}
            kind="shipments"
            filters={{ origin: selected?.origin, destination: selected?.destination, open: 1 }}
          />
        </section>
      </div>
    </>
  )
}

export function BalanceTable({ totals }: { totals: Totals }) {
  const { t } = useLang()
  if (!Object.keys(totals).length) return <Empty>{t("尚未记录费用", "No charges recorded")}</Empty>
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {[
              t("币种", "Currency"),
              t("应收", "Revenue"),
              t("应付", "Cost"),
              t("含税收支差额", "Gross AR less AP"),
              t("待收款", "Open AR"),
              t("待付款", "Open AP"),
            ].map((h, i) => (
              <th key={h} className={i ? "numeric" : ""}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Object.entries(totals).map(([code, row]) => (
            <tr key={code}>
              <td>
                <b>{code}</b>
              </td>
              {[row.ar, row.ap, row.margin, row.unpaid_ar, row.unpaid_ap].map((n, i) => (
                <td
                  key={i}
                  className={
                    "numeric " + (i === 2 ? "strong " + (Number(n) < 0 ? "negative" : "accent") : "")
                  }
                >
                  {money(n, code)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Analytics() {
  const { t } = useLang()
  const [start, setStart] = useState(day().slice(0, 8) + "01"),
    [end, setEnd] = useState(day())
  const result = useQuery<Stats>("analytics?" + queryString({ start, end }))
  const data = result.data
  const [currency, choose] = useState("")
  useEffect(() => {
    if (data && !data.totals[currency]) choose(Object.keys(data.totals)[0] || "")
  }, [data, currency])
  const max = Math.max(...(data?.trend.flatMap((r) => [r.new, r.departed]) || [1]), 1)
  return (
    <>
      <Heading
        title={t("区间简报", "Period summary")}
        back="/analytics"
        subtitle={t(
          "按当前机构的本地日期统计建单、出运与新增费用。",
          "Bookings, departures and charges by office date.",
        )}
        actions={
          <div className="date-filter">
            <input
              aria-label={t("开始日期", "From")}
              type="date"
              value={start}
              onChange={(e) => setStart(e.target.value)}
            />{" "}
            –{" "}
            <input
              aria-label={t("结束日期", "Until")}
              type="date"
              value={end}
              onChange={(e) => setEnd(e.target.value)}
            />
          </div>
        }
      />
      {data ? (
        <div className="stack">
          <div className="card">
            <div className="card-header">
              <h2>{t("区间费用", "Charges in period")}</h2>
              <Link className="link" to="/charges">
                {t("费用明细", "View ledger")} ↗
              </Link>
            </div>
            <BalanceTable totals={data.totals} />
            <div className="card-body">
              <Link
                className="link"
                to={"/analytics?report=profit&from_on=" + start + "&through=" + end}
              >
                {t(
                  "按建单日查看扣除已登记税额和代收代付后的业务毛利",
                  "See job profit by creation date, excluding recorded tax and pass-throughs",
                )}{" "}
                ↗
              </Link>
            </div>
          </div>
          <div className="card card-body">
            <div className="section-header">
              <h2>{t("业务趋势", "Shipment trend")}</h2>
              <div className="legend">
                <span>
                  {t("新增", "Created")} {data.new}
                </span>
                <span>
                  {t("启运", "Departed")} {data.departed}
                </span>
              </div>
            </div>
            <div className="chart-scroll">
              <div className="trend">
                {data.trend.map((item, i) => (
                  <div
                    className="bar-pair"
                    key={item.day}
                    title={
                      item.day +
                      " · " +
                      t("新增", "New") +
                      " " +
                      item.new +
                      " / " +
                      t("启运", "Departed") +
                      " " +
                      item.departed
                    }
                  >
                    <div>
                      {[item.new, item.departed].map((n, j) => (
                        <div className="bar" key={j} style={{ height: (n * 100) / max + "%" }}>
                          {n && data.trend.length <= 24 ? <small>{n}</small> : null}
                        </div>
                      ))}
                    </div>
                    <small>
                      {i % Math.max(1, Math.ceil(data.trend.length / 12)) === 0
                        ? dateShort(item.day)
                        : ""}
                    </small>
                  </div>
                ))}
              </div>
            </div>
          </div>
          <section className="card">
            <div className="card-header">
              <h2>{t("客户含税收支差额", "Gross difference by customer")}</h2>
              {currency && (
                <select
                  className="short"
                  aria-label={t("币种", "Currency")}
                  value={currency}
                  onChange={(e) => choose(e.target.value)}
                >
                  {Object.keys(data.totals).map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              )}
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("客户", "Customer")}</th>
                    <th>{t("应收", "Revenue")}</th>
                    <th>{t("应付", "Costs")}</th>
                    <th>{t("含税差额", "Gross difference")}</th>
                    <th>{t("差额 / 应收", "Difference / AR")}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.customers
                    .filter((c) => c.currency === currency)
                    .sort((a, b) => Number(b.ar) - Number(b.ap) - Number(a.ar) + Number(a.ap))
                    .map((c) => {
                      const diff = milli(c.ar) - milli(c.ap)
                      return (
                        <tr key={c.shipment__customer_id + c.shipment__customer_name}>
                          <td>
                            <Link className="link" to={"/customers/" + c.shipment__customer_id}>
                              {c.shipment__customer_name}
                            </Link>
                          </td>
                          <td>{money(c.ar, c.currency)}</td>
                          <td>{money(c.ap, c.currency)}</td>
                          <td className={diff < 0 ? "negative" : "accent"}>
                            {money(amount(diff), c.currency)}
                          </td>
                          <td>
                            {Number(c.ar) ? (Number(diff) / (Number(c.ar) * 10)).toFixed(1) + "%" : "—"}
                          </td>
                        </tr>
                      )
                    })}
                </tbody>
              </table>
            </div>
            {!data.customers.length && <Empty />}
          </section>
          <section className="card card-body">
            <div className="section-header">
              <h2>{t("主要航线", "Lane volumes")}</h2>
            </div>
            {data.routes.map((r) => (
              <div className="ranking" key={r.origin + r.destination}>
                <Lane from={r.origin} to={r.destination} />
                <div>
                  <div style={{ width: (r.count / data.routes[0].count) * 100 + "%" }} />
                </div>
                <small>
                  {r.count} {t("票", "jobs")} · {r.boxes} {t("柜", "units")}
                </small>
              </div>
            ))}
            {!data.routes.length && <Empty />}
          </section>
        </div>
      ) : (
        <Load {...result} />
      )}
    </>
  )
}
