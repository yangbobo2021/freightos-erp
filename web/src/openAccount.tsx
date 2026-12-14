// SPDX-FileCopyrightText: 2026 yangbobo2021
import { CrossPay } from "./billing/crosspay"
import { useEffect, useRef, useState } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { CheckCheck, Printer, Search } from "lucide-react"
import { queryString, useApp, useDebounced, useLang, useQuery } from "./api"
import { money, finance, day, precision } from "./labels"
import { amount, milli } from "./prices"
import { Brand, DownloadButton, Empty, Load, Pager, FormFooter, Modal, Flag, useSubmit } from "./ui"

type Line = {
  id: number
  version: number
  shipment: number | null
  shipment__number: string | null
  invoice: string
  item: string
  amount: string
  paid: string
  balance: string
  number: string
  due_on: string
  days: number
  bill: number | null
  bill_number: string
  held: boolean
  reserved: boolean
}
type Summary = { count: number; balance: string }
type Sheet = {
  digest: string
  totals: Record<string, Summary>
  lines: Line[]
  party: string
  currency: string
  date: string
  direction: "AR" | "AP"
  matched: Summary
  page: number
  limit: number
}

function Allocate({ lines, data, close }: { lines: Line[]; data: Sheet; close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp(),
    navigate = useNavigate()
  const [values, set] = useState<Record<number, string>>(() =>
    Object.fromEntries(lines.map((r) => [r.id, r.balance])),
  )
  const sum = amount(
    lines.reduce((a, r) => a + milli(values[r.id]), 0n),
    precision(data.currency),
  )
  const [actual, change] = useState(sum)
  const submit = useSubmit(async (form, key) => {
    if (milli(actual) !== milli(sum))
      throw Error(t("实收付金额与分摊合计不符。", "Match the amount to the allocations."))
    const result = await api<{ id: number }>("remittances", {
      key,
      data: {
        paid_on: form.get("paid_on"),
        reference: form.get("reference"),
        amount: actual,
        items: lines.map((r) => ({ charge: r.id, version: r.version, amount: values[r.id] })),
      },
    })
    refresh()
    close()
    notice(t("已登记收付流水", "Remittance recorded"))
    navigate("/remittances/" + result.id)
  })
  return (
    <Modal title={t("合并核销", "Allocate a payment")} close={close} locked={submit.busy} size="large">
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <Flag>
            {data.party} · {data.direction} · {data.currency} ·{" "}
            {t("按已发生的交易登记核销。", "For payments already made.")}
          </Flag>
          <div className="form-grid">
            <label>
              {t("流水参考号", "Bank reference")}
              <input name="reference" required maxLength={100} />
            </label>
            <label>
              {t("收付日期", "Payment date")}
              <input name="paid_on" required type="date" defaultValue={day()} max={day()} />
            </label>
          </div>
          <div className="settle-items">
            {lines.map((r) => (
              <label key={r.id}>
                <span>
                  {r.invoice} · {r.item}
                  <small>
                    {r.number} · {t("未结", "Open")} {money(r.balance, data.currency)}
                  </small>
                </span>
                <input
                  required
                  aria-label={r.number}
                  type="number"
                  step={10 ** -precision(data.currency)}
                  min={10 ** -precision(data.currency)}
                  max={r.balance}
                  value={values[r.id]}
                  onChange={(e) => set({ ...values, [r.id]: e.target.value })}
                />
              </label>
            ))}
          </div>
          <div className="form-grid">
            <label>
              {t("实收付总额", "Amount paid")}
              <input
                name="amount"
                required
                type="number"
                step={10 ** -precision(data.currency)}
                min={10 ** -precision(data.currency)}
                value={actual}
                onChange={(e) => change(e.target.value)}
              />
            </label>
            <div>
              <small>{t("本次分摊合计", "Allocated")}</small>
              <h2 className={milli(sum) === milli(actual) ? "accent" : "negative"}>
                {data.currency} {money(sum, data.currency)}
              </h2>
            </div>
          </div>
        </div>
        <FormFooter
          busy={submit.busy}
          close={close}
          submit={t("确认核销", "Apply payment")}
          error={submit.error}
        />
      </form>
    </Modal>
  )
}

type Scope = Pick<Sheet, "party" | "currency" | "direction">
type Picks = { digest: string; rows: Map<number, Line> }

function available(r: Line) {
  return !r.held && !r.reserved
}

function LineTable({
  data,
  canPay,
  selected,
  toggle,
  print,
}: {
  data: Sheet
  canPay: boolean
  selected: Map<number, Line>
  toggle: (rows: Line[], add: boolean) => void
  print: boolean
}) {
  const { t } = useLang()
  const free = data.lines.filter(available)
  const missing = free.filter((r) => !selected.has(r.id))
  const all = !!free.length && !missing.length
  return (
    <div className="table-wrap">
      <table className={canPay ? "open-lines allocating" : "open-lines"}>
        <thead>
          <tr>
            {canPay && (
              <th className="noprint">
                <input
                  type="checkbox"
                  aria-label={
                    data.lines.length === data.matched.count
                      ? t("全选", "Select all")
                      : t("全选本页", "Select this page")
                  }
                  title={t(
                    "仅勾选未暂停且无付款申请的费用",
                    "Only select items without a hold or payment reservation",
                  )}
                  disabled={!free.length || selected.size + missing.length > 100}
                  checked={all}
                  onChange={() => toggle(free, !all)}
                />
              </th>
            )}
            <th>{t("账单号", "Invoice")}</th>
            <th>{t("业务编号", "Shipment")}</th>
            <th>{t("项目", "Item")}</th>
            <th>{t("到期日", "Due")}</th>
            <th className="numeric">{t("金额", "Amount")}</th>
            <th className="numeric">{t("已核销", "Settled")}</th>
            <th className="numeric">
              {t("未结", "Open")} · {data.currency}
            </th>
          </tr>
        </thead>
        <tbody>
          {data.lines.map((r) => (
            <tr key={r.id} className={selected.has(r.id) ? "account-pick" : undefined}>
              {canPay && (
                <td className="noprint">
                  <input
                    type="checkbox"
                    aria-label={r.invoice + " · " + r.number}
                    checked={selected.has(r.id)}
                    disabled={!available(r) || (!selected.has(r.id) && selected.size >= 100)}
                    onChange={() => toggle([r], !selected.has(r.id))}
                  />
                </td>
              )}
              <td className="open-invoice">
                {print ? (
                  r.invoice
                ) : (
                  <Link className="link" to={"/charges/" + r.id} title={r.number}>
                    {r.invoice}
                  </Link>
                )}
                {!print && (
                  <small className="noprint">
                    {r.bill ? <Link to={"/bills/" + r.bill}>{r.bill_number}</Link> : r.number}
                    {r.held && <span className="negative"> · {t("暂停核销", "On hold")}</span>}
                    {r.reserved && <span> · {t("付款已申请", "Payment reserved")}</span>}
                  </small>
                )}
              </td>
              <td className="open-job">
                {r.shipment ? (
                  print ? (
                    r.shipment__number
                  ) : (
                    <Link className="link" to={"/shipments/" + r.shipment + "?tab=charges"}>
                      {r.shipment__number}
                    </Link>
                  )
                ) : (
                  t("独立服务", "Service")
                )}
              </td>
              <td className="open-item">{r.item}</td>
              <td className={"open-due" + (r.days > 0 ? " negative" : "")} data-label={t("到期", "Due")}>
                {r.due_on}
              </td>
              <td className="numeric open-gross" data-label={t("金额", "Amount")}>
                {money(r.amount, data.currency)}
              </td>
              <td className="numeric open-paid" data-label={t("已核销", "Settled")}>
                {money(r.paid, data.currency)}
              </td>
              <td className="numeric strong open-balance">{money(r.balance, data.currency)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function OpenAccount({ party, currency, direction }: Scope) {
  const { api, workspace, notice } = useApp()
  const { t, lang } = useLang()
  const [params, update] = useSearchParams()
  const title = useRef<HTMLElement>(null)
  const [input, setInput] = useState("")
  const q = useDebounced(input)
  const [view, setView] = useState("")
  const [choice, select] = useState<Picks>()
  const [dialog, show] = useState<Picks>()
  const [paper, setPaper] = useState<Sheet>()
  const [preparing, prepare] = useState(false)
  const page = Math.max(1, Number(params.get("page")) || 1)
  const scope = { direction, party, currency }
  const result = useQuery<Sheet>(
    q === input ? "aging?" + queryString({ ...scope, page, view, q, limit: 50 }) : null,
  )
  const data = result.data
  const total = data?.totals[currency]
  const stale = !!data && !!choice?.rows.size && choice.digest !== data.digest
  const selected = choice && !stale ? choice.rows : new Map<number, Line>()
  const chosen = Array.from(selected.values())
  const sum = amount(
    chosen.reduce((v, r) => v + milli(r.balance), 0n),
    precision(currency),
  )
  const needsReview = workspace.payment_review && direction === "AP" && finance.includes(workspace.role)
  const canPay = finance.includes(workspace.role) && !needsReview
  const waiting = result.loading || q !== input || preparing
  const path = (output: string) =>
    "aging?" + queryString({ ...scope, lang, output, digest: data?.digest })
  const filtered = !!view || !!q.trim()
  function toggle(rows: Line[], add: boolean) {
    if (!data || waiting) return
    const next = new Map(selected)
    for (const row of rows) {
      if (add && available(row)) next.set(row.id, row)
      if (!add) next.delete(row.id)
    }
    if (next.size <= 100) select({ rows: next, digest: data.digest })
  }
  function turn(n: number) {
    update(queryString({ ...scope, page: n }))
    title.current?.scrollIntoView({ block: "start" })
  }
  function resetPage() {
    if (page !== 1) update(queryString(scope), { replace: true })
  }
  async function printAll() {
    prepare(true)
    try {
      const copy = await api<Sheet>(path("print"))
      setPaper(copy)
    } catch (e) {
      notice((e as Error).message, true)
      result.retry()
      prepare(false)
    }
  }
  useEffect(() => {
    if (!paper) return
    const frame = requestAnimationFrame(() => {
      if (paper.digest === data?.digest) window.print()
      setPaper(undefined)
      prepare(false)
    })
    return () => cancelAnimationFrame(frame)
  }, [paper, data?.digest])
  const printable = paper && paper.digest === data?.digest ? paper : undefined
  const partial = !printable && total && total.count !== data?.lines.length
  return (
    <>
      {!!partial && (
        <p className="only-print">
          {t(
            "当前为分页或筛选结果。请使用“打印对账单”获取完整的未结明细。",
            "This view is filtered or paged. Use Print statement for the complete account.",
          )}
        </p>
      )}
      <section ref={title} className={"card statement open-account" + (partial ? " noprint" : "")}>
        <div className="only-print">
          <Brand />
          <h1>{t("未结费用对账单", "Open statement")}</h1>
          <p>
            {workspace.name} · {data?.date}
          </p>
        </div>
        <div className="card-header">
          <div>
            <h2>{party}</h2>
            <small>
              {direction} · {currency} · {data?.date}
              {total && (
                <>
                  {" "}
                  · {total.count} {t("笔", "entries")}
                </>
              )}
            </small>
          </div>
          {data && total && (
            <div className="actions noprint">
              <DownloadButton
                path={path("xlsx")}
                name={"open-" + direction + "-" + currency + "-" + data.date + ".xlsx"}
                label={t("导出全部", "Export all")}
              />
              <button className="btn" disabled={waiting} onClick={printAll}>
                <Printer size={15} />
                {preparing ? t("准备打印…", "Preparing…") : t("打印对账单", "Print statement")}
              </button>
              {needsReview && (
                <Link
                  className="btn primary"
                  to={"/funds?" + queryString({ view: "fees", party, currency })}
                >
                  {t("申请付款", "Request payment")}
                </Link>
              )}
              {canPay && (
                <CrossPay
                  group={data}
                  disabled={!selected.size || waiting}
                  lines={chosen.map((l) => ({ ...l, charge: l.id, amount: l.balance }))}
                />
              )}
              {canPay && (
                <button
                  className="btn primary"
                  disabled={!selected.size || waiting}
                  onClick={() => show(choice)}
                >
                  <CheckCheck size={16} />
                  {t("合并核销", "Allocate payment")} · {selected.size}
                </button>
              )}
            </div>
          )}
        </div>
        <div className="filters account-tools noprint">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              maxLength={160}
              aria-label={t("查找未结明细", "Find open items")}
              placeholder={t("账单、费用、业务编号或项目", "Invoice, charge, job or item")}
              value={input}
              onChange={(e) => {
                setInput(e.target.value)
                resetPage()
              }}
            />
          </label>
          <select
            aria-label={t("结算状态", "Settlement status")}
            value={view}
            onChange={(e) => {
              setView(e.target.value)
              resetPage()
            }}
          >
            <option value="">{t("全部未结", "All open items")}</option>
            <option value="late">{t("已逾期", "Overdue")}</option>
            <option value="current">{t("未逾期", "Current")}</option>
            <option value="free">{t("无冻结或占用", "Without holds or reservations")}</option>
            <option value="held">{t("暂停核销", "On hold")}</option>
            <option value="reserved">{t("付款已申请", "Payment reserved")}</option>
          </select>
          {filtered && data && (
            <small>
              {t("符合条件", "Matched")} {data.matched.count} · {currency}{" "}
              {money(data.matched.balance, currency)}
            </small>
          )}
        </div>
        {stale && (
          <div className="account-stale noprint">
            <Flag danger>
              {t(
                "未结明细有变化，原选择已失效，请重新勾选。",
                "The open items changed. Select the lines again.",
              )}
            </Flag>
          </div>
        )}
        {canPay && !!selected.size && (
          <div className="account-selection noprint">
            <span>
              {t("已选", "Selected")} {selected.size} / 100 · {currency} {money(sum, currency)}
            </span>
            <button className="link" onClick={() => select(undefined)}>
              {t("清空选择", "Clear selection")}
            </button>
          </div>
        )}
        {!data ? (
          <Load {...result} />
        ) : !total ? (
          <Empty>{t("该组账单已结清或已作废。", "All charges here have been settled or voided.")}</Empty>
        ) : (
          <>
            {printable || data.lines.length ? (
              <LineTable
                data={printable || data}
                canPay={canPay && !printable}
                selected={selected}
                toggle={toggle}
                print={!!printable}
              />
            ) : (
              <Empty>
                {t("当前没有符合条件的明细。", "No lines match the current selection.")}
                {page > 1 && (
                  <button className="link" onClick={() => turn(1)}>
                    {t("返回第一页", "First page")}
                  </button>
                )}
              </Empty>
            )}
            {data.matched.count > data.limit && (
              <div className="noprint">
                <Pager page={page} total={data.matched.count} limit={data.limit} onPage={turn} />
              </div>
            )}
            <div className="card-header">
              <small className="noprint">
                {canPay
                  ? t(
                      "翻页和筛选时保留选择，单次最多 100 行。",
                      "Selections persist across pages and searches, up to 100 lines.",
                    )
                  : ""}
              </small>
              <h2>
                {t("未结合计", "Outstanding")} · {currency} {money(total.balance, currency)}
              </h2>
            </div>
          </>
        )}
      </section>
      {canPay && data && dialog?.digest === data.digest && (
        <Allocate lines={Array.from(dialog.rows.values())} data={data} close={() => show(undefined)} />
      )}
    </>
  )
}
