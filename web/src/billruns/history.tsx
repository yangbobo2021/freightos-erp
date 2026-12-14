// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowRight, FileStack, RefreshCw, Search } from "lucide-react"
import { Link } from "react-router-dom"
import { queryString, useApp, useLang, useQuery } from "../api"
import { amount, states } from "../billing/data"
import { useLedgerQuery } from "../billing/filter"
import { day, finance, timestamp } from "../labels"
import { directions, modes, nameOf } from "../movement"
import type { Page } from "../types"
import { Empty, Heading, Load, Pager, Status } from "../ui"
import type { Run, Overview } from "./data"
import { Party, Totals } from "./widgets"

export function HistoryList() {
  const { t } = useLang(),
    { page, q, query, filter } = useLedgerQuery()
  const {
    data: d,
    loading,
    error,
    retry,
  } = useQuery<Page<Run>>("bill-runs?" + queryString({ page, q: query }))
  return (
    <section className="card">
      <div className="card-header run-history-filter">
        <h2>
          <FileStack size={17} />
          {t("应收制单记录", "Receivable runs")}
        </h2>
        <label>
          <Search size={16} />
          <input
            type="search"
            maxLength={120}
            aria-label={t("搜索制单批次", "Find a run")}
            placeholder={t("批次、账单、往来方或依据", "Run, bill, party or basis")}
            value={q}
            onChange={(e) => filter("q", e.currentTarget.value)}
          />
        </label>
      </div>
      {!d || loading || q !== query ? (
        <Load error={error} retry={retry} />
      ) : (
        <>
          {d.results.map((r) => (
            <Link to={"/bill-runs/" + r.id} className="run-history-row" key={r.id}>
              <div>
                <div>
                  <strong className="link">{r.number}</strong> ·{" "}
                  {r.submitted ? t("批量送审", "Submitted") : t("生成草稿", "Drafts prepared")}
                </div>
                <small>
                  {r.actor} · {timestamp(r.created_at)}
                </small>
              </div>
              <div>
                <strong>
                  {r.bills} {t("张账单", "bills")} · {r.lines} {t("笔费用", "lines")}
                </strong>
                <small>
                  {t("制单日", "Issue")} {r.issue_on}
                </small>
              </div>
              <div>{r.evidence}</div>
              <Totals values={r.totals} />
              <ArrowRight size={16} />
            </Link>
          ))}
          {!d.results.length && <Empty>{t("未找到制单批次。", "No billing runs found.")}</Empty>}
          <Pager page={page} total={d.count} onPage={(n) => filter("page", n)} />
        </>
      )}
    </section>
  )
}

