// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import {
  ArrowRight,
  ArrowUpRight,
  CalendarClock,
  CheckCheck,
  ChevronRight,
  ClipboardCheck,
  FileCheck2,
  FileWarning,
  Inbox,
  Plane,
  Receipt,
  RefreshCw,
  Search,
  Ship,
  Sparkles,
  Timer,
  UserRound,
} from "lucide-react"
import { useApp, useLang, useDebounced, useQuery, queryString } from "./api"
import { day, fields, dateShort, timestamp, staff, roles } from "./labels"
import { owner } from "./ownership/data"
import { Prepare } from "./studio"
import { planLink } from "./decisions"
import type { Decision, Overview, Page } from "./types"
import { Empty, Heading, Load, Pager } from "./ui"
import "./agenda.css"

type Counts = Record<string, number>
type Feed = Page<Decision> & {
  scopes: Counts
  windows: Counts
  levels: Counts
  groups: { code: string; label: [string, string]; count: number }[]
  as_of: string
  zone: string
}

export function agendaIcon(x: Decision) {
  if (x.kind === "mismatch") return FileWarning
  if (x.kind === "cutoff") return Timer
  if (x.group === "air") return Plane
  if (x.group === "money") return Receipt
  if (x.group === "sea") return Ship
  if (x.review || x.group === "docs") return FileCheck2
  if (x.group === "sales") return Inbox
  if (x.group === "plan") return Sparkles
  return ClipboardCheck
}

export function AgendaSummary({ data }: { data: Overview }) {
  const { t } = useLang()
  return (
    <nav className="agenda-summary" aria-label={t("处理进度", "Open work")}>
      <Link to="/decisions?scope=mine">
        <UserRound />
        {t("我负责的", "Mine")}
        <b>{data.scopes.mine || 0}</b>
      </Link>
      {!!data.scopes.review && (
        <Link to="/decisions?scope=review">
          <CheckCheck />
          {t("待我复核", "To review")}
          <b>{data.scopes.review}</b>
        </Link>
      )}
      <Link to="/decisions?window=today">
        <CalendarClock />
        {t("今天到期", "Today")}
        <b>{data.windows.today || 0}</b>
      </Link>
      {!!data.windows.late && (
        <Link to="/decisions?window=late" className="past">
          <Timer />
          {t("已逾期", "Past due")}
          <b>{data.windows.late}</b>
        </Link>
      )}
      <Link to="/decisions" className="link">
        {t("处理事项", "Open queue")}
        <ArrowRight />
      </Link>
    </nav>
  )
}

function due(x: Decision, t: (a: string, b: string) => string) {
  const when = x.due === day() ? t("今天", "Today") : dateShort(x.due)
  return x.at ? when + " " + x.at.slice(11, 16) : x.due ? when : ""
}

function Responsibility({ row }: { row: Decision }) {
  const { members } = useApp(),
    { t } = useLang()
  const person = members.find((m) => m.id === row.owner)
  if (row.responsibility)
    return (
      <>
        {owner(t, row.responsibility)}
        {row.responsibility.pending &&
          " · " + t("待接手 ", "Awaiting ") + row.responsibility.pending.name}
      </>
    )
  if (row.review) return <>{t("待我复核", "To review")}</>
  if (row.mine) return <>{t("我负责", "Mine")}</>
  if (row.owner)
    return (
      <>
        {person
          ? (person.name || person.username) + (person.active ? "" : t(" · 停用", " · inactive"))
          : t("待核实负责人", "Verify owner")}
      </>
    )
  return <>{t("待分配", "Unassigned")}</>
}

