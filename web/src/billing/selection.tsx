// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ChevronDown, RefreshCw, X } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { precision } from "../labels"
import { amount, side, stateOf, decimal, thousandths, type Summary } from "./data"
import { Cash, compatible } from "./cash"

export function payable(b: Summary) {
  return b.state === "issued" && thousandths(b.balance) > 0n
}

export function Selection({ bills, choose }: { bills: Summary[]; choose: (b: Summary[]) => void }) {
  const { t } = useLang()
  const { workspace, refresh } = useApp()
  const [cash, apply] = useState<"request" | "cash">()
  const [expanded, toggle] = useState(false)
  const latest = useQuery<Summary[]>("bills/selection?ids=" + bills.map((b) => b.id).join(","))
  const current = new Map(latest.data?.map((b) => [b.id, b]))
  const checked = bills.map((before) => {
    const now = current.get(before.id)
    const usable = now && payable(now) && compatible(before, now)
    const changed = !usable || now.version !== before.version || now.balance !== before.balance
    return { before, now, usable, changed }
  })
  const first = bills[0]
  const c = first.currency
  const ready = !!latest.data && !latest.loading
  const changed = ready && checked.some((item) => item.changed)
  const lines = checked.reduce((n, row) => n + (row.now?.open_items || 0), 0)
  const over = ready && !changed && lines > 100
  const disable = !ready || changed || over
  const expandedList = expanded || changed || over
  const total = decimal(
    bills.reduce((n, row) => n + thousandths(row.balance), 0n),
    precision(c),
  )
  return (
    <section className="bill-cart" aria-label={t("已选账单", "Selected bills")}>
      <div className="bill-cart-owner">
        <div>
          <b>{first.party}</b> · {side(first.direction, t)}
        </div>
        <button
          type="button"
          className="plain link"
          disabled={changed || over}
          aria-expanded={expandedList}
          onClick={() => toggle(!expanded)}
        >
          {t("已选 " + bills.length + " 张", bills.length + " selected")}
          {!disable && " · " + t("未结 ", "Balance ") + amount(total, c)}
          {!changed && !over && <ChevronDown size={14} />}
        </button>
      </div>
      <div className="actions">
        <button type="button" className="btn" disabled={latest.loading} onClick={refresh}>
          <RefreshCw size={14} />
          {t("复查余额", "Recheck")}
        </button>
        <button type="button" className="btn" onClick={() => choose([])}>
          {t("清空选择", "Clear")}
        </button>
        {first.direction === "AP" && (
          <button
            type="button"
            className="btn primary"
            disabled={disable}
            onClick={() => apply("request")}
          >
            {t("申请付款", "Request payment")} · {bills.length}
          </button>
        )}
        {!(first.direction === "AP" && workspace.payment_review) && (
          <button
            type="button"
            className={first.direction === "AP" ? "btn" : "btn primary"}
            disabled={disable}
            onClick={() => apply("cash")}
          >
            {t("按账单核销", "Apply by bill")} · {bills.length}
          </button>
        )}
      </div>
      {latest.loading ? (
        <p role="status">{t("正在核对所选账单…", "Checking selected bills…")}</p>
      ) : latest.error ? (
        <p role="alert">{latest.error}</p>
      ) : changed ? (
        <p role="alert">
          {t(
            "账单已变化。请核对下方差异，确认最新余额或移除账单。",
            "Some bills changed. Review the differences below, confirm the updated balances or remove the bills.",
          )}
        </p>
      ) : over ? (
        <p role="alert">
          {t(
            "本次共 " + lines + " 行未结费用。请分批选择，每次最多 100 行。",
            lines + " open charges. Select up to 100 lines per batch.",
          )}
        </p>
      ) : bills.length === 100 ? (
        <p role="status">{t("已达单次 100 张的上限。", "Selection limit of 100 bills reached.")}</p>
      ) : null}
      {expandedList && (
        <ul className="bill-selection">
          {checked.map(({ before, now, changed, usable }) => (
            <li key={before.id}>
              <div>
                <b>{before.number}</b>
                {before.number !== before.reference && " · " + before.reference}
                <small>
                  {t("到期 ", "Due ")}
                  {before.due_on} · {amount(before.balance, c)}
                </small>
              </div>
              {ready && changed && (
                <div className="negative">
                  {now ? (
                    <>
                      {stateOf(now, t)} · {amount(now.balance, now.currency)}
                      {usable && (
                        <button
                          type="button"
                          className="btn"
                          onClick={() => choose(bills.map((b) => (b.id === now.id ? now : b)))}
                        >
                          {t("采用最新余额", "Use updated balance")}
                        </button>
                      )}
                    </>
                  ) : (
                    t("已不可用", "No longer available")
                  )}
                </div>
              )}
              <button
                type="button"
                className="icon"
                aria-label={t("移除 ", "Remove ") + before.number}
                onClick={() => choose(bills.filter((b) => b.id !== before.id))}
              >
                <X size={16} />
              </button>
            </li>
          ))}
        </ul>
      )}
      {cash && (
        <Cash
          bills={bills}
          request={cash === "request"}
          close={() => {
            apply(undefined)
            latest.retry()
          }}
        />
      )}
    </section>
  )
}