export function Receipt({ id }: { id: string }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const { data: d, error, retry, loading } = useQuery<Overview>("bill-runs/" + id)
  if (!d) return <Load retry={retry} error={error} />
  const can = finance.includes(workspace.role),
    s = d.scope
  const criteria = [
    s.grouping === "observed"
      ? t("按各户历史建议组单", "Grouped using account history")
      : s.grouping === "job"
        ? t("每票单独开", "Separate jobs")
        : t("同一客户合开", "By customer"),
    s.party,
    s.mode && nameOf(t, modes, s.mode),
    s.direction && nameOf(t, directions, s.direction),
    s.milestone === "departed"
      ? t("已出发及以后", "Departed or later")
      : s.milestone === "arrived"
        ? t("已到达及以后", "Arrived or later")
        : s.milestone === "delivered"
          ? t("已签收", "Delivered")
          : "",
    s.currency,
  ]
  const reviews = d.documents.filter((row) => row.latest.state === "review").length
  return (
    <div className="ar-run">
      <Heading
        title={d.number}
        subtitle={
          <>
            {d.submitted ? t("批量送审", "Submitted for review") : t("批量生成草稿", "Drafts created")} ·{" "}
            {d.actor} · {timestamp(d.created_at)}
          </>
        }
        back="/bill-runs?view=history"
        actions={
          <>
            <button className="btn" disabled={loading} onClick={retry}>
              <RefreshCw size={16} />
              {t("刷新进度", "Refresh status")}
            </button>
            {d.proposal && (
              <Link to={"/studio/" + d.proposal.id} className="btn primary">
                {t("方案与复盘", "Decision review")} · {d.proposal.number}
                <ArrowRight size={16} />
              </Link>
            )}
            {can && !d.advised && (
              <Link to={"/bill-runs?" + queryString({ ...s, page: 1 })} className="btn primary">
                {t("继续制单", "Continue billing")}
                <ArrowRight size={16} />
              </Link>
            )}
          </>
        }
      />
      <div className="stack">
        <section className="card run-original">
          <div>
            <h2>
              {t("制单时", "As prepared")} · {d.office.name}
            </h2>
            <p>
              {t("预估录入截止", "Cutoff")} {d.cutoff} · {t("制单日", "Issue")} {d.issue_on}
            </p>
            <p>{criteria.filter(Boolean).join(" · ")}</p>
            <p>
              <b>{t("制单依据", "Basis for billing")}</b>　{d.evidence}
            </p>
            <small>
              {d.checked
                ? t(
                    "制单人已核对抬头、金额、内含税和账期。",
                    "Preparer checked the billing details and terms.",
                  )
                : ""}{" "}
              {t("当时范围内未选", "Not selected at the time")} {d.remaining} {t("笔", "lines")}
            </small>
          </div>
          <div>
            <h3>
              {d.bills} {t("张账单", "bills")} · {d.lines} {t("笔费用", "lines")}
            </h3>
            <Totals values={d.totals} expanded />
            <div className="run-by-unit">
              {d.totals.map(({ currency }) => (
                <Link
                  key={currency}
                  className="link"
                  to={
                    "/analytics?" +
                    queryString({
                      report: "billflow",
                      by: "run",
                      metric: "gross",
                      f_bill_run: d.id,
                      from_on: d.issue_on,
                      through: d.issue_on,
                      currency,
                    })
                  }
                >
                  {t("当前费用构成", "Current charges")} · {currency} <ArrowRight size={14} />
                </Link>
              ))}
            </div>
          </div>
        </section>
        <section className="card">
          <div className="card-header">
            <h2>{t("当前办理进度", "Current status")}</h2>
            <span>
              {t("待复核", "In review")} {reviews} / {d.bills}
            </span>
          </div>
          <p className="run-tip">
            {t(
              "逐张打开可查看凭据、修订和核销。送审后须由制单人以外的财务或主管复核。",
              "Open a bill for evidence, revisions and settlement. Each submitted bill needs a separate reviewer.",
            )}
          </p>
          {d.documents.map((row) => {
            const v = row.latest,
              c = row.currency
            const booked = ["issued", "held", "adjusting"].includes(v.state)
            const label =
              v.state === "issued"
                ? Number(v.balance) === 0
                  ? t("已结清", "Paid")
                  : v.due_on < day()
                    ? t("已逾期", "Overdue")
                    : states(t).issued
                : states(t)[v.state]
            return (
              <div className="run-bill" key={row.id}>
                <div className="run-references">
                  <Link to={"/bills/" + row.id} className="link">
                    {row.number} <ArrowRight size={14} />
                  </Link>
                  <Status text={label} value={v.state} />
                </div>
                <Party row={row} />
                <div>
                  <small>
                    {t("制单时", "Original")} · {row.count} {t("笔", "lines")}
                  </small>
                  <strong>{amount(row.amount, c)}</strong>
                  <small>
                    {t("内含税", "Tax")} {amount(row.tax, c)}
                  </small>
                </div>
                <div>
                  <small>
                    V{v.edition} · {v.items} {t("笔", "lines")} · {v.due_on}
                  </small>
                  <strong>{amount(v.amount, c)}</strong>
                  <small>
                    {t("内含税", "Tax")} {amount(v.tax, c)}
                  </small>
                </div>
                <div className="run-value">
                  {booked ? (
                    <>
                      <small>{t("未结", "Outstanding")}</small>
                      <strong>{amount(v.balance, c)}</strong>
                      {Number(v.credit) !== 0 && (
                        <small>
                          {t("更正", "Credit")} {amount(v.credit, c)}
                        </small>
                      )}
                      <small>
                        {t("已收", "Paid")} {amount(v.paid, c)}
                      </small>
                    </>
                  ) : (
                    <span className="hint">
                      {v.state === "void" ? t("已冲销", "Reversed") : t("未入账", "Unposted")}
                    </span>
                  )}
                </div>
              </div>
            )
          })}
        </section>
      </div>
    </div>
  )
}