function SourceDetail({ row, group }: { row: Decision; group: string }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const Icon = agendaIcon(row)
  const text = row.title || row.customer
  const enquiry = row.kind === "mail" && row.path === "/rfqs/" + row.id
  return (
    <section className="agenda-detail" aria-label={t("处理依据", "Decision details")}>
      <div className={"agenda-mark level-" + row.priority}>
        <span>
          <Icon size={19} />
        </span>
        {group}
        <b>{[t("紧急", "Urgent"), t("关注", "Priority"), t("常规", "Routine")][row.priority]}</b>
      </div>
      <h2>{t(...row.label)}</h2>
      {text && (
        <p className="agenda-party">
          {text}
          {row.title && row.customer && row.title !== row.customer ? " · " + row.customer : ""}
        </p>
      )}
      <div className="agenda-facts">
        <div>
          <span>{t("业务来源", "Source")}</span>
          <Link className="link" to={row.path}>
            {row.number}
            <ArrowUpRight size={14} />
          </Link>
        </div>
        <div>
          <span>{t("负责人", "Owner")}</span>
          <strong>
            {row.responsibility?.to ? (
              <Link className="link" to={row.responsibility.to}>
                <Responsibility row={row} />
                <ArrowUpRight size={14} />
              </Link>
            ) : (
              <Responsibility row={row} />
            )}
          </strong>
        </div>
        {row.due && (
          <div>
            <span>{t("时限", "Due")}</span>
            <strong className={row.window === "late" ? "past" : ""}>
              {row.at ? timestamp(row.at) : row.due}
              {row.utc_offset && " UTC" + row.utc_offset}
            </strong>
          </div>
        )}
      </div>
      <div className="agenda-basis">
        <h3>{t("判断依据", "Evidence")}</h3>
        <p>{t(...row.why)}</p>
        {row.issues?.map((issue) => (
          <div className="agenda-diff" key={issue.field}>
            <b>{t(...fields[issue.field])}</b>
            {issue.values.map((v) => (
              <div key={v.source}>
                <span>{v.source}</span>
                <strong>{v.value}</strong>
              </div>
            ))}
          </div>
        ))}
        {!!row.refs.length && !row.issues && (
          <div className="agenda-refs">
            {row.refs.map((x) => (
              <span key={x}>{x}</span>
            ))}
          </div>
        )}
      </div>
      <div className="agenda-advice">
        <h3>
          <Sparkles size={15} />
          {t("建议下一步", "Next step")}
        </h3>
        <p>{t(...row.step)}</p>
        {row.booking && (
          <Link className="link" to={row.booking.path}>
            {t("核对航段", "Check flight")} · {row.booking.number} <ChevronRight size={14} />
          </Link>
        )}
        {row.task && (
          <Link className="link" to={row.task.path}>
            {t("继续已有任务", "Resume task")} · {row.task.number} <ChevronRight size={14} />
          </Link>
        )}
        {row.plan && (
          <Link className="link" to={planLink(row.plan.path, row.focus)}>
            {t("查看已有方案", "Review saved plan")} · {row.plan.number} <ChevronRight size={14} />
          </Link>
        )}
      </div>
      <div className="agenda-go">
        <Link className="btn primary" to={row.path}>
          {row.review
            ? t("前往复核", "Go to review")
            : enquiry
              ? t("跟进询价", "Open enquiry")
              : row.managed
                ? t("处理源业务", "Open workflow")
                : row.kind === "plan"
                  ? t("查看方案", "Open plan")
                  : t("打开记录", "Open record")}
          <ArrowRight size={15} />
        </Link>
        {enquiry && (
          <Link className="link" to={"/inbox/" + row.id}>
            {t("核对原件", "Review source")}
          </Link>
        )}
        {row.proposal && <Prepare key={row.key} input={row.proposal} focus={row.focus} />}
        {row.managed && (
          <Link className="link" to={"/tasks/" + row.id}>
            {t("查看任务", "View task")}
          </Link>
        )}
      </div>
      {!!row.at && (
        <small>
          {t("按公司时区显示", "Office time")} · {workspace.time_zone}
        </small>
      )}
    </section>
  )
}

function useNarrow() {
  const [media] = useState(() => window.matchMedia("(max-width: 940px)"))
  const [narrow, resize] = useState(media.matches)
  useEffect(() => {
    const listen = () => resize(media.matches)
    media.addEventListener("change", listen)
    return () => media.removeEventListener("change", listen)
  }, [media])
  return narrow
}

