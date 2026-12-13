// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { ArrowUpRight, Search, SlidersHorizontal, CalendarDays, Clock3 } from "lucide-react"
import { useApp, useLang, useQuery, useDebounced } from "../api"
import { day, sales } from "../labels"
import { modes, nameOf } from "../movement"
import { Add, Heading, Empty, Load, Pager } from "../ui"
import { DealForm } from "./forms"
import { phases, losses, type List, type Deal } from "./data"
import type { Customer } from "../types"
import { DealRecord } from "./record"
import "./sales.css"

import { Phase } from "./phase"
function Item({ item: r }: { item: Deal }) {
  const { t } = useLang()
  const late = r.next_on < day()
  return (
    <Link className="op-row" to={"/pipeline/" + r.id}>
      <div>
        <strong>{r.title}</strong>
        <small>
          {r.number} · {r.customer_name}
        </small>
      </div>
      <div>
        <Phase phase={r.phase} />
        <small>
          {[
            r.mode && nameOf(t, modes, r.mode),
            r.offers_open ? t(r.offers_open + " 份报价", r.offers_open + " offers") : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </small>
      </div>
      <div>
        {r.closed_at ? (
          <>
            <b>
              {r.outcome.reason
                ? nameOf(t, losses, r.outcome.reason)
                : r.outcome.number || r.outcome.contract?.number}
            </b>
            <small>{r.owner_name}</small>
          </>
        ) : (
          <>
            <b>{r.next_step}</b>
            <small className={late ? "op-late" : ""}>
              {late ? <Clock3 size={13} /> : <CalendarDays size={13} />} {r.next_on} ·{" "}
              {r.can_follow ? r.owner_name : t("待转派", "Reassign")}
            </small>
          </>
        )}
      </div>
      <ArrowUpRight size={16} />
    </Link>
  )
}

function Overview() {
  const { t } = useLang(),
    { members, workspace } = useApp()
  const [params, set] = useSearchParams()
  const current = (k: string) => params.get(k) || ""
  const phase = current("phase") || "open",
    client = Number(current("customer")) || 0,
    source = Number(current("enquiry")) || 0
  const [term, change] = useState(current("q"))
  const [options, show] = useState(
    !!(current("mode") || current("since") || current("until") || current("owner")),
  )
  const q = useDebounced(term)
  const panel = current("new") === "1"
  const filter = new URLSearchParams(params)
  filter.delete("new")
  filter.set("q", q)
  const company = useQuery<Customer>(client ? "customers/" + client : null)
  const state = useQuery<List>("pipeline?" + filter)
  const { data } = state
  const allowed = sales.includes(workspace.role)
  function update(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (key !== "page") next.delete("page")
    if (value) next.set(key, value)
    else next.delete(key)
    if (key === "new" && !value) next.delete("enquiry")
    set(next, { replace: true })
  }
  const clear = () => {
    set({}, { replace: true })
    change("")
  }
  const inactive = !!client && company.data?.active === false
  return (
    <>
      <Heading
        title={t("销售机会", "Opportunities")}
        subtitle={
          company.data?.name ||
          t(
            "跟进客户的运输需求，比较报价并确认结果。",
            "Track freight requests, compare offers and confirm outcomes.",
          )
        }
        actions={
          <>
            <Link className="btn" to="/quotes">
              {t("报价管理", "Quotes")}
            </Link>
            {allowed && !inactive && (
              <Add onClick={() => update("new", "1")}>{t("新建销售机会", "New opportunity")}</Add>
            )}
          </>
        }
      />
      <div className="stack sales-page">
        <section className="card op-bar">
          <div className="op-metrics">
            {["open", "late", "won", "lost"].map((k) => (
              <button key={k} aria-pressed={phase === k} onClick={() => update("phase", k)}>
                <span>{nameOf(t, phases, k)}</span>
                <b className={k === "late" && data?.stats.late ? "op-late" : ""}>
                  {data?.stats[k] ?? "—"}
                </b>
              </button>
            ))}
            <div>
              <span>{t("成交率", "Win rate")}</span>
              <b>{data?.stats.win_rate != null ? data.stats.win_rate + "%" : "—"}</b>
            </div>
          </div>
          <small>
            {t(
              "按建档日期和当前结果统计。成交率为成交数占成交与流失总数的比例。",
              "Grouped by creation date and current outcome. Win rate counts wins among all decided opportunities.",
            )}
          </small>
        </section>
        <section className="card">
          <div className="filters">
            <label className="find">
              <Search size={15} />
              <input
                maxLength={120}
                type="search"
                value={term}
                onChange={(e) => {
                  change(e.target.value)
                  update("q", e.target.value)
                }}
                placeholder={t("客户、编号、运输需求", "Customer, number or requirement")}
              />
            </label>
            <select
              className="short"
              aria-label={t("筛选阶段", "Filter stage")}
              value={phase}
              onChange={(e) => update("phase", e.target.value)}
            >
              {Object.entries(phases).map(([k, v]) => (
                <option key={k} value={k}>
                  {t(...v)}
                  {data ? " · " + data.stats[k] : ""}
                </option>
              ))}
            </select>
            <button
              className={"btn " + (current("mine") ? "primary" : "")}
              aria-pressed={!!current("mine")}
              onClick={() => update("mine", current("mine") ? "" : "1")}
            >
              {t("我负责的", "Mine")}
            </button>
            <button className="btn" aria-expanded={options} onClick={() => show(!options)}>
              <SlidersHorizontal size={15} />
              {t("筛选", "Filters")}
            </button>
            {!!params.size && (
              <button className="link plain" onClick={clear}>
                {t("清空筛选", "Reset")}
              </button>
            )}
          </div>
          {options && (
            <div className="op-filters">
              <label>
                {t("销售负责人", "Owner")}
                <select
                  name="owner"
                  value={current("owner")}
                  onChange={(e) => update("owner", e.target.value)}
                >
                  <option value="">{t("全部", "All")}</option>
                  {members
                    .filter((m) => sales.includes(m.role) || !m.active)
                    .map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.name || o.username}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                {t("运输方式", "Mode")}
                <select
                  name="mode"
                  value={current("mode")}
                  onChange={(e) => update("mode", e.target.value)}
                >
                  <option value="">{t("全部", "All")}</option>
                  {Object.entries(modes).map(([k, v]) => (
                    <option key={k} value={k}>
                      {t(...v)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("建档起日", "Created from")}
                <input
                  name="since"
                  type="date"
                  value={current("since")}
                  onChange={(e) => update("since", e.target.value)}
                />
              </label>
              <label>
                {t("建档止日", "Through")}
                <input
                  name="until"
                  type="date"
                  value={current("until")}
                  onChange={(e) => update("until", e.target.value)}
                />
              </label>
            </div>
          )}
          {company.data && (
            <div className="op-context">
              <Link className="link" to={"/customers/" + client}>
                {company.data.name}
              </Link>{" "}
              <button className="plain link" onClick={() => update("customer", "")}>
                {t("查看所有客户", "All customers")}
              </button>
            </div>
          )}
          {data ? (
            <>
              {data.results.length ? (
                <>
                  {data.results.map((row) => (
                    <Item item={row} key={row.id} />
                  ))}
                </>
              ) : (
                <Empty>{t("当前范围内暂无销售机会", "No opportunities in this view")}</Empty>
              )}
              <Pager
                total={data.count}
                page={Number(current("page")) || 1}
                onPage={(n) => update("page", String(n))}
              />
            </>
          ) : (
            <Load {...state} />
          )}
        </section>
      </div>
      {allowed && panel && (
        <DealForm
          request={{ kind: "new", client: client || undefined, source: source || undefined }}
          close={() => update("new", "")}
        />
      )}
    </>
  )
}

export default function Pipeline() {
  const { id } = useParams()
  return id ? <DealRecord id={id} /> : <Overview />
}
