// SPDX-FileCopyrightText: 2026 yangbobo2021
import { DutyBadge } from "../ownership/badge"
import { lazy, Suspense, useState } from "react"
import { Link, NavLink, useParams, useSearchParams } from "react-router-dom"
import {
  Anchor,
  ChartColumn,
  ArrowUpRight,
  ChevronRight,
  CircleAlert,
  Container,
  FileCheck2,
  FileText,
  LayoutGrid,
  PackageCheck,
  Plane,
  Plus,
  RefreshCw,
  Waypoints,
  Search,
  Ship,
  ShieldCheck,
  ShoppingCart,
  Sparkles,
  Truck,
  TrainFront,
  Users,
  Warehouse,
  Wallet,
  Waves,
  type LucideIcon,
} from "lucide-react"
import { useLang, useQuery, useDebounced, useApp } from "../api"
import { commercial, sales, timestamp } from "../labels"
import { Heading, Load, Empty, Pager, DownloadButton } from "../ui"
import { DispatchChannel, WaitingMessages } from "./channel"
import type { Plan } from "../capacity/data"
import { Action } from "./action"
import { ServiceSettlement, type Settlement } from "./service-settlement"
import { Block, Grid, Measures, Notes, ValueView } from "./blocks"
import { PrintCopies } from "./print"
import { CartonView, type Layout } from "./packing"
import type { Module, Index, Detail, Command, Values } from "./types"
import "./work.css"

const symbols: Record<string, LucideIcon> = {
  air: Plane,
  dossiers: FileText,
  supply: ShoppingCart,
  ocean: Ship,
  liner: Anchor,
  hubs: Waypoints,
  controls: ShieldCheck,
  land: Truck,
  road: Truck,
  rail: TrainFront,
  river: Waves,
  stock: Warehouse,
  customs: FileCheck2,
  services: Users,
  finance: Wallet,
  trade: Container,
  commerce: PackageCheck,
}
const IconFor = (key: string) => symbols[key] || LayoutGrid

const ContractCosts = lazy(() => import("../capacity/costs"))
const PlanReview = lazy(() => import("../capacity/review"))
export default function Work() {
  const modules = useQuery<Module[]>("work")
  const { slug, id } = useParams()
  const { t } = useLang()
  const group = modules.data?.find((g) => g.boards.some((b) => b.slug === slug))
  if (!modules.data) return <Load error={modules.error} retry={modules.retry} />
  if (!slug) return <Catalog groups={modules.data} />
  if (!group)
    return (
      <Empty
        action={
          <Link className="btn" to="/work">
            {t("业务目录", "Directory")}
          </Link>
        }
      >
        {t("本岗位没有该项业务。", "This workspace role has no access.")}
      </Empty>
    )
  return (
    <div className="work-board">
      <BoardNav group={group} />
      {id ? <RecordView key={slug + id} slug={slug} id={id} /> : <Listing key={slug} slug={slug} />}
    </div>
  )
}

function Catalog({ groups }: { groups: Module[] }) {
  const { t } = useLang()
  const [term, type] = useState("")
  const q = term.toLowerCase().trim()
  return (
    <>
      <Heading
        title={t("业务目录", "Workspaces")}
        subtitle={t(
          "按职责进入专业作业，或搜索相关业务。",
          "Browse workflows available for your current role.",
        )}
        actions={
          <label className="work-search">
            <Search size={16} />
            <input
              type="search"
              placeholder={t("查找业务", "Find a workflow")}
              value={term}
              onChange={(e) => type(e.target.value)}
            />
          </label>
        }
      />
      <div className="work-catalog">
        {groups.map((g) => {
          const Icon = IconFor(g.key)
          const rows = g.boards.filter((b) =>
            [...b.title, ...g.title, ...b.subtitle, b.slug].join(" ").toLowerCase().includes(q),
          )
          if (!rows.length) return null
          return (
            <section className="card" key={g.key}>
              <header>
                <Icon size={19} />
                <h2>{t(...g.title)}</h2>
                <span>{rows.length}</span>
              </header>
              {rows.map((b) => (
                <Link key={b.slug} to={"/work/" + b.slug}>
                  <div>
                    <b>{t(...b.title)}</b>
                    <small>{t(...b.subtitle)}</small>
                  </div>
                  <ChevronRight size={16} />
                </Link>
              ))}
            </section>
          )
        })}
      </div>
      <div className="work-no-match">
        <Empty>{t("找不到可用业务", "No matching workflows")}</Empty>
      </div>
    </>
  )
}

function BoardNav({ group: g }: { group: Module }) {
  const { t } = useLang()
  const Icon = IconFor(g.key)
  return (
    <nav className="work-nav noprint">
      <Link className="work-home" to="/work">
        <Icon size={18} />
        {t(...g.title)}
        <ChevronRight size={14} />
      </Link>
      <div>
        {g.boards.map((b) => (
          <NavLink to={"/work/" + b.slug} key={b.slug}>
            {t(...b.title)}
          </NavLink>
        ))}
      </div>
    </nav>
  )
}

