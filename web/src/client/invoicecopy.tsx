// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLang } from "../api"
import { money } from "../labels"
import "./invoices.css"

type Line = {
  sequence: number
  item: string
  amount: string
  tax: string
  net: string
  note: string
  shipment: { number: string; house: string; reference: string; origin: string; destination: string }
}
export type InvoiceCopy = {
  number: string
  edition: number
  reference: string
  party: string
  currency: string
  issue_on: string
  due_on: string
  office: { name: string; address: string; tax_id: string; country: string }
  address: string
  tax_id: string
  memo: string
  amount: string
  tax: string
  net: string
  items: number
  jobs: number
  lines: Line[]
}

export function OriginalBill({ body: b }: { body: InvoiceCopy }) {
  const { t } = useLang()
  const moneyOf = (x: string) => money(x, b.currency)
  return (
    <div className="if-paper">
      <div className="if-ends">
        <h2>{t("运费账单原件", "Freight bill")}</h2>
        <b>
          {b.reference} · V{b.edition}
        </b>
      </div>
      <section className="if-people">
        <div>
          <small>{t("开立方", "Issued by")}</small>
          <strong>{b.office.name}</strong>
          {b.office.address}
          <small>{[b.office.country, b.office.tax_id].filter(Boolean).join(" · ")}</small>
        </div>
        <div>
          <small>{t("结算方", "Bill to")}</small>
          <strong>{b.party}</strong>
          {b.address}
          <small>{b.tax_id}</small>
        </div>
      </section>
      <div className="if-ends">
        <span>
          {t("开立日", "Issued")} {b.issue_on}
        </span>
        <span>
          {t("到期日", "Due")} {b.due_on}
        </span>
        <b>{b.currency}</b>
      </div>
      <div className="if-lines">
        {b.lines.map((l) => (
          <div key={l.sequence} className="if-ends">
            <div>
              <b>
                {l.sequence}. {l.item}
              </b>
              <p>
                {[l.shipment.number, l.shipment.house, l.shipment.reference].filter(Boolean).join(" · ")}
              </p>
              <small>
                {l.shipment.origin} → {l.shipment.destination}
              </small>
              {l.note && <p>{l.note}</p>}
            </div>
            <div>
              <strong>{moneyOf(l.amount)}</strong>
              <small>
                {t("含税额", "Tax included")} {moneyOf(l.tax)}
              </small>
            </div>
          </div>
        ))}
      </div>
      <div className="if-ends">
        <span>
          {t("未税", "Net")} {moneyOf(b.net)} · {t("内含税", "Tax")} {moneyOf(b.tax)}
        </span>
        <strong>
          {t("原单合计", "Gross")} · {b.currency} {moneyOf(b.amount)}
        </strong>
      </div>
      {b.memo && <p>{b.memo}</p>}
      <small>
        {b.number} ·{" "}
        {t(
          "用于核对运费。正式税务凭证另行取得。",
          "For freight reconciliation. Obtain tax documentation separately.",
        )}
      </small>
    </div>
  )
}