export function Decisions() {
  const { workspace, refresh } = useApp(),
    { t } = useLang()
  const [params, update] = useSearchParams()
  const q = params.get("q") || ""
  const term = useDebounced(q)
  const page = Number(params.get("page")) || 1
  const from_on = params.get("from_on") || ""
  const through = params.get("through") || ""
  const [editingDates, setEditingDates] = useState(false)
  const datesOpen = !!(from_on || through || editingDates)
  const scope = params.get("scope") || "",
    nature = params.get("nature") || "",
    group = params.get("group") || "",
    deadline = params.get("window") || "",
    priority = params.get("priority") || "",
    order = params.get("order") || ""
  const path =
    "decisions?" +
    queryString({
      q: term,
      page,
      scope,
      nature,
      group,
      window: deadline,
      priority,
      order,
      from_on,
      through,
    })
  const result = useQuery<Feed>(path)
  const data = result.data
  const narrow = useNarrow()
  const current = params.get("focus")
  const focus = data?.results.find((x) => x.key === current) || (narrow ? null : data?.results[0])
  const filter = (key: string, value: string | number) => {
    const next = new URLSearchParams(params)
    if (key !== "focus") next.delete("focus")
    if (key !== "page" && key !== "focus") next.delete("page")
    if (value !== "") next.set(key, String(value))
    else next.delete(key)
    update(next, { replace: true })
  }
  const tabs = [
    ["", t("全部", "All")],
    ["mine", t("我负责的", "Mine")],
    ["review", t("待我复核", "To review")],
    ["unowned", t("待分派", "To assign")],
  ]
  const windows = [
    ["", t("全部时限", "All dates")],
    ["due", t("逾期及今天到期", "Due through today")],
    ["late", t("已逾期", "Past due")],
    ["today", t("今天到期", "Due today")],
    ["future", t("以后到期", "Upcoming")],
    ["none", t("未设时限", "No deadline")],
  ]
  const levels = [
    ["", t("全部优先级", "All priorities")],
    ["0", t("紧急", "Urgent")],
    ["1", t("关注", "Priority")],
    ["2", t("常规", "Routine")],
  ]
  const filtered =
    scope || nature || group || deadline || priority || q || order || from_on || through || page !== 1
  const total = (x: number | undefined) => (x == null ? "" : " · " + x)
  const groupName = (x: Decision) => {
    const row = data?.groups.find((g) => g.code === x.group)
    return row ? t(...row.label) : ""
  }
  return (
    <>
      <Heading
        title={t("待处理事项", "Action center")}
        subtitle={
          <>
            {t(...roles[workspace.role])} · {workspace.time_zone}
            {data && " · " + t("更新于 ", "As of ") + timestamp(data.as_of).slice(11)}
          </>
        }
        actions={
          <>
            {staff.includes(workspace.role) && (
              <Link className="btn" to="/responsibilities">
                <UserRound size={15} />
                {t("责任与时效", "Work ownership")}
              </Link>
            )}
            <button className="btn" onClick={refresh}>
              <RefreshCw size={15} />
              {t("刷新", "Refresh")}
            </button>
            {staff.includes(workspace.role) && (
              <Link className="btn ai" to="/studio">
                <Sparkles size={15} />
                {t("查看智能方案", "View plans")}
              </Link>
            )}
          </>
        }
      />
      <section className="card agenda">
        <div className="agenda-tabs">
          {tabs.map(([key, name]) => (
            <button key={key} aria-pressed={scope === key} onClick={() => filter("scope", key)}>
              {name}
              <b>{data?.scopes[key || "all"] || 0}</b>
            </button>
          ))}
          <label>
            <Search size={15} />
            <input
              type="search"
              value={q}
              maxLength={120}
              placeholder={t("查客户、单号或事项", "Customer, number, issue")}
              aria-label={t("检索事项", "Find work")}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
        </div>
        <div className="agenda-filter">
          <select
            value={group}
            aria-label={t("业务类别", "Work type")}
            onChange={(e) => filter("group", e.target.value)}
          >
            <option value="">{t("全部业务", "All work")}</option>
            {data?.groups.map((g) => (
              <option key={g.code} value={g.code}>
                {t(...g.label) + total(g.count)}
              </option>
            ))}
          </select>
          <select
            value={nature}
            aria-label={t("事项类型", "Item type")}
            onChange={(e) => filter("nature", e.target.value)}
          >
            <option value="">{t("全部事项", "All items")}</option>
            <option value="task">{t("跟进任务", "Tasks")}</option>
            <option value="signal">{t("业务提醒", "Reminders")}</option>
          </select>
          <select
            value={deadline}
            aria-label={t("时限", "Due")}
            onChange={(e) => filter("window", e.target.value)}
          >
            {windows.map(([k, label]) => (
              <option key={k} value={k}>
                {label +
                  total(
                    k === "due"
                      ? (data?.windows.late || 0) + (data?.windows.today || 0)
                      : data?.windows[k || "all"] || 0,
                  )}
              </option>
            ))}
          </select>
          <select
            value={priority}
            aria-label={t("优先级", "Priority")}
            onChange={(e) => filter("priority", e.target.value)}
          >
            {levels.map(([k, label]) => (
              <option key={k} value={k}>
                {label + total(data?.levels[k || "all"] || 0)}
              </option>
            ))}
          </select>
          <select
            value={order}
            aria-label={t("排序", "Sort")}
            onChange={(e) => filter("order", e.target.value)}
          >
            <option value="">{t("优先处理", "Priority first")}</option>
            <option value="time">{t("最早到期", "Earliest due")}</option>
          </select>
          <button
            className="link"
            aria-expanded={datesOpen}
            onClick={() => {
              setEditingDates(!datesOpen)
              if (from_on || through) {
                const next = new URLSearchParams(params)
                for (const key of ["from_on", "through", "page", "focus"]) next.delete(key)
                update(next, { replace: true })
              }
            }}
          >
            <CalendarClock size={14} />
            {datesOpen ? t("清除日期", "Clear dates") : t("日期范围", "Date range")}
          </button>
          {filtered && (
            <button
              className="link"
              onClick={() => {
                setEditingDates(false)
                update({}, { replace: true })
              }}
            >
              {t("清除筛选", "Clear filters")}
            </button>
          )}
          {datesOpen && (
            <div className="agenda-dates">
              <label>
                {t("到期日从", "Due from")}
                <input
                  type="date"
                  value={from_on}
                  max={through || undefined}
                  onChange={(e) => filter("from_on", e.target.value)}
                />
              </label>
              <label>
                {t("到期日到", "Due through")}
                <input
                  type="date"
                  value={through}
                  min={from_on || undefined}
                  onChange={(e) => filter("through", e.target.value)}
                />
              </label>
            </div>
          )}
        </div>
        {!data ? (
          <Load {...result} />
        ) : !data.count ? (
          <Empty>
            {filtered
              ? t("没有符合条件的事项", "No matching items")
              : t("当前没有待处理事项", "Nothing pending")}
          </Empty>
        ) : (
          <div className="agenda-split">
            <div className="agenda-list" aria-busy={result.loading || term !== q} key={path}>
              {data.results.map((row) => {
                const Icon = agendaIcon(row)
                const selected = focus?.key === row.key
                return (
                  <div key={row.key}>
                    <button
                      aria-pressed={selected}
                      disabled={term !== q}
                      className={"agenda-row level-" + row.priority}
                      onClick={() => filter("focus", selected && narrow ? "" : row.key)}
                    >
                      <span className="agenda-glyph">
                        <Icon size={17} />
                      </span>
                      <span className="agenda-core">
                        <b>{row.kind === "task" ? row.title : t(...row.label)}</b>
                        <small>
                          {[
                            row.number,
                            row.customer || (row.kind === "task" ? "" : row.title) || row.refs[0],
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </small>
                      </span>
                      <span className="agenda-time">
                        <b className={row.window === "late" ? "past" : ""}>{due(row, t) || "—"}</b>
                        {row.utc_offset && <small>UTC{row.utc_offset}</small>}
                        <small>
                          <Responsibility row={row} />
                        </small>
                      </span>
                      <ChevronRight size={15} />
                    </button>
                    {selected && narrow && <SourceDetail row={row} group={groupName(row)} />}
                  </div>
                )
              })}
              <Pager page={page} total={data.count} onPage={(v) => filter("page", v)} />
            </div>
            {!narrow && focus && <SourceDetail key={focus.key} row={focus} group={groupName(focus)} />}
          </div>
        )}
      </section>
    </>
  )
}
