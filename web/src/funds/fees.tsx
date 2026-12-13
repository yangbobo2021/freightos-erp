// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Search } from "lucide-react"
import { queryString, useApp, useDebounced, useLang, useQuery } from "../api"
import { day, precision } from "../labels"
import { Empty, Flag, FormFooter, Load, Modal, Pager, useSubmit } from "../ui"
import type { Charge, Page } from "../types"
import { amount, decimal, thousandths } from "../billing/data"
import type { Order } from "./model"
import { compatible } from "../billing/cash"

type Scope = {
  charge?: string | null
  party?: string | null
  currency?: string | null
  shipment?: string | null
}
type Props = { o?: Order; scope?: Scope; close: () => void }
export function ChooseFees({ o, scope, close }: Props) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp(),
    navigate = useNavigate()
  const [page, go] = useState(1)
  const [filter, search] = useState("")
  const q = useDebounced(filter)
  const [fees, select] = useState<Charge[]>([])
  const [values, edit] = useState<Record<number, string>>({})
  const query = useQuery<Page<Charge>>(
    "charges?" +
      queryString({
        payable: 1,
        direction: o?.direction || "AP",
        ...scope,
        ...(o ? { party: o.party, shipment: o.shipment, currency: o.currency } : {}),
        q,
        page,
        limit: 8,
      }),
  )
  const c = o?.currency || fees[0]?.currency
  const total = fees.reduce((n, x) => n + thousandths(values[x.id]), 0n)
  const value = c ? decimal(total, precision(c)) : "0"
  function toggle(x: Charge, checked: boolean) {
    if (!checked) {
      select(fees.filter((r) => r.id !== x.id))
      return
    }
    const max = thousandths(x.outstanding)
    const left = o ? thousandths(o.remaining) - total : max
    edit({
      ...values,
      [x.id]: left <= 0n ? "" : left < max ? decimal(left, precision(x.currency)) : x.outstanding,
    })
    select([...fees, x])
  }
  const label = o ? t("抵扣预款", "Apply advance") : t("申请付款", "Request payment")
  const save = useSubmit(async (form, key) => {
    if (!fees.length || !total) throw Error(t("请选择待核销费用", "Select open charges"))
    const items = fees.map((x) => ({ charge: x.id, version: x.version, amount: values[x.id] }))
    const r = await api<Order>(o ? "funds/" + o.id + "/offset" : "funds", {
      key,
      version: o?.version,
      data: { ...Object.fromEntries(form), items, ...(o ? {} : { kind: "payment", amount: value }) },
    })
    notice(o ? t("预款已抵扣", "Deposit applied") : t("已申请付款", "Payment requested"))
    refresh()
    close()
    navigate("/funds/" + r.id)
  })
  return (
    <Modal title={label} size="large" locked={save.busy} close={close}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          {o ? (
            <Flag>
              {o.party} · {o.job} · {t("可用余额", "Available")} {amount(o.remaining, c)}
            </Flag>
          ) : (
            <small>
              {t(
                "可选择同一供应商、同币种的多笔应付。已申请的费用不重复列出。",
                "Choose one supplier and currency. Fees reserved by a request are excluded.",
              )}
            </small>
          )}
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              aria-label={t("筛选费用", "Filter fees")}
              value={filter}
              onChange={(e) => {
                go(1)
                search(e.target.value)
              }}
              placeholder={t("往来单位、单票、账单号", "Party, job, reference")}
            />
          </label>
          {!query.data ? (
            <Load {...query} />
          ) : query.data.count ? (
            <section className="card">
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("应结费用", "Open charge")}</th>
                      <th>{t("单票 / 账单", "Job / Invoice")}</th>
                      <th>{t("往来单位", "Party")}</th>
                      <th className="numeric">{t("余额", "Balance")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {query.data.results.map((x) => {
                      const checked = fees.some((f) => x.id === f.id)
                      const disabled =
                        !!x.origin?.held ||
                        (!checked && ((!!fees.length && !compatible(fees[0], x)) || fees.length >= 100))
                      return (
                        <tr key={x.id}>
                          <td>
                            <input
                              className="bill-pickbox"
                              type="checkbox"
                              checked={checked}
                              disabled={disabled}
                              onChange={(e) => toggle(x, e.target.checked)}
                              aria-label={t("选择", "Choose") + " " + x.number}
                            />
                            <Link className="link" to={"/charges/" + x.id}>
                              {x.number}
                            </Link>
                            <div className="hint">
                              {x.origin?.held ? t("暂停核销", "On hold") : x.item}
                            </div>
                          </td>
                          <td>
                            {x.shipment_number}
                            <div className="hint">{x.invoice}</div>
                          </td>
                          <td>{x.party}</td>
                          <td className="numeric">{amount(x.outstanding, x.currency)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              {query.data.count > 8 && (
                <Pager page={page} total={query.data.count} limit={8} onPage={go} />
              )}
            </section>
          ) : (
            <Empty>
              {t(
                "没有可选费用，请核对单位、币种和占用情况。",
                "No matching fees. Check party, currency and pending requests.",
              )}
            </Empty>
          )}
          {!!fees.length && (
            <>
              <div className="settle-items">
                {fees.map((x) => (
                  <label key={x.id}>
                    <span>
                      {x.item} · {x.number}
                      <small>
                        {x.invoice} · {amount(x.outstanding, x.currency)}
                      </small>
                    </span>
                    <input
                      aria-label={t("分摊", "Allocation") + " " + x.number}
                      type="number"
                      required
                      step={10 ** -precision(c)}
                      min={10 ** -precision(c)}
                      max={x.outstanding}
                      value={values[x.id]}
                      onChange={(e) => edit({ ...values, [x.id]: e.target.value })}
                    />
                  </label>
                ))}
              </div>
              <div className="actions">
                <b>
                  {fees[0].party} · {amount(value, c)}
                </b>
                <button type="button" className="link" onClick={() => select([])}>
                  {t("清空选择", "Clear")}
                </button>
              </div>
              <div className="form-grid">
                <label>
                  {o ? t("抵扣日期", "Application date") : t("计划付款日", "Planned date")}
                  <input
                    type="date"
                    min={o?.last_on || undefined}
                    max={o ? day() : undefined}
                    defaultValue={day()}
                    name={o ? "applied_on" : "planned_on"}
                    required
                  />
                </label>
                {!o && (
                  <label>
                    {t("付款用途", "Purpose")}
                    <input name="reason" required maxLength={300} />
                  </label>
                )}
                <label>
                  {o ? t("抵扣依据", "Application evidence") : t("申请依据", "Supporting reference")}
                  <input name="evidence" required maxLength={300} />
                </label>
              </div>
            </>
          )}
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          submit={o ? t("确认抵扣", "Apply advance") : t("提交付款申请", "Submit request")}
        />
      </form>
    </Modal>
  )
}
