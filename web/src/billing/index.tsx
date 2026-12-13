// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useStrip, moveOnStrip } from "../navigation"
import { Cash, compatible } from "./cash"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { ArrowRight, FilePlus2, FilterX, Search } from "lucide-react"
import { queryString, useApp, useDebounced, useLang, useQuery } from "../api"
import { day, finance, money } from "../labels"
import type { Page } from "../types"
import { Empty, Heading, Load, Pager } from "../ui"
import { LedgerNav } from "../ledgerNav"
import { amount, side, states, type Summary, type Bill } from "./data"
import { Composer } from "./compose"
import { BillDetails } from "./detail"
import "./billing.css"

import { Tag } from "./tag"

function BillList() {
  const { t } = useLang(),
    { workspace } = useApp()
  const [selected, choose] = useState<Summary[]>([])
  const [cash, apply] = useState<"request" | "cash">()
  const [params, update] = useSearchParams()
  const page = Number(params.get("page")) || 1
  const q = params.get("q") || ""
  const query = useDebounced(q)
  const view = params.get("view") || ""
  const values = states(t)
  const dir = params.get("direction") || ""
  const filter = (key: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(key, v)
    else p.delete(key)
    if (key !== "page") p.delete("page")
    update(p, { replace: true })
  }
  const bills = useQuery<Page<Summary>>(
    "bills?" +
      queryString({
        page,
        direction: dir,
        shipment: params.get("shipment"),
        party: params.get("party"),
        q: query,
        state: values[view] ? view : "",
        pending: view === "pending" ? 1 : "",
        open: view === "open" ? 1 : "",
        overdue: view === "overdue" ? 1 : "",
        mine: view === "mine" ? 1 : "",
      }),
  )
  const can = finance.includes(workspace.role)
  const show = query === q && !bills.loading ? bills.data : undefined
  const views = useStrip<HTMLDivElement>(workspace.role + "-" + view)
  const list = [
    ["", t("全部账单", "All bills")],
    ...(can ? [["pending", t("待我复核", "My reviews")]] : []),
    ["draft", values.draft],
    ["open", t("未结清", "Outstanding")],
    ["overdue", t("逾期", "Overdue")],
    ["held", t("异议", "Disputes")],
  ]
  return (
    <div className="bill-page">
      <Heading
        title={t("账单管理", "Freight bills")}
        subtitle={t(
          "按往来单位合并多票费用，跟踪审批与收付款。",
          "Combine charges across shipments and follow them through settlement.",
        )}
        actions={
          can && (
            <Link
              className="btn primary"
              to={"/bills/new" + (params.has("shipment") ? "?shipment=" + params.get("shipment") : "")}
            >
              <FilePlus2 size={17} />
              {t("新建账单", "New bill")}
            </Link>
          )
        }
      />
      <LedgerNav />
      {can && selected.length > 0 && (
        <div className="bill-cart">
          <div>
            <b>{selected[0].party}</b> · {selected[0].direction} · {selected[0].currency}
          </div>
          <div className="actions">
            <button type="button" className="btn" onClick={() => choose([])}>
              {t("清空选择", "Clear")}
            </button>
            {selected[0].direction === "AP" && (
              <button className="btn primary" onClick={() => apply("request")}>
                {t("申请付款", "Request payment")} · {selected.length}
              </button>
            )}
            {!(selected[0].direction === "AP" && workspace.payment_review) && (
              <button
                type="button"
                className={selected[0].direction === "AP" ? "btn" : "btn primary"}
                onClick={() => apply("cash")}
              >
                {t("按账单核销", "Apply by bill")} · {selected.length}
              </button>
            )}
          </div>
          {cash && <Cash bills={selected} request={cash === "request"} close={() => apply(undefined)} />}
        </div>
      )}
      <section className="card">
        <div className="bill-tabs" ref={views.ref} onKeyDown={moveOnStrip}>
          {list.map(([key, text]) => (
            <button key={key} aria-pressed={view === key} onClick={() => filter("view", key)}>
              {text}
            </button>
          ))}
        </div>
        <div className="card-header">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              aria-label={t("查找账单", "Search bills")}
              placeholder={t("账单、往来单位、单票号", "Bill, party, shipment")}
              value={q}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
          <div className="actions">
            <select
              aria-label={t("收付方向", "Side")}
              value={dir}
              onChange={(e) => filter("direction", e.target.value)}
            >
              <option value="">{t("应收和应付", "Both sides")}</option>
              {["AR", "AP"].map((k) => (
                <option value={k} key={k}>
                  {side(k, t)}
                </option>
              ))}
            </select>
            <select
              aria-label={t("筛选账单", "Bill filter")}
              value={view}
              onChange={(e) => filter("view", e.target.value)}
            >
              {[
                ...list,
                ...Object.entries(values).filter(([k]) => !list.some(([v]) => v === k)),
                ["mine", t("我经办的", "My bills")],
              ].map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            {params.size > 0 && (
              <button className="icon" title={t("清除筛选", "Clear filters")} onClick={() => update({})}>
                <FilterX />
              </button>
            )}
          </div>
        </div>
        {params.has("shipment") && (
          <Link className="bill-scope" to={"/shipments/" + params.get("shipment") + "?tab=charges"}>
            {t("仅当前单票的关联账单", "Filtered by shipment")} <ArrowRight size={14} />
          </Link>
        )}
        {params.has("party") && <div className="bill-scope">{params.get("party")}</div>}
        {bills.error || !show ? (
          <Load {...bills} />
        ) : (
          <>
            {!show.results.length ? (
              <Empty
                action={
                  can && !params.size ? (
                    <Link className="link" to="/bills/new">
                      {t("从待组单费用开始", "Start with unbilled charges")} →
                    </Link>
                  ) : null
                }
              >
                {params.size
                  ? t("当前筛选下没有账单", "No matches for these filters")
                  : t("尚未制作业务账单", "No freight bills yet")}
              </Empty>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {[
                        t("账单号", "Bill"),
                        t("往来单位", "Counterparty"),
                        t("状态", "Status"),
                        t("账单日", "Issue date"),
                        t("到期日", "Due"),
                        t("含税金额", "Gross"),
                        t("未结", "Balance"),
                        t("经办人", "Prepared by"),
                      ].map((h, i) => (
                        <th key={h} className={i === 5 || i === 6 ? "numeric" : ""}>
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {show.results.map((b) => (
                      <tr key={b.id}>
                        <td>
                          {can && b.state === "issued" && Number(b.balance) > 0 && (
                            <input
                              type="checkbox"
                              aria-label={t("核销", "Apply") + " " + b.number}
                              className="bill-pickbox"
                              checked={selected.some((x) => x.id === b.id)}
                              disabled={!!selected.length && !compatible(selected[0], b)}
                              onChange={(e) =>
                                choose(
                                  e.target.checked
                                    ? [...selected, b]
                                    : selected.filter((x) => x.id !== b.id),
                                )
                              }
                            />
                          )}
                          <Link to={"/bills/" + b.id} className="link">
                            {b.number}
                          </Link>
                          <small>{b.reference === b.number ? side(b.direction, t) : b.reference}</small>
                        </td>
                        <td>
                          <Link to={"/bills/" + b.id} className="strong">
                            {b.party}
                          </Link>
                          <small>
                            {b.direction} · {b.jobs} {t("票", "jobs")} / {b.items} {t("项", "items")}
                          </small>
                        </td>
                        <td>
                          <Tag bill={b} />
                        </td>
                        <td>{b.issue_on}</td>
                        <td className={b.due_on < day() && Number(b.balance) ? "negative" : ""}>
                          {b.due_on}
                        </td>
                        <td className="numeric strong">{amount(b.amount, b.currency)}</td>
                        <td className="numeric">{b.approved_at ? money(b.balance, b.currency) : "—"}</td>
                        <td>{b.preparer}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Pager total={show.count} page={page} onPage={(n) => filter("page", String(n))} />
          </>
        )}
      </section>
    </div>
  )
}

export default function Billing() {
  const { id, mode } = useParams()
  const { workspace } = useApp()
  const detail = useQuery<Bill>(id && /^\d+$/.test(id) ? "bills/" + id : null)
  const navigate = useNavigate()
  const [p] = useSearchParams()
  const can = finance.includes(workspace.role)
  if (!id) return <BillList />
  if (id === "new" && can) return <Composer key={p.toString()} />
  if (detail.error || (detail.loading && !detail.data)) return <Load {...detail} />
  const bill = detail.data
  if (!bill)
    return (
      <Empty
        action={
          <button className="btn" onClick={() => navigate("/bills")}>
            ←
          </button>
        }
      />
    )
  if (mode === "edit" && can && ["draft", "returned"].includes(bill.state))
    return <Composer seed={bill} key={String(bill.id)} />
  return <BillDetails bill={bill} key={bill.id + ":" + bill.version} />
}
