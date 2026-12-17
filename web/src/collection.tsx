// SPDX-FileCopyrightText: 2026 yangbobo2021
import { owner as dutyOwner } from "./ownership/data"
import { modeLabel, modes, directions, categories, bases, nameOf, stageName, icons } from "./movement"
import { useState, useEffect, type ReactNode } from "react"
import { useListDesk, records } from "./companion/view"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { Search, Download, X, ArrowRight, ChevronDown } from "lucide-react"
import { queryString, saveBlob, useApp, useDebounced, useLang, useQuery } from "./api"
import {
  day,
  documents,
  labels,
  leads,
  money,
  nouns,
  ops,
  stages,
  states,
  timestamp,
  writers,
  type T,
} from "./labels"
import { Add, Empty, Heading, Lane, Load, Pager, Spinner, Status } from "./ui"
import type {
  AnyRow,
  Kind,
  Page,
  Draft,
  Member,
  Customer,
  Shipment,
  Consol,
  Charge,
  Rate,
  Task,
  Box,
  Quote,
  Mail,
  Rule,
  Doc,
  EventRow,
} from "./types"
import { totalText } from "./prices"
import { ImportButton } from "./imports"
import { BatchButton } from "./ratefiles/link"
import { LedgerNav } from "./ledgerNav"
import "./collection.css"

