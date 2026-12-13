// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Search } from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "../api"
import { day, finance, money } from "../labels"
import type { Charge, Page } from "../types"
import { Empty, Heading, Load, Pager } from "../ui"
import { LedgerNav } from "../ledgerNav"
import { useLedgerQuery } from "./filter"
import { Accrue, CostDetails, Follow, type Accrual } from "./accrualForms"
import { amount } from "./data"
import "./billing.css"
type Costs = Page<Accrual> & {
  totals: Record<
    string,
    { open: string; overdue: string; variance: string; cleared: string; released: string }
  >
}
function toggle<T extends { id: number }>(list: T[], item: T, pick: boolean) {
  return pick ? [...list, item] : list.filter((x) => x.id !== item.id)
}
export default function Accruals() {
  const { t } = useLang(),
    { workspace, refresh } = useApp()
  const { params, filter, update, q, query, page } = useLedgerQuery()
  const can = finance.includes(workspace.role)
  const view = params.get("state") || "open"
  const adding = view === "new" && can
  const at = params.get("as_of") || day()
  const live = at === day()
  const shared = {
    page,
    q: query,
    shipment: params.get("shipment"),
    charge: params.get("charge"),
    party: params.get("party"),
  }
  const records = useQuery<Costs>(
    adding ? null : "accruals?" + queryString({ ...shared, as_of: at, state: view }),
  )
  const costs = useQuery<Page<Charge>>(
    adding ? "charges?" + queryString({ ...shared, unaccrued: 1 }) : null,
  )
  const [fees, pick] = useState<Charge[]>([])
  const [selected, choose] = useState<Accrual[]>([])
  const [details, open] = useState<Accrual>()
  const [show, set] = useState(false)
  const reset = () => {
    pick([])
    choose([])
    open(undefined)
    set(false)
  }
  const done = () => {
    reset()
    refresh()
    if (adding) update({})
  }
  const count = adding ? fees.length : selected.length
  const action = adding ? t("计提成本", "Accrue") : t("跟进供应商", "Request invoices")
  const tabs = [
    ["open", t("待收单", "Awaiting invoice")],
    ["overdue", t("已逾期", "Overdue")],
    ["cleared", t("已结清", "Cleared")],
    ["released", t("已撤回", "Released")],
    ["all", t("全部预提", "All accruals")],
  ]
  const payload = records.data
  const all = adding ? costs.data : payload
  const labels = Object.fromEntries(tabs)
  const heads = adding
    ? [
        t("待计提费用", "Charge"),
        t("供应商", "Supplier"),
        t("单票", "Shipment"),
        t("服务", "Service"),
        t("预估金额", "Estimate"),
      ]
    : [
        t("成本预提", "Accrual"),
        t("供应商 / 服务", "Supplier / Service"),
        t("单票 / 费用", "Shipment / Charge"),
        t("服务日期", "Service date"),
        t("跟进 / 结清日", "Follow-up / Closed"),
        t("状态", "State"),
        t("预提成本", "Accrual"),
        t("实际差额", "Variance"),
      ]
  return (
    <div className="bill-page">
      <Heading
        title={t("成本预提", "Job accruals")}
        subtitle={t(
          "追踪已经发生、仍待收单的服务，按实际账单结清。",
          "Track services received and clear accruals when the supplier bill is posted.",
        )}
        actions={
          can &&
          (adding ? (
            <Link className="btn" to="/accruals" onClick={reset}>
              {t("返回待收单", "Back to accruals")}
            </Link>
          ) : (
            <button
              className="btn primary"
              onClick={() => {
                reset()
                update({ state: "new" })
              }}
            >
              {t("新增预提", "New accrual")}
            </button>
          ))
        }
      />
      <LedgerNav />
      {!!count && (
        <div className="bill-cart">
          <b>{adding ? t("已选待计提费用", "Unbilled charges") : selected[0]?.party}</b>
          <div className="actions">
            <button className="btn" onClick={reset}>
              {t("清空选择", "Clear")}
            </button>
            <button className="btn primary" onClick={() => set(true)}>
              {action} · {count}
            </button>
          </div>
          {show &&
            (adding ? (
              <Accrue fees={fees} close={() => set(false)} done={done} />
            ) : (
              <Follow records={selected} close={() => set(false)} done={done} />
            ))}
        </div>
      )}
      <section className="card">
        {!adding && (
          <div className="bill-tabs">
            {tabs.map(([k, label]) => (
              <button
                key={k}
                aria-pressed={view === k}
                onClick={() => {
                  reset()
                  filter("state", k)
                }}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        <div className="card-header">
          {adding && <h2>{t("选择已发生的服务", "Choose services received")}</h2>}
          <label className="find">
            <Search size={16} />
            <input
              aria-label={t("查找预提", "Search costs")}
              type="search"
              value={q}
              placeholder={t("供应商、单票号、费用", "Supplier, job, charge")}
              onChange={(e) => filter("q", e.target.value)}
            />
          </label>
          <div className="actions">
            {!adding && (
              <label className="cost-date">
                {t("截至", "As of")}
                <input
                  type="date"
                  value={at}
                  max={day()}
                  onChange={(e) => {
                    reset()
                    filter("as_of", e.target.value)
                  }}
                />
              </label>
            )}
            {(q || !live || shared.party || shared.shipment || shared.charge) && (
              <button
                className="link"
                onClick={() => {
                  reset()
                  update({ state: view })
                }}
              >
                {t("清除筛选", "Clear filters")}
              </button>
            )}
          </div>
        </div>
        {payload &&
          Object.entries(payload.totals).map(([code, v]) => (
            <div key={code} className="cost-totals">
              <b>{code}</b>
              {["all", "open", "overdue"].includes(view) && (
                <>
                  {t("待收单", "Open")} <strong>{money(v.open, code)}</strong>
                  {t("其中逾期", "Overdue")} <strong>{money(v.overdue, code)}</strong>
                </>
              )}
              {["all", "cleared"].includes(view) && (
                <>
                  {t("已结清", "Cleared")} <strong>{money(v.cleared, code)}</strong>
                  {t("实际差额", "Variance")} <strong>{money(v.variance, code)}</strong>
                </>
              )}
              {["all", "released"].includes(view) && (
                <>
                  {t("已撤回", "Released")} <strong>{money(v.released, code)}</strong>
                </>
              )}
            </div>
          ))}
        {!all ? (
          <Load {...(adding ? costs : records)} />
        ) : !all.count ? (
          <Empty>
            {adding
              ? t("没有可以计提的应付预估", "No unbilled estimates to accrue")
              : t("当前没有符合条件的预提", "No accruals match this view")}
          </Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {heads.map((h, i) => (
                    <th key={i} className={i >= (adding ? 4 : 6) ? "numeric" : ""}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {costs.data?.results.map((x) => {
                  const checked = fees.some((f) => f.id === x.id)
                  return (
                    <tr key={x.id}>
                      <td>
                        <input
                          className="bill-pickbox"
                          type="checkbox"
                          aria-label={t("选择费用", "Choose charge") + " " + x.number}
                          checked={checked}
                          disabled={!checked && fees.length >= 100}
                          onChange={(e) => pick(toggle(fees, x, e.target.checked))}
                        />
                        <Link className="link" to={"/charges/" + x.id}>
                          {x.number}
                        </Link>
                      </td>
                      <td>{x.party}</td>
                      <td>
                        <Link className="link" to={"/shipments/" + x.shipment + "?tab=charges"}>
                          {x.shipment_number}
                        </Link>
                      </td>
                      <td>{x.item}</td>
                      <td className="numeric">{amount(x.amount, x.currency)}</td>
                    </tr>
                  )
                })}
                {payload?.results.map((x) => {
                  const checked = selected.some((f) => f.id === x.id)
                  const allowed =
                    !selected.length ||
                    (selected[0].party === x.party && selected[0].currency === x.currency)
                  return (
                    <tr key={x.id}>
                      <td>
                        {live && can && x.actual_state === "open" && (
                          <input
                            className="bill-pickbox"
                            type="checkbox"
                            aria-label={t("跟进", "Follow up") + " " + x.number}
                            checked={checked}
                            disabled={!checked && (!allowed || count >= 100)}
                            onChange={(e) => choose(toggle(selected, x, e.target.checked))}
                          />
                        )}
                        <button className="link" onClick={() => open(x)}>
                          {x.number}
                        </button>
                      </td>
                      <td>
                        {x.party}
                        <small>{x.item}</small>
                      </td>
                      <td>
                        <Link className="link" to={"/shipments/" + x.shipment + "?tab=charges"}>
                          {x.job}
                        </Link>
                        <small>
                          <Link className="link" to={"/charges/" + x.charge}>
                            {x.charge_number}
                          </Link>
                        </small>
                      </td>
                      <td>{x.service_on}</td>
                      <td>
                        {x.closed_on || x.due_on}
                        <small>{x.invoice || x.contacts.at(-1)?.actor || x.actor}</small>
                      </td>
                      <td>
                        <span
                          className={
                            "bill-tag " + (x.overdue ? "review" : x.state === "cleared" ? "issued" : "")
                          }
                        >
                          {labels[x.overdue ? "overdue" : x.state]}
                        </span>
                      </td>
                      <td className="numeric">{amount(x.amount, x.currency)}</td>
                      <td className="numeric">{x.variance ? money(x.variance, x.currency) : "—"}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {all && <Pager page={page} total={all.count} onPage={(p) => filter("page", p)} />}
      </section>
      {details && (
        <CostDetails record={details} current={live} close={() => open(undefined)} done={done} />
      )}
    </div>
  )
}
