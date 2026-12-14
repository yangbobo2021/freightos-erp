// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { Link, useParams } from "react-router-dom"
import { Archive, LockKeyhole, LockKeyholeOpen, Search, Sparkles } from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "../api"
import { day } from "../labels"
import { Heading, Empty, Load, Pager, DownloadButton, Flag } from "../ui"
import { useLedgerQuery } from "../billing/filter"
import { LedgerNav } from "../ledgerNav"
import { dates, events, accountNames, type Action, type Report, nextDay } from "./data"
import { Trial, Vouchers, History } from "./records"
import { Decision, RequestInfo } from "./decision"
import "../billing/billing.css"
import "./journal.css"

function Register({ id }: { id?: string }) {
  const { t, lang } = useLang()
  const { ask } = useApp()
  const { params, update, filter, page, query, q } = useLedgerQuery()
  const [modal, setModal] = useState<{ action: Action; data: Report } | null>(null)
  const focus = useRef<HTMLHeadingElement>(null)
  const end = params.get("through") || day()
  const scope = "periods/" + (id || "current")
  const currency = params.get("currency") || "",
    account = params.get("account") || "",
    event = params.get("event") || "",
    inferred = params.get("inferred") || ""
  const read = useQuery<Report>(
    scope +
      "?" +
      queryString({ page, through: id ? undefined : end, currency, account, event, inferred, q: query }),
  )
  const [previous, keep] = useState<Report>()
  useEffect(() => {
    if (read.data) keep(read.data)
  }, [read.data])
  const data =
    read.data || (!read.error && (id || previous?.summary.through === end) ? previous : undefined)
  const locked = data?.active
  const active = data?.pending
  const row = data?.review
  const s = data?.summary
  const blocked = data?.blockers
  const disabled = read.loading || !!read.error
  const lastEnded = new Date(day().slice(0, 8) + "01T00:00:00Z")
  lastEnded.setUTCDate(0)
  const month = lastEnded.toISOString().slice(0, 10)
  const filterBy = (items: Record<string, string>) => {
    const next = new URLSearchParams(items)
    if (!id && params.has("through")) next.set("through", end)
    update(next, { replace: true })
    focus.current?.focus()
    focus.current?.scrollIntoView({ block: "start" })
  }
  const request = (action: Action) => {
    if (read.data && !disabled) setModal({ action, data: read.data })
  }
  const names = accountNames(t)
  return (
    <>
      <Heading
        title={
          row ? row.number : id ? t("账期版本", "Period copy") : t("业务账与锁账", "Freight register")
        }
        back={id ? "/periods?history=1" : undefined}
        subtitle={
          id
            ? t("复核时保留的原币金额和凭证", "Balances and vouchers saved at submission")
            : t(
                "核对开立、更正、预提和收付，逐期保留原币凭证。",
                "Reconcile bills, credits, accruals and settlements in each currency.",
              )
        }
        actions={
          <>
            <Link className="btn" to={id ? "/periods" : "/periods?history=1"}>
              <Archive size={15} />
              {id ? t("查看未锁期间", "Open period") : t("账期复核记录", "Review history")}
            </Link>
            {s && (
              <DownloadButton
                path={
                  scope + "?" + queryString({ through: s.through, export: 1, digest: s.digest, lang })
                }
                name={"Portfold-register-" + (row?.number || s.through) + ".xlsx"}
                label={t("导出整期", "Export full period")}
              />
            )}
          </>
        }
      />
      <LedgerNav />
      <div className="stack">
        {!id && (
          <div className="jr-cutoff">
            <label>
              {t("截止业务日", "Through")}
              <input
                type="date"
                min={
                  locked
                    ? nextDay(locked.through) > day()
                      ? day()
                      : nextDay(locked.through)
                    : "1900-01-01"
                }
                max={day()}
                value={end}
                onChange={(e) =>
                  update(e.target.value ? { through: e.target.value } : {}, { replace: true })
                }
              />
            </label>
            {(!locked || locked.through < month) && (
              <button className="link" onClick={() => update({ through: month })}>
                {t("上月末", "Last month-end")}
              </button>
            )}
            {end !== day() && (
              <button className="link" onClick={() => update({})}>
                {t("今天", "Today")}
              </button>
            )}
            <Link className="link" to={"/statements?as_of=" + end}>
              {t("按单位对账", "Statements by party")} →
            </Link>
          </div>
        )}
        {!data || !s ? (
          <Load {...read} />
        ) : (
          <>
            <div className="card jr-window">
              <div className="jr-head">
                <div className="jr-period">
                  {row ? (
                    <Archive size={19} />
                  ) : locked?.through === s.through ? (
                    <LockKeyhole size={19} />
                  ) : (
                    <LockKeyholeOpen size={19} />
                  )}
                  <div>
                    <small>
                      {row ? t("申请期间", "Submitted period") : t("未锁期间", "Open period")}
                    </small>
                    <h2>
                      {s.after === s.through
                        ? t("截至今天均已锁定", "Locked through today")
                        : dates(s, t)}
                    </h2>
                    <div className="jr-sources">
                      {s.count} {t("张凭证", "vouchers")} · {s.lines} {t("条分录", "lines")} ·{" "}
                      {s.books.length} {t("种原币", "currencies")}
                      {!!s.inferred && (
                        <button className="link" onClick={() => filterBy({ inferred: "1" })}>
                          {s.inferred} {t("张含推定日", "with inferred dates")}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
                <div className="actions">
                  {(!row || (row.operation === "close" && row.state === "pending")) && (
                    <button
                      className="btn ai"
                      disabled={disabled}
                      onClick={() =>
                        ask({
                          question: t(
                            "截至 " + s.through + "，可以锁账吗？",
                            "Can we close the period through " + s.through + "?",
                          ),
                        })
                      }
                    >
                      <Sparkles size={15} />
                      {t("核对锁账条件", "Check readiness")}
                    </button>
                  )}
                  {data.can_submit && (
                    <button disabled={disabled} className="btn primary" onClick={() => request("close")}>
                      <LockKeyhole size={15} />
                      {t("申请锁账", "Request close")}
                    </button>
                  )}
                  {data.can_reopen && (
                    <button disabled={disabled} className="btn" onClick={() => request("reopen")}>
                      <LockKeyholeOpen size={15} />
                      {t("申请重开", "Request reopening")}
                    </button>
                  )}
                  {row?.can_withdraw && (
                    <button disabled={disabled} className="btn" onClick={() => request("withdraw")}>
                      {t("撤回申请", "Withdraw request")}
                    </button>
                  )}
                  {row?.can_decide && (
                    <>
                      <button disabled={disabled} className="btn" onClick={() => request("reject")}>
                        {t("退回申请", "Reject request")}
                      </button>
                      <button
                        disabled={disabled || !!blocked?.count}
                        className="btn primary"
                        onClick={() => request("approve")}
                      >
                        {row.operation === "reopen"
                          ? t("批准重开", "Approve reopening")
                          : t("批准锁账", "Approve close")}
                      </button>
                    </>
                  )}
                </div>
              </div>
              {row && <RequestInfo row={row} />}
              <div className="jr-state">
                {locked ? (
                  <Link className="link" to={"/periods/" + locked.id}>
                    {t("当前已锁至", "Locked through")} {locked.through} · {locked.number}
                  </Link>
                ) : (
                  <span>{t("本机构尚无锁定期间", "No locked periods")}</span>
                )}
                {active && row?.id !== active.id ? (
                  <Link className="link" to={"/periods/" + active.id}>
                    {t("待复核", "Pending review")} · {active.number} →
                  </Link>
                ) : (
                  <span title={s.digest}>
                    {t("版本摘要", "Digest")} · {s.digest.slice(0, 12)}
                  </span>
                )}
              </div>
            </div>
            {!!blocked?.count && (
              <Flag danger>
                <strong>
                  {t(
                    "请先处理 " + blocked.count + " 份待复核的账单、期初往来或更正",
                    "Resolve " + blocked.count + " pending bills, opening balances or adjustments first",
                  )}
                </strong>
                <div className="jr-blockers">
                  {blocked.items.map((x) => (
                    <Link
                      className="link"
                      to={x.opening ? "/opening-balances/" + x.opening : "/bills/" + x.bill}
                      key={x.number}
                    >
                      {x.day} · {events(t)[x.event]} · {x.number} · {x.party} →
                    </Link>
                  ))}
                </div>
              </Flag>
            )}
            <Trial books={s.books} choose={(code, key) => filterBy({ currency: code, account: key })} />
            <section className="card jr-journal">
              <div className="card-header">
                <div>
                  <h2 tabIndex={-1} ref={focus}>
                    {t("凭证明细", "Vouchers")}
                  </h2>
                  <small>
                    {t(
                      "筛选只影响明细，申请和导出覆盖整期。",
                      "Filters affect this list only. Requests and exports cover all currencies.",
                    )}
                  </small>
                </div>
                {(currency || account || event || q || inferred) && (
                  <button className="link" onClick={() => filterBy({})}>
                    {t("清空筛选", "Clear filters")}
                  </button>
                )}
              </div>
              <div className="jr-filter">
                <label className="find">
                  <Search size={16} />
                  <input
                    value={q}
                    type="search"
                    maxLength={160}
                    onChange={(e) => filter("q", e.target.value)}
                    aria-label={t("查找凭证", "Find voucher")}
                    placeholder={t("凭据、往来单位、单票或流水", "Reference, party, job or transfer")}
                  />
                </label>
                <select
                  aria-label={t("凭证币种", "Voucher currency")}
                  value={currency}
                  onChange={(e) => filter("currency", e.target.value)}
                >
                  <option value="">{t("全部币种", "All currencies")}</option>
                  {s.books.map((b) => (
                    <option key={b.currency}>{b.currency}</option>
                  ))}
                </select>
                <select
                  aria-label={t("业务科目", "Account")}
                  value={account}
                  onChange={(e) => filter("account", e.target.value)}
                >
                  <option value="">{t("全部科目", "All accounts")}</option>
                  {Object.entries(names).map(([k, v]) => (
                    <option value={k} key={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <select
                  aria-label={t("业务事项", "Event")}
                  value={event}
                  onChange={(e) => filter("event", e.target.value)}
                >
                  <option value="">{t("全部事项", "All events")}</option>
                  {Object.entries(events(t)).map(([k, v]) => (
                    <option value={k} key={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={!!inferred}
                    onChange={(e) => filter("inferred", e.target.checked ? "1" : "")}
                  />
                  {t("仅推定日", "Inferred only")}
                </label>
              </div>
              {read.loading ? (
                <Load />
              ) : !data.results.length ? (
                <Empty>{t("当前范围暂无凭证", "No vouchers in this selection")}</Empty>
              ) : (
                <Vouchers rows={data.results} />
              )}
              {!!data.count && (
                <Pager
                  total={data.count}
                  page={data.page}
                  limit={data.limit}
                  onPage={(n) => {
                    filter("page", n)
                    focus.current?.scrollIntoView({ block: "start" })
                  }}
                />
              )}
            </section>
          </>
        )}
      </div>
      {modal && <Decision {...modal} close={() => setModal(null)} />}
    </>
  )
}

export default function Journal() {
  const { id } = useParams()
  const { params } = useLedgerQuery()
  return (
    <div className="bill-page jr-page">
      {!id && params.get("history") ? <History /> : <Register key={id || "open"} id={id} />}
    </div>
  )
}