type Cell = string | number | null | undefined | [ReactNode, string]
type TableRow = { id: number; cells: Cell[] }
type TableData = { headers: string[]; rows: TableRow[] }
function transform<R extends AnyRow>(
  rows: AnyRow[],
  titles: string[],
  cells: (r: R) => Cell[],
): TableData {
  return { headers: titles, rows: (rows as R[]).map((r) => ({ id: r.id, cells: cells(r) })) }
}
function grid(kind: Kind, data: AnyRow[], t: T, members: Member[], compact: boolean): TableData {
  const status = (s: string, isStage = false): Cell => [
    <Status value={s} stage={isStage} />,
    t(...(isStage ? stages : states)[s]),
  ]
  const lane = (r: Shipment | Rate | Consol | Quote): Cell => {
    const Icon = icons[r.mode]
    return [
      <div className="route-cell">
        <Lane from={r.origin} to={r.destination} />
        <small>
          <Icon size={13} />
          {modeLabel(t, r)}
        </small>
      </div>,
      r.origin + " - " + r.destination + " · " + modeLabel(t, r),
    ]
  }
  const member = (id: number | null) => members.find((m) => m.id === id)?.name || "—"
  const job = t("业务编号", "Shipment"),
    customer = t("客户", "Customer"),
    route = t("航线", "Route"),
    state = t("状态", "Status"),
    owner = t("负责人", "Owner"),
    equipment = t("装载单元", "Equipment"),
    vessel = t("运输工具 / 班次", "Vehicle / Service"),
    carrier = t("承运人", "Carrier"),
    due = t("到期日", "Due date"),
    valid = t("有效期至", "Valid until"),
    updated = t("更新时间", "Updated")
  switch (kind) {
    case "shipments":
      return transform<Shipment>(
        data,
        [
          job,
          customer,
          route,
          equipment,
          vessel,
          "ETD",
          "ETA",
          state,
          ...(compact ? [] : [owner, t("分单号", "House no."), updated]),
        ],
        (r) => [
          r.number,
          r.customer_name,
          lane(r),
          r.quantity + " × " + r.equipment,
          r.sailing ? r.sailing.vessel + " " + r.sailing.voyage : "—",
          r.sailing?.etd,
          r.sailing?.eta,
          [
            <Status value={r.stage} stage text={stageName(t, r.stage, r)} />,
            stageName(t, r.stage, r) || t(...stages[r.stage]),
          ],
          ...(compact
            ? []
            : [
                r.responsibility ? dutyOwner(t, r.responsibility) : member(r.owner),
                r.hbl,
                timestamp(r.updated_at),
              ]),
        ],
      )
    case "customers":
      return transform<Customer>(
        data,
        [
          customer,
          t("客户编号", "Customer ID"),
          t("联系人", "Contact"),
          t("电子邮箱", "Email"),
          t("电话", "Phone"),
          t("账期（天）", "Terms (days)"),
          t("票数", "Shipments"),
          state,
        ],
        (r) => [
          r.name,
          r.number,
          r.contact,
          r.email,
          r.phone,
          r.terms_days,
          r.shipment_count,
          status(r.active ? "active" : "off"),
        ],
      )
    case "consols":
      return transform<Consol>(
        data,
        [
          t("集运编号", "Consol"),
          vessel,
          route,
          carrier,
          t("主单号", "Master no."),
          t("截关日期", "Cut-off"),
          "ETD",
          "ETA",
          t("票数", "Jobs"),
        ],
        (r) => [
          r.number,
          r.vessel + " " + r.voyage,
          lane(r),
          r.carrier,
          r.mbl,
          r.cutoff,
          r.etd,
          r.eta,
          r.shipment_count,
        ],
      )
    case "quotes":
      return transform<Quote>(
        data,
        [
          t("报价编号", "Quote"),
          customer,
          route,
          carrier,
          equipment,
          t("总报价", "Sell total"),
          t("预计毛利", "Margin"),
          valid,
          state,
        ],
        (r) => [
          r.number,
          r.customer_snapshot.name,
          lane(r),
          r.carrier,
          r.quantity + " × " + r.equipment,
          totalText(r.totals, "sell"),
          totalText(r.totals, "margin"),
          r.valid_until,
          status(r.state),
        ],
      )
    case "containers":
      return transform<Box>(
        data,
        [t("箱号", "Container no."), job, t("箱型", "Equipment"), t("封号", "Seal"), state, updated],
        (r) => [
          r.code,
          r.shipment_number,
          r.equipment,
          r.seal,
          status(r.returned ? "returned" : "assigned"),
          timestamp(r.updated_at),
        ],
      )
    case "rates":
      return transform<Rate>(
        data,
        [
          t("运价编号", "Rate"),
          route,
          carrier,
          equipment,
          t("计费方式", "Basis"),
          t("运输天数", "Transit (days)"),
          t("买入单价", "Buy / unit"),
          t("销售单价", "Sell / unit"),
          t("生效日", "Valid from"),
          valid,
          state,
        ],
        (r) => [
          r.number,
          lane(r),
          r.carrier,
          r.equipment,
          nameOf(t, bases, r.basis),
          r.transit_days,
          r.currency + " " + money(r.buy, r.currency),
          r.currency + " " + money(r.sell, r.currency),
          r.valid_from,
          r.valid_until,
          status(
            !r.active
              ? "off"
              : r.valid_until < day()
                ? "expired"
                : r.valid_from > day()
                  ? "pending"
                  : "active",
          ),
        ],
      )
    case "charges":
      return transform<Charge>(
        data,
        [
          t("费用编号", "Charge"),
          t("收付", "Side"),
          t("业务", "Source"),
          t("项目", "Item"),
          t("往来单位", "Party"),
          t("金额", "Amount"),
          t("待核销余额", "Open balance"),
          due,
          state,
        ],
        (r) => [
          r.number,
          r.direction === "AR" ? t("应收", "AR") : t("应付", "AP"),
          r.shipment_number || r.origin?.number || t("独立服务", "Service"),
          r.item,
          r.party,
          r.currency + " " + money(r.amount, r.currency),
          r.state === "estimated" ? "—" : money(r.outstanding, r.currency),
          r.due_on,
          status(r.state === "invoiced" && r.due_on && r.due_on < day() ? "overdue" : r.state),
        ],
      )
    case "tasks":
      return transform<Task>(
        data,
        [
          t("任务", "Task"),
          job,
          owner,
          t("经办团队", "Handling team"),
          due,
          t("优先级", "Priority"),
          state,
          updated,
        ],
        (r) => [
          r.title,
          r.shipment_number,
          r.responsibility ? dutyOwner(t, r.responsibility) : member(r.owner),
          r.team_name,
          r.target_at ? timestamp(r.target_at) : r.due_on,
          r.priority === "high" ? t("紧急", "High") : t("普通", "Normal"),
          status(
            r.completed_at
              ? "done"
              : (r.target_at ? Date.parse(r.target_at) < Date.now() : r.due_on < day())
                ? "overdue"
                : "todo",
          ),
          timestamp(r.updated_at),
        ],
      )
    case "rules":
      return transform<Rule>(
        data,
        [
          t("任务模板", "Task template"),
          t("触发节点", "Trigger"),
          t("偏移天数", "Day offset"),
          owner,
          state,
        ],
        (r) => [
          r.title,
          t(...stages[r.stage]),
          r.offset_days,
          r.team_name
            ? r.team_name + (r.auto_assign ? t(" · 自动分派", " · Automatic") : "")
            : r.owner
              ? member(r.owner)
              : t("跟随业务", "Shipment owner"),
          status(r.active ? "active" : "off"),
        ],
      )
    case "inbox":
      return transform<Mail>(
        data,
        [
          t("委托主题", "Subject"),
          t("发件人", "Sender"),
          route,
          t("附件", "Files"),
          state,
          t("收件时间", "Received"),
        ],
        (r) => [
          r.subject,
          r.sender,
          r.fields.origin && r.fields.destination ? r.fields.origin + " → " + r.fields.destination : "",
          r.attachments.length,
          status(r.state),
          timestamp(r.created_at),
        ],
      )
    case "documents":
      return transform<Doc>(
        data,
        [
          t("文件", "Document"),
          t("类型", "Type"),
          job,
          t("单证号", "Document ID"),
          state,
          t("上传时间", "Uploaded"),
        ],
        (r) => [
          r.filename,
          t(...documents[r.kind]),
          r.shipment_number,
          r.number,
          status(r.archived_reason ? "archived" : r.reviewed_by ? "verified" : "pending"),
          timestamp(r.created_at),
        ],
      )
    case "audit":
      return transform<EventRow>(
        data,
        [
          t("时间", "Time"),
          t("操作人", "Actor"),
          t("资源", "Object"),
          t("操作", "Event"),
          t("关联记录", "Reference"),
        ],
        (r) => [timestamp(r.created_at), r.actor, r.resource, r.action, r.label],
      )
  }
}