type Choice = { code: string; initial?: Values }
function Commands({ items, select }: { items: Command[]; select: (s: Choice) => void }) {
  const { t } = useLang()
  return (
    <>
      {items
        .filter((c) => c.style !== "hidden")
        .map((c) => (
          <button
            key={c.code}
            className={"btn " + (c.style === "danger" ? "negative" : c.style)}
            onClick={() => select({ code: c.code, initial: c.initial })}
          >
            {c.style === "ai" ? (
              <Sparkles size={16} />
            ) : c.code === "new" ? (
              <Plus size={16} />
            ) : c.style === "danger" ? (
              <CircleAlert size={15} />
            ) : null}
            {t(...c.title)}
          </button>
        ))}
    </>
  )
}

function CaseAnalysis({ params }: { params: URLSearchParams }) {
  const { workspace } = useApp()
  const { t } = useLang()
  if (params.get("q")) return null
  const next = new URLSearchParams({ report: "cases", by: "created", metric: "active" })
  for (const field of ["shipment", "customer", "kind", "state"]) {
    const value = params.get(field)
    if (value) next.set("f_" + (field === "shipment" ? "job" : field), value)
  }
  const path = commercial.includes(workspace.role) ? "/analytics" : "/performance"
  return (
    <Link className="btn" to={path + "?" + next.toString()}>
      <ChartColumn size={15} />
      {t("近30天工单分析", "Cases · Last 30 days")}
    </Link>
  )
}

function Listing({ slug }: { slug: string }) {
  const { workspace } = useApp()
  const { t } = useLang()
  const [params, set] = useSearchParams()
  const search = params.get("q") || ""
  const q = useDebounced(search)
  const url = "work/" + slug
  const request = new URLSearchParams(params)
  request.delete("q")
  if (q) request.set("q", q)
  const records = useQuery<Index>(q === search ? url + "?" + request.toString() : null)
  const data = records.data
  const [active, show] = useState<Choice>()
  const scope = Object.fromEntries(
    Array.from(params.entries()).filter(([key]) => !["page", "q", "state"].includes(key)),
  )
  const filter = (key: string, value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    if (key !== "page") next.delete("page")
    set(next, { replace: true })
  }
  const location = params.get("state") || ""
  return (
    <>
      <Heading
        title={data ? t(...data.title) : ""}
        subtitle={data ? t(...data.subtitle) : ""}
        actions={
          <>
            <button className="btn" onClick={records.retry} aria-label={t("刷新", "Refresh")}>
              <RefreshCw size={15} />
            </button>
            {data &&
              ["capacity-plans", "quotas", "draws", "allotments"].includes(slug) &&
              sales.includes(workspace.role) && (
                <Link className={"btn" + (slug === "capacity-plans" ? " primary" : "")} to="/capacity">
                  <Sparkles size={15} />
                  {t("智能分配", "Plan capacity")}
                </Link>
              )}
            {data && slug === "service-cases" && !data.context?.invalid && (
              <CaseAnalysis params={params} />
            )}
            {data && <Commands items={data.commands} select={show} />}
          </>
        }
      />
      <div className="stack">
        {data && (
          <>
            {data.context && (
              <section className="work-origin" aria-label={t("关联筛选", "Linked records")}>
                {data.context.sources.map((s) => (
                  <div key={s.key}>
                    <span>{t(...s.title)}</span>
                    <Link className="link" to={s.to}>
                      {s.number}
                      <ArrowUpRight size={14} />
                    </Link>
                    <span>{s.summary}</span>
                  </div>
                ))}
                {data.context.invalid && (
                  <p role="alert">
                    {t(
                      "来源不可用或关联已变化，请核实来源或清除筛选后重新选择。",
                      "A link is unavailable or the records no longer match. Check the source or clear the filter and select again.",
                    )}
                  </p>
                )}
              </section>
            )}
            {(slug === "road-runs" || slug === "driver-duties") && <WaitingMessages />}
            <Measures values={data.overview.metrics} />
            <Notes notes={data.overview.notes} />
            {data.overview.sections.map((s, i) => (
              <Block section={s} key={i} />
            ))}
          </>
        )}
        <section className="card work-list">
          <div className="work-toolbar">
            <label className="work-search">
              <Search size={16} />
              <input
                type="search"
                value={search}
                maxLength={140}
                onChange={(e) => {
                  filter("q", e.target.value)
                }}
                placeholder={t("按编号、参考号或关键字查找", "Search by number, reference or keyword")}
                aria-label={t("查找记录", "Find record")}
              />
            </label>
            {Object.keys(scope).length > 0 && (
              <Link className="link" to={"/work/" + slug}>
                {t("清除关联筛选", "Clear linked filter")}
              </Link>
            )}
            {!!data?.states.length && (
              <select
                aria-label={t("筛选状态", "Filter status")}
                value={location}
                onChange={(e) => filter("state", e.target.value)}
              >
                <option value="">{t("全部状态", "All statuses")}</option>
                {data.states.map(([k, v]) => (
                  <option key={k} value={k}>
                    {t(...v)}
                  </option>
                ))}
              </select>
            )}
          </div>
          {!data ? (
            <Load retry={records.retry} error={records.error} />
          ) : data.rows.length ? (
            <Grid title={data.title} columns={data.columns} rows={data.rows.map((r) => r.cells)} />
          ) : (
            <Empty>{t("暂无符合条件的记录", "No matching records")}</Empty>
          )}
          {data && data.count > 0 && (
            <Pager
              total={data.count}
              page={data.page}
              limit={data.limit}
              onPage={(n) => filter("page", String(n))}
            />
          )}
        </section>
      </div>
      {active && <Action path={url + "/0"} step={active} close={() => show(undefined)} />}
    </>
  )
}

