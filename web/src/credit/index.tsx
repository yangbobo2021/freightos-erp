// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Search } from "lucide-react"
import { Link, useParams } from "react-router-dom"
import { useApp, useLang, useQuery, queryString } from "../api"
import { Heading, Load, Empty, DetailList, Pager, Flag } from "../ui"
import { finance, leads, timestamp } from "../labels"
import type { Page, Customer } from "../types"
import { LedgerNav } from "../ledgerNav"
import { Card } from "../panels"
import { amount } from "../billing/data"
import { useLedgerQuery } from "../billing/filter"
import {
  actions,
  states,
  gates,
  kinds,
  reasons,
  type Policy,
  type Credit as Record,
  type Line,
  type Action,
} from "./data"
import { CreditForm } from "./form"
import "../billing/billing.css"

function Index() {
  const { t } = useLang(),
    { workspace } = useApp()
  const { params, filter, page, query, q } = useLedgerQuery()
  const view = params.get("view") || "live"
  const customer = params.get("customer")
  const selected = useQuery<Customer>(customer ? "customers/" + customer : null)
  const [newRule, set] = useState(false)
  const can = finance.includes(workspace.role)
  const data = useQuery<Page<Record>>(
    "credit-controls?" +
      queryString({
        customer,
        page,
        q: query,
        live: view === "live" ? 1 : "",
        pending: view === "pending" ? 1 : "",
        state: view === "review" ? "review" : "",
        kind: view === "exception" ? "exception" : "",
      }),
  )
  const tabs = [
    ["live", t("生效条件", "Active terms")],
    ...(can ? [["pending", t("待我复核", "My reviews")]] : []),
    ["review", t("全部待审", "All pending")],
    ["exception", t("单票例外", "Job exceptions")],
    ["all", t("全部记录", "All revisions")],
  ]
  return (
    <>
      <Heading
        title={t("客户授信", "Credit control")}
        back={customer ? "/customers/" + customer : undefined}
        subtitle={t(
          "按委托客户和原币核对未结、预估和超期金额。",
          "Review open bills, estimates and overdue exposure by customer and currency.",
        )}
        actions={
          can && (
            <button className="btn primary" onClick={() => set(true)}>
              {t("新增授信", "New facility")}
            </button>
          )
        }
      />
      <LedgerNav />
      <section className="card">
        <div className="bill-tabs">
          {tabs.map(([k, v]) => (
            <button key={k} aria-pressed={k === view} onClick={() => filter("view", k)}>
              {v}
            </button>
          ))}
        </div>
        <div className="card-header">
          <label className="find">
            <Search size={16} />
            <input
              aria-label={t("查找授信", "Find credit terms")}
              type="search"
              value={q}
              onChange={(e) => filter("q", e.target.value)}
              placeholder={t("客户、单票或授信编号", "Customer, job or facility")}
            />
          </label>
          {customer && (
            <button className="link" onClick={() => filter("customer", "")}>
              {selected.data?.name} ×
            </button>
          )}
        </div>
        {!data.data ? (
          <Load {...data} />
        ) : !data.data.count ? (
          <Empty>
            {view === "live"
              ? t(
                  "当前无生效条件。待审申请在复核后生效。",
                  "No active terms. A second reviewer must approve a request first.",
                )
              : t("没有匹配记录", "No matching records")}
          </Empty>
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {[
                      t("编号", "Record"),
                      t("委托客户", "Customer"),
                      t("状态", "Status"),
                      t("有效期", "Expiry"),
                      t("额度", "Limit"),
                      t("当前占用", "Exposure"),
                      t("当前逾期", "Overdue"),
                      t("申请人", "Applicant"),
                    ].map((v, i) => (
                      <th className={i > 3 && i < 7 ? "numeric" : ""} key={i}>
                        {v}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.data.results.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <Link className="link" to={"/credit/" + r.id}>
                          {r.number}
                        </Link>
                        <small>
                          {kinds(t)[r.kind]} · {r.currency}
                        </small>
                      </td>
                      <td>
                        {r.customer_name}
                        <small>{r.job || r.customer_number}</small>
                      </td>
                      <td>
                        <span
                          className={
                            "bill-tag " +
                            (r.state === "review" || r.expired || r.current?.reasons.length
                              ? "review"
                              : "")
                          }
                        >
                          {r.expired && r.state === "active"
                            ? t("已过期", "Expired")
                            : states(t)[r.state]}
                        </span>
                        {r.current && r.state === "active" && <small>{reasons(r.current, t)}</small>}
                      </td>
                      <td>{r.expires || "—"}</td>
                      <td className="numeric">
                        {r.kind === "limit" ? amount(r.ceiling, r.currency) : "—"}
                      </td>
                      <td className="numeric">{r.current ? amount(r.current.used, r.currency) : "—"}</td>
                      <td className="numeric">
                        {r.current ? amount(r.current.overdue, r.currency) : "—"}
                      </td>
                      <td>{r.applicant}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={page} total={data.data.count} onPage={(p) => filter("page", p)} />
          </>
        )}
      </section>
      {newRule && <CreditForm action="limit" close={() => set(false)} />}
    </>
  )
}
function Details({ o }: { o: Policy }) {
  const { t } = useLang(),
    { workspace, user } = useApp()
  const [mode, set] = useState<Action>()
  const [page, go] = useState(1)
  const path = "credit-controls/" + o.id
  const costs = useQuery<Page<Line>>(path + "/charges?page=" + page)
  const self = user.username === o.applicant
  const active = o.state === "active"
  const pending = o.state === "review"
  const review = pending && !self
  const available: Action[] = review
    ? ["approve", "reject"]
    : active
      ? o.shipment
        ? ["revoke"]
        : ["limit", "hold", "retire", ...(o.current?.reasons.length ? ["exception" as const] : [])]
      : []
  if (pending && (self || leads.includes(workspace.role))) available.push("cancel")
  const c = o.currency
  const m = (v: string) => amount(v, c)
  const r = o.current
  return (
    <div className="stack">
      <Heading
        title={
          <>
            {o.number} <span className="bill-tag">{states(t)[o.state]}</span>
          </>
        }
        back={"/credit?customer=" + o.customer}
        subtitle={
          <>
            <Link className="link" to={"/customers/" + o.customer}>
              {o.customer_name}
            </Link>{" "}
            · {c} · {kinds(t)[o.kind]}
          </>
        }
        actions={
          finance.includes(workspace.role) &&
          available.map((a) => (
            <button
              key={a}
              className={["approve", "exception", "limit"].includes(a) ? "btn primary" : "btn"}
              onClick={() => set(a)}
            >
              {actions(t)[a]}
            </button>
          ))
        }
      />
      {pending && self && (
        <Flag>
          {t(
            "等待其他财务或主管复核，当前生效条件不变。",
            "Pending independent review. Existing terms still apply.",
          )}
        </Flag>
      )}
      {active && r && r.reasons.length > 0 && (
        <Flag danger={!r.approval}>
          {r.approval ? t("临时例外已生效", "Temporary exception active") : reasons(r, t)}
        </Flag>
      )}
      {active && o.kind === "exception" && r?.approval !== o.number && (
        <Flag danger>
          {t(
            "此授权已过期、条件发生变化或限制已解除，请重新核对。",
            "This exception has expired, terms have changed or the hold has cleared. Recheck the status.",
          )}
        </Flag>
      )}
      <Card
        title={o.kind === "exception" ? t("单票授权", "Job authority") : t("授信条件", "Credit terms")}
      >
        <DetailList
          items={[
            [t("控制方式", "Control"), kinds(t)[o.kind]],
            [t("币种和额度", "Currency and limit"), o.kind === "limit" ? m(o.ceiling) : c],
            [t("有效期至", "Valid through"), o.expires],
            [t("逾期宽限天数", "Grace days"), o.kind === "limit" ? o.grace_days : "—"],
            [
              t("应收预估", "Estimates"),
              o.kind !== "limit"
                ? "—"
                : o.include_estimates
                  ? t("计入占用", "Included")
                  : t("单列", "Excluded"),
            ],
            [
              t("来源版本", "Original"),
              o.previous && (
                <Link className="link" to={"/credit/" + o.previous}>
                  {o.previous_number}
                </Link>
              ),
            ],
            [t("申请人", "Applicant"), o.applicant + " · " + timestamp(o.created_at)],
            [t("原因", "Reason"), o.reason],
            [t("授权依据", "Evidence"), o.evidence],
            [
              t("复核人", "Reviewer"),
              o.reviewer + (o.reviewed_at ? " · " + timestamp(o.reviewed_at) : ""),
            ],
            [t("复核意见", "Opinion"), o.opinion],
            [
              t("单票限制", "Gate"),
              o.shipment && (
                <Link className="link" to={"/shipments/" + o.shipment}>
                  {o.job} · {gates(t)[o.gate]}
                </Link>
              ),
            ],
          ]}
        />
        {o.withdrawal && (
          <p>
            {o.withdrawal.actor} · {timestamp(o.withdrawal.at)} · {o.withdrawal.reason}
          </p>
        )}
      </Card>
      {r && (
        <>
          <section className="card bill-facts">
            {[
              [t("当前未结", "Open bills"), r.open],
              [t("当前预估", "Estimated"), r.estimated],
              [t("超过宽限", "Beyond grace"), r.blocked],
              [t("当前占用", "Current exposure"), r.used],
            ].map(([k, v]) => (
              <div key={k}>
                <span>{k}</span>
                <b>{m(v)}</b>
              </div>
            ))}
          </section>
          <small>
            {t(
              "按委托客户归集，含由代理代付的本客户单票费用。未抵扣的预收不减少未结应收。",
              "Includes third-party billing for this customer's jobs. Unallocated advances are shown separately on statements.",
            )}
          </small>
        </>
      )}
      <Card title={t("复核依据", "Review basis")} flush>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("时点", "When")}</th>
                <th className="numeric">{t("占用", "Exposure")}</th>
                <th className="numeric">{t("逾期", "Overdue")}</th>
                <th className="numeric">{t("本票应收", "Job total")}</th>
              </tr>
            </thead>
            <tbody>
              {[o.exposure, o.decision_basis, r].map((v, i) =>
                v?.used ? (
                  <tr key={i}>
                    <td>{[t("提交时", "Submitted"), t("复核时", "Reviewed"), t("当前", "Now")][i]}</td>
                    <td className="numeric">{m(v.used)}</td>
                    <td className="numeric">{m(v.overdue)}</td>
                    <td className="numeric">{o.shipment ? m(v.job) : "—"}</td>
                  </tr>
                ) : null,
              )}
            </tbody>
          </table>
        </div>
      </Card>
      <Card title={t("当前应收组成", "Current receivables")} flush>
        {!costs.data ? (
          <Load {...costs} />
        ) : !costs.data.count ? (
          <Empty />
        ) : (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("费用", "Fee")}</th>
                    <th>{t("单票", "Job")}</th>
                    <th>{t("付款方", "Billed party")}</th>
                    <th>{t("账单", "Invoice")}</th>
                    <th>{t("到期", "Due")}</th>
                    <th className="numeric">{t("金额", "Amount")}</th>
                  </tr>
                </thead>
                <tbody>
                  {costs.data.results.map((x) => (
                    <tr key={x.id}>
                      <td>
                        <Link className="link" to={"/charges/" + x.id}>
                          {x.number}
                        </Link>
                        <small>{x.item}</small>
                      </td>
                      <td>
                        {x.job && (
                          <Link className="link" to={"/shipments/" + x.shipment}>
                            {x.job}
                          </Link>
                        )}
                      </td>
                      <td>{x.party}</td>
                      <td>{x.invoice || t("未开单", "Unbilled")}</td>
                      <td>{x.due_on || "—"}</td>
                      <td className="numeric">{m(x.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager page={page} total={costs.data.count} onPage={go} />
          </>
        )}
      </Card>
      {!!o.changes.length && (
        <Card title={t("历次变更与例外", "Changes and exceptions")}>
          <div className="stack">
            {o.changes.map((x) => (
              <Link key={x.id} to={"/credit/" + x.id} className="link">
                {x.number} · {kinds(t)[x.kind]} · {x.job} {states(t)[x.state]}
              </Link>
            ))}
          </div>
        </Card>
      )}
      {mode && <CreditForm policy={o} action={mode} close={() => set(undefined)} />}
    </div>
  )
}
export default function CreditPage() {
  const { id } = useParams()
  const data = useQuery<Policy>(id ? "credit-controls/" + id : null)
  return (
    <div className="bill-page">
      {id ? data.data ? <Details key={id} o={data.data} /> : <Load {...data} /> : <Index />}
    </div>
  )
}