// Preserve a single table and a single set of links. On narrow screens,
// keep each record's identifying fields and status visible, then disclose
// the remaining columns in place. Indices follow grid() above.
const summaryFields: Record<Kind, { badge?: number; show: number[] }> = {
  shipments: { badge: 7, show: [1, 2, 6] },
  consols: { show: [1, 2, 6, 7] },
  customers: { badge: 7, show: [1, 2, 4] },
  rates: { badge: 10, show: [1, 2, 3, 7, 9] },
  quotes: { badge: 8, show: [1, 2, 5, 7] },
  charges: { badge: 8, show: [1, 2, 3, 4, 5, 6] },
  containers: { badge: 4, show: [1, 2] },
  tasks: { badge: 6, show: [1, 2, 4, 5] },
  rules: { badge: 4, show: [1, 3] },
  inbox: { badge: 4, show: [1, 2, 5] },
  documents: { badge: 4, show: [1, 2, 3] },
  audit: { show: [1, 3, 4] },
}

export function RecordsTable({
  kind,
  rows,
  compact = false,
}: {
  kind: Kind
  rows: AnyRow[]
  compact?: boolean
}) {
  const { t } = useLang(),
    { members } = useApp()
  const navigate = useNavigate()
  const desk = useListDesk()
  const selecting = desk?.active && desk.view.kind === kind && !compact && records.includes(kind)
  const [expanded, set] = useState<number[]>([])
  const { badge, show } = summaryFields[kind]
  if (!rows.length) return <Empty>{t("没有符合条件的记录", "No matching records")}</Empty>
  const data = grid(kind, rows, t, members, compact)
  return (
    <div className="table-wrap record-width">
      <table className={"records " + (compact ? "compact-table" : "")}>
        <thead>
          <tr>
            {data.headers.map((h, i) => (
              <th key={i}>{h}</th>
            ))}
            <th aria-label={t("查看", "Open")} />
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row) => {
            const url = "/" + kind + "/" + row.id
            const shown = expanded.includes(row.id)
            return (
              <tr
                key={row.id}
                data-expanded={shown}
                data-marked={
                  !!(selecting && desk?.view.highlight?.some((v) => v.kind === kind && v.id === row.id))
                }
                data-picked={
                  !!(selecting && desk?.view.selected?.some((v) => v.kind === kind && v.id === row.id))
                }
                onClick={(e) => {
                  if (
                    !(e.target as Element).closest("a,button,input") &&
                    !window.getSelection()?.toString()
                  )
                    navigate(url)
                }}
              >
                {row.cells.map((cell, i) => {
                  const txt = Array.isArray(cell) ? cell[1] : cell
                  return (
                    <td
                      key={i}
                      title={String(txt ?? "")}
                      data-col={data.headers[i]}
                      data-summary={
                        i === 0 ? "title" : i === badge ? "status" : show.includes(i) ? "main" : "extra"
                      }
                    >
                      {i === 0 ? (
                        <>
                          {selecting && desk && (
                            <input
                              type="checkbox"
                              className="pf-pick"
                              aria-label={t("选中 ", "Select ") + String(txt)}
                              checked={
                                desk.view.selected?.some((v) => v.kind === kind && v.id === row.id) ||
                                false
                              }
                              onChange={() =>
                                desk.select({
                                  kind,
                                  id: row.id,
                                  version: rows.find((r) => r.id === row.id)?.version,
                                })
                              }
                            />
                          )}
                          <Link to={url}>{String(txt)}</Link>
                        </>
                      ) : Array.isArray(cell) ? (
                        cell[0]
                      ) : txt === "" || txt == null ? (
                        "—"
                      ) : (
                        txt
                      )}
                    </td>
                  )
                })}
                <td className="record-more">
                  <ArrowRight size={14} />
                  <button
                    type="button"
                    className="icon"
                    aria-label={
                      (shown ? t("收起 ", "Collapse ") : t("展开 ", "Expand ")) + String(row.cells[0])
                    }
                    aria-expanded={shown}
                    onClick={() =>
                      set((ids) => (shown ? ids.filter((x) => x !== row.id) : [...ids, row.id]))
                    }
                  >
                    <ChevronDown size={16} />
                  </button>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function Related({
  kind,
  filters = {},
  limit = 15,
  compact = false,
}: {
  kind: Kind
  filters?: Draft
  limit?: number
  compact?: boolean
}) {
  const [page, set] = useState(1)
  const result = useQuery<Page<AnyRow>>(kind + "?" + queryString({ ...filters, page, limit }))
  if (!result.data) return <Load {...result} />
  return (
    <>
      <RecordsTable rows={result.data.results} kind={kind} compact={compact} />
      {!compact && result.data.count > limit && (
        <Pager total={result.data.count} page={page} limit={limit} onPage={set} />
      )}
    </>
  )
}

export const subtitles: Record<Kind, [string, string]> = {
  inbox: [
    "导入邮件或粘贴委托，复核货物信息后生成报价。",
    "Import email or paste an enquiry, review and quote.",
  ],
  customers: [
    "管理往来单位、网点、常用货品与约定账期。",
    "Manage organisations, locations, saved cargo and payment terms.",
  ],
  rates: [
    "按原币每柜计价，优先显示同币种较低买价。",
    "Rates per container, sorted by currency and cost.",
  ],
  shipments: [
    "跟踪不同运输方式、业务方向的作业进度与单证。",
    "Track shipments, documents and handovers across modes.",
  ],
  consols: [
    "按运输方式、班次和主运单组织同线路业务。",
    "Group shipments by mode, departure and master transport document.",
  ],
  containers: ["查看箱号、封号和关联业务，签收后登记还柜。", "Manage equipment, seals and returns."],
  quotes: [
    "审批报价，登记客户确认后生成单票与预估费用。",
    "Approve prices and convert accepted offers to jobs.",
  ],
  documents: [
    "按单票归档原件，复核识别字段与跨单证差异。",
    "Review original files and compare fields by shipment.",
  ],
  tasks: ["跟进手动创建和运输节点自动触发的任务。", "Follow up assigned work and milestone tasks."],
  rules: [
    "单票进入指定节点时，按规则创建任务，截止日按节点日期偏移。",
    "Create tasks at a milestone with a relative due date.",
  ],
  charges: [
    "登记业务费用、账单与实际收付，按原币核销。",
    "Record estimates, bill references and payments in original currency.",
  ],
  audit: ["查看团队变更记录与审批依据。", "Review business changes and approvals."],
}
function filters(kind: Kind, t: T): [string, string, string[]][] {
  const state = t("状态", "Status")
  switch (kind) {
    case "shipments":
      return [
        ["stage", t("运输阶段", "Stage"), Object.keys(stages)],
        ["open", state, ["1"]],
      ]
    case "customers":
    case "rules":
      return [["active", state, ["true", "false"]]]
    case "rates":
      return [["current", t("有效性", "Validity"), ["1"]]]
    case "inbox":
      return [["state", state, ["new", "reviewed", "quoted", "won", "archived"]]]
    case "quotes":
      return [["state", state, ["draft", "approved", "rejected", "won", "void"]]]
    case "documents":
      return [["state", state, ["pending", "verified", "archived"]]]
    case "tasks":
      return [
        ["open", state, ["true", "false"]],
        ["priority", t("优先级", "Priority"), ["high", "normal"]],
      ]
    case "containers":
      return [["returned", state, ["true", "false"]]]
    case "charges":
      return [
        ["direction", t("收付", "Side"), ["AR", "AP"]],
        ["state", state, ["estimated", "invoiced", "paid", "void"]],
        ["overdue", t("账期", "Due"), ["1"]],
      ]
    default:
      return []
  }
}
function filterName(kind: Kind, key: string, value: string, t: T) {
  if (key === "stage") return t(...stages[value])
  if (key === "active") return value === "true" ? t("启用", "Active") : t("停用", "Inactive")
  if (key === "returned") return t(...states[value === "true" ? "returned" : "assigned"])
  if (key === "open" && kind === "tasks") return t(...states[value === "true" ? "todo" : "done"])
  if (key === "open") return t("仅活跃", "Open only")
  if (key === "current") return t("当前生效", "Valid today")
  if (key === "overdue") return t("仅逾期", "Overdue")
  if (value === "normal") return t("普通", "Normal")
  if (value === "AR") return t("应收", "Receivables")
  if (value === "AP") return t("应付", "Payables")
  return t(...states[value])
}

function csvValue(value: Cell) {
  const raw = String((Array.isArray(value) ? value[1] : value) ?? "")
  const safe = /^[\s\u0000-\u001f]*[=+@-]/.test(raw) ? "'" + raw : raw
  return '"' + safe.replaceAll('"', '""') + '"'
}
function Export({ kind, filters, pending }: { kind: Kind; filters: Draft; pending: boolean }) {
  const { api, members, notice } = useApp(),
    { t } = useLang()
  const [busy, toggle] = useState(false)
  async function run() {
    toggle(true)
    try {
      const rows: AnyRow[] = []
      let pages = 1
      for (let page = 1; page <= pages; page++) {
        const data = await api<Page<AnyRow>>(kind + "?" + queryString({ ...filters, limit: 150, page }))
        if (data.count > 10000)
          throw Error(t("导出上限为一万条，请缩小筛选范围。", "Filter down to 10,000 records or less."))
        pages = Math.ceil(data.count / 150)
        rows.push(...data.results)
        if (
          (page === pages && rows.length !== data.count) ||
          new Set(rows.map((r) => r.id)).size !== rows.length
        )
          throw Error(t("数据已变更，请重新导出。", "Data changed. Retry export."))
      }
      const table = grid(kind, rows, t, members, false)
      const lines = [table.headers, ...table.rows.map((r) => r.cells)]
      saveBlob(
        new Blob(["\uFEFF" + lines.map((row) => row.map(csvValue).join(",")).join("\r\n")], {
          type: "text/csv;charset=utf-8;",
        }),
        kind + "-" + day() + ".csv",
      )
    } catch (e) {
      notice((e as Error).message, true)
    } finally {
      toggle(false)
    }
  }
  return (
    <button className="btn" disabled={busy || pending} onClick={run}>
      {busy ? <Spinner /> : <Download size={16} />}
      {t("导出 CSV", "Export CSV")}
    </button>
  )
}

export function Collection({ kind }: { kind: Kind }) {
  const { t } = useLang(),
    { open, workspace, members } = useApp()
  const [params, set] = useSearchParams()
  const search = params.get("q") || ""
  const [input, change] = useState(search)
  const term = useDebounced(input)
  const page = Math.max(1, Number.parseInt(params.get("page") || "1") || 1)
  function update(key: string, value: string, replace = false) {
    const p = new URLSearchParams(params)
    if (key !== "page") p.delete("page")
    if (value) p.set(key, value)
    else p.delete(key)
    set(p, { replace })
  }
  useEffect(() => {
    change(search)
  }, [search])
  useEffect(() => {
    if (term !== search && term === input) update("q", term, true)
  }, [term])
  const pending = input !== search
  const response = useQuery<Page<AnyRow>>(pending ? null : kind + "?" + params.toString())
  const data = !pending && !response.loading ? response.data : undefined
  const showRows = useListDesk()?.showRows
  useEffect(() => {
    if (showRows && records.includes(kind) && data)
      showRows(
        kind,
        data.results.slice(0, 100).map((r) => ({ kind, id: r.id, version: r.version })),
      )
  }, [showRows, kind, data])
  const action =
    kind === "documents"
      ? t("上传单证", "Upload document")
      : kind === "inbox"
        ? t("导入委托", "Import enquiry")
        : t("新建", "New ") + t(...nouns[kind])
  const options = filters(kind, t)
  return (
    <>
      <Heading
        title={t(...labels[kind])}
        subtitle={t(...subtitles[kind])}
        actions={
          <>
            {["tasks", "rules"].includes(kind) && leads.includes(workspace.role) && (
              <Link className="btn" to="/teamwork">
                {t("团队分派", "Team assignments")}
              </Link>
            )}
            {kind === "quotes" && (
              <Link className="btn" to="/pipeline">
                {t("销售机会", "Opportunities")}
              </Link>
            )}
            {kind === "customers" && (
              <Link className="btn" to="/directory/sites">
                {t("网点与货品", "Sites and commodities")}
              </Link>
            )}
            {kind === "rates" &&
              (writers.rates.includes(workspace.role) || workspace.role === "auditor") && (
                <BatchButton />
              )}
            {(kind === "customers" || kind === "rates") && writers[kind].includes(workspace.role) && (
              <ImportButton kind={kind} />
            )}
            {kind === "shipments" && (ops.includes(workspace.role) || workspace.role === "auditor") && (
              <Link className="btn" to="/opening-shipments">
                {t("在办交接", "Cutover")}
              </Link>
            )}
            <Export kind={kind} filters={Object.fromEntries(params)} pending={!data} />
            {writers[kind].includes(workspace.role) && (
              <Add onClick={() => open({ kind })}>{action}</Add>
            )}
          </>
        }
      />
      {kind === "charges" && <LedgerNav />}
      <section className="card">
        <div className="filters">
          <label className="find">
            <Search size={16} />
            <input
              value={input}
              maxLength={120}
              aria-label={t("搜索", "Search ") + t(...labels[kind])}
              placeholder={t("搜索", "Search ") + t(...labels[kind])}
              onChange={(e) => change(e.target.value)}
            />
          </label>
          {options.map(([key, label, values]) => (
            <select
              className="short"
              aria-label={label}
              key={key}
              value={params.get(key) || ""}
              onChange={(e) => update(key, e.target.value)}
            >
              <option value="">{t("全部", "All ") + label}</option>
              {values.map((v) => (
                <option value={v} key={v}>
                  {filterName(kind, key, v, t)}
                </option>
              ))}
            </select>
          ))}
          {["tasks", "shipments"].includes(kind) && (
            <select
              aria-label={t("负责人", "Assignee")}
              className="short"
              value={params.get("owner") || ""}
              onChange={(e) => update("owner", e.target.value)}
            >
              <option value="">{t("全部负责人", "All assignees")}</option>
              {members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          )}
          {["rates", "consols", "shipments", "quotes"].includes(kind) &&
            [
              ["mode", t("运输方式", "Mode"), modes] as const,
              ["direction", t("业务方向", "Direction"), directions] as const,
              ["category", t("货物类型", "Cargo"), categories] as const,
            ].map(([key, label, list]) =>
              kind === "consols" && key === "category" ? null : (
                <select
                  key={key}
                  aria-label={label}
                  className="short"
                  value={params.get(key) || ""}
                  onChange={(e) => update(key, e.target.value)}
                >
                  <option value="">{t("全部", "All ") + label}</option>
                  {Object.keys(list).map((k) => (
                    <option key={k} value={k}>
                      {nameOf(t, list, k)}
                    </option>
                  ))}
                </select>
              ),
            )}
          {["rates", "consols", "shipments"].includes(kind) && (
            <PortFilters params={params} update={update} />
          )}
          {[...params.keys()].some((k) => k !== "page") && (
            <button
              className="plain link"
              onClick={() => {
                change("")
                set({})
              }}
            >
              <X size={14} />
              {t("重置", "Reset")}
            </button>
          )}
        </div>
        {data ? (
          <>
            <RecordsTable rows={data.results} kind={kind} />
            <Pager total={data.count} onPage={(p) => update("page", String(p))} page={page} />
          </>
        ) : response.error && page > 1 ? (
          <Empty
            action={
              <button className="btn" onClick={() => update("page", "1")}>
                {t("返回首页", "First page")}
              </button>
            }
          >
            {response.error}
          </Empty>
        ) : (
          <Load {...response} />
        )}
      </section>
    </>
  )
}

function PortFilters({
  params,
  update,
}: {
  params: URLSearchParams
  update: (key: string, value: string) => void
}) {
  const { ports } = useApp(),
    { lang, t } = useLang()
  return (
    <>
      {["origin", "destination"].map((key, i) => {
        const value = params.get(key) || ""
        const text = i ? t("目的地", "Destination") : t("起运地", "Origin")
        return (
          <select
            className="short"
            key={key}
            aria-label={text}
            value={value}
            onChange={(e) => update(key, e.target.value)}
          >
            <option value="">{text}</option>
            {value && !ports[value] && <option>{value}</option>}
            {Object.entries(ports).map(([k, port]) => (
              <option key={k} value={k}>
                {port[lang]} · {k}
              </option>
            ))}
          </select>
        )
      })}
    </>
  )
}
