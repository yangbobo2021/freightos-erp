// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ChevronLeft, ChevronRight, History, Layers3, Search } from "lucide-react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { useApp, useLang, useQuery, queryString } from "../api"
import { day, finance } from "../labels"
import { directions, modes, nameOf, type Vocabulary } from "../movement"
import { Empty, Flag, Heading, Load } from "../ui"
import type { Candidates, Scope } from "./data"
import { Totals } from "./widgets"
import { Pick, Excluded } from "./selection"
import { HistoryList, Receipt } from "./history"
import "./runs.css"

export default function BillRuns() {
  const { workspace } = useApp(),
    { t } = useLang()
  const { id } = useParams(),
    [p] = useSearchParams()
  if (id) return <Receipt id={id} />
  const can = finance.includes(workspace.role)
  const history = !can || p.get("view") === "history"
  return (
    <div className="ar-run">
      <Heading
        title={history ? t("制单批次", "Billing runs") : t("批量制单", "Prepare receivables")}
        subtitle={
          history
            ? t(
                "查阅制单时的依据与金额，跟进各张账单的复核和结清情况。",
                "Review original amounts and follow each bill through approval and payment.",
              )
            : t(
                "从在办单票的预估应收准备账单，逐张复核入账。",
                "Prepare unbilled receivables from open shipments. Each bill is reviewed separately.",
              )
        }
        back="/bills"
        actions={
          history ? (
            can && (
              <Link to="/bill-runs" className="btn primary">
                <Layers3 size={16} />
                {t("批量制单", "Prepare receivables")}
              </Link>
            )
          ) : (
            <Link className="btn" to="/bill-runs?view=history">
              <History size={16} />
              {t("制单批次", "Billing runs")}
            </Link>
          )
        }
      />
      {history ? <HistoryList /> : <Prepare key={p.toString()} />}
    </div>
  )
}
function Prepare() {
  const [params, update] = useSearchParams()
  const { t, lang } = useLang(),
    { workspace, geography } = useApp()
  const today = day()
  const scope: Scope = {
    page: Math.max(1, Number(params.get("page")) || 1),
    mode: params.get("mode") || "",
    direction: params.get("direction") || "",
    milestone: params.get("milestone") || "",
    party: params.get("party") || "",
    currency: params.get("currency") || "",
    grouping: params.get("grouping") || "account",
    issue_on: params.get("issue_on") || today,
    cutoff: params.get("cutoff") || params.get("issue_on") || today,
  }
  const [dirty, change] = useState(false),
    [generation, reset] = useState(0)
  const {
    data: d,
    error,
    retry,
    loading,
  } = useQuery<Candidates>("bill-runs/candidates?" + queryString({ ...scope }))
  const move = (page: number) => update(queryString({ ...scope, page }))
  const options = (dict: Vocabulary) =>
    Object.keys(dict).map((k) => (
      <option value={k} key={k}>
        {nameOf(t, dict, k)}
      </option>
    ))
  const codes = Object.keys(geography?.currencies || {}).sort()
  const discard = () => {
    reset(generation + 1)
    change(false)
  }
  return (
    <div className="stack">
      <form
        key={generation}
        className="card card-body run-filter"
        onChange={() => change(true)}
        onSubmit={(e) => {
          e.preventDefault()
          const values: Record<string, string> = {}
          for (const [key, v] of new FormData(e.currentTarget)) values[key] = String(v).trim()
          const encoded = queryString(values)
          if (encoded === params.toString()) {
            discard()
            retry()
          } else update(encoded)
        }}
      >
        <label>
          {t("往来抬头", "Bill to")}
          <input
            name="party"
            type="search"
            defaultValue={scope.party}
            maxLength={160}
            placeholder={t("客户名称", "Customer name")}
          />
        </label>
        <label>
          {t("预估录入截止日", "Estimate cutoff")}
          <input
            name="cutoff"
            required
            type="date"
            max={today}
            min="1900-01-01"
            defaultValue={scope.cutoff}
          />
        </label>
        <label>
          {t("制单日", "Issue date")}
          <input
            name="issue_on"
            required
            type="date"
            min="1900-01-01"
            max={today}
            defaultValue={scope.issue_on}
          />
        </label>
        <label>
          {t("组单方式", "Group by")}
          <select name="grouping" defaultValue={scope.grouping}>
            <option value="account">{t("同一客户合开", "Combine by customer")}</option>
            <option value="job">{t("每票单独开", "Separate shipments")}</option>
          </select>
        </label>
        <label>
          {t("运输方式", "Mode")}
          <select name="mode" defaultValue={scope.mode}>
            <option value="">{t("所有方式", "All modes")}</option>
            {options(modes)}
          </select>
        </label>
        <label>
          {t("业务方向", "Direction")}
          <select name="direction" defaultValue={scope.direction}>
            <option value="">{t("所有方向", "All directions")}</option>
            {options(directions)}
          </select>
        </label>
        <label>
          {t("单票进度", "Milestone")}
          <select name="milestone" defaultValue={scope.milestone}>
            <option value="">{t("所有在办单票", "All open jobs")}</option>
            <option value="departed">{t("已出发及以后", "Departed or later")}</option>
            <option value="arrived">{t("已到达及以后", "Arrived or later")}</option>
            <option value="delivered">{t("已签收", "Delivered")}</option>
          </select>
        </label>
        <label>
          {t("币种", "Currency")}
          <select name="currency" defaultValue={scope.currency}>
            <option value="">{t("所有币种", "All currencies")}</option>
            {scope.currency && !codes.includes(scope.currency) && (
              <option value={scope.currency}>{scope.currency}</option>
            )}
            {codes.map((k) => (
              <option key={k} value={k}>
                {k} · {geography?.currencies[k][lang]}
              </option>
            ))}
          </select>
        </label>
        <div className="run-control full">
          <p className="hint">
            {workspace.time_zone} ·{" "}
            {t(
              "按账单地址和币种分开，每张最多 100 笔。切换范围或翻页会清除当前勾选与税额。",
              "Separate by billing site and currency, up to 100 lines per bill. Applying a scope or paging clears selections and tax inputs.",
            )}
          </p>
          <div className="actions">
            {dirty && (
              <button type="button" className="btn" onClick={discard}>
                {t("放弃筛选修改", "Discard changes")}
              </button>
            )}
            <button
              type="button"
              className="btn"
              onClick={() => {
                discard()
                update("")
                if (!params.toString()) retry()
              }}
            >
              {t("重置", "Reset")}
            </button>
            <button type="submit" className="btn primary">
              <Search size={16} />
              {t("查找费用", "Find charges")}
            </button>
          </div>
        </div>
      </form>
      {dirty && (
        <Flag>
          {t(
            "筛选有改动。查找费用后再选择，或放弃改动继续当前制单。",
            "Filters changed. Apply them to begin a new selection or discard changes to keep working.",
          )}
        </Flag>
      )}
      {!d ? (
        <Load error={error} retry={retry} />
      ) : (
        <div className="stack" inert={dirty || loading}>
          <div className="run-summary">
            <div>
              <h2>
                {t("待制单应收", "Unbilled receivables")} <span>{d.count}</span>
              </h2>
              <p className="hint">
                {t("本页", "This page")} {d.lines} {t("笔，含需核实", "lines, including")}{" "}
                {d.blocked.length} {t("笔", "to check")}
              </p>
            </div>
            {d.totals.length > 0 && <Totals values={d.totals} />}
            {d.pages > 1 || d.scope.page > 1 ? (
              <div className="actions">
                <button
                  type="button"
                  aria-label={t("上一页", "Previous page")}
                  className="icon"
                  disabled={scope.page === 1}
                  onClick={() => move(Math.min(d.pages, scope.page - 1))}
                >
                  <ChevronLeft size={17} />
                </button>
                <span>
                  {scope.page} / {d.pages}
                </span>
                <button
                  type="button"
                  aria-label={t("下一页", "Next page")}
                  className="icon"
                  disabled={scope.page >= d.pages}
                  onClick={() => move(scope.page + 1)}
                >
                  <ChevronRight size={17} />
                </button>
              </div>
            ) : null}
          </div>
          <Excluded rows={d.blocked} />
          {d.documents.length ? (
            <Pick page={d} key={d.token} />
          ) : (
            <div className="card">
              <Empty
                action={
                  d.scope.page > 1 ? (
                    <button className="btn" onClick={() => move(1)}>
                      {t("返回第一页", "Go to page one")}
                    </button>
                  ) : (
                    <Link to="/charges" className="btn">
                      {t("查看费用明细", "View charges")}
                    </Link>
                  )
                }
              >
                {d.blocked.length
                  ? t("本页项目均需先核实。", "Check the exclusions on this page before billing.")
                  : t("当前范围没有可制单的预估应收。", "No available estimates in this scope.")}
              </Empty>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