function RecordView({ slug, id }: { slug: string; id: string }) {
  const url = "work/" + slug + "/" + id
  const record = useQuery<Detail>(url)
  const { t } = useLang()
  const { workspace, ask } = useApp()
  const [active, show] = useState<Choice>()
  const [docs, print] = useState(false)
  const data = record.data
  if (!data) return <Load error={record.error} retry={record.retry} />
  const page = data.content
  return (
    <>
      <header className="noprint" aria-busy={record.loading} inert={record.loading}>
        <Heading
          back={"/work/" + slug}
          title={
            <>
              {data.heading} {data.state && <ValueView cell={data.state} />}
            </>
          }
          subtitle={
            <>
              {t(...data.noun)} · v{data.version} · {timestamp(data.updated)} · {workspace.time_zone}
            </>
          }
          actions={
            <>
              {!docs && ["client-papers", "service-cases"].includes(slug) && (
                <button
                  type="button"
                  className="btn ai"
                  onClick={() =>
                    ask({
                      question: t(data.heading + " 等谁跟进？", "Who is handling " + data.heading + "?"),
                      runLocally: true,
                    })
                  }
                >
                  <Sparkles size={15} /> {t("查看下一步", "Check next steps")}
                </button>
              )}
              {slug === "ocean-bookings" &&
                ["confirmed", "requested", "change", "cancelling"].includes(
                  String(page.extra.state),
                ) && (
                  <Link className="btn" to={"/booking-review/" + id}>
                    <Ship size={15} />
                    {t("历史与跟进", "Compare and follow up")}
                  </Link>
                )}
              {slug === "air-files" && commercial.includes(workspace.role) && (
                <Link className="btn" to={"/air-charges/" + id}>
                  <Wallet size={15} />
                  {t("运单费用核对", "Waybill charges")}
                </Link>
              )}
              {page.prints.length > 0 && (
                <button className="btn" onClick={() => print(!docs)}>
                  <FileText size={15} />
                  {docs ? t("返回作业", "Back to file") : t("单据与打印", "Documents")}
                </button>
              )}
              {data.downloads?.map((file) => (
                <DownloadButton
                  key={file.key}
                  path={url + "/download/" + file.key + "?version=" + data.version}
                  label={t(...file.title)}
                  name={file.name}
                />
              ))}
              {!docs && <Commands items={data.commands} select={show} />}
              <button className="icon" aria-label={t("刷新", "Refresh")} onClick={record.retry}>
                <RefreshCw size={16} />
              </button>
            </>
          }
        />
      </header>
      <div className="stack">
        {docs && page.prints.length ? (
          <PrintCopies docs={page.prints} />
        ) : (
          <>
            {data.responsibility && (
              <div className="card duty-strip noprint">
                <DutyBadge value={data.responsibility} />
              </div>
            )}
            <Measures values={page.metrics} />
            <Notes notes={page.notes} />
            {slug === "service-cases" && !!page.extra.settlement && (
              <ServiceSettlement number={data.heading} result={page.extra.settlement as Settlement} />
            )}
            {slug === "road-runs" && (
              <DispatchChannel id={id} version={data.version} reload={record.retry} />
            )}
            {slug === "cartons" && !!page.extra.layout && (
              <CartonView key={id} layout={page.extra.layout as Layout} />
            )}
            {page.sections.map((s, i) => (
              <Block section={s} key={i} />
            ))}
            {slug === "capacity-plans" && !!page.extra.proposal && (
              <Suspense fallback={<Load />}>
                <ContractCosts id={id} />
                <PlanReview plan={page.extra.proposal as Plan} />
              </Suspense>
            )}
            {record.error && <p className="negative">{record.error}</p>}
            <Link className="work-end" to={"/work/" + slug}>
              {t(...data.title)}
              <ArrowUpRight size={14} />
            </Link>
          </>
        )}
      </div>
      {active && (
        <Action path={url} version={data.version} step={active} close={() => show(undefined)} />
      )}
    </>
  )
}
