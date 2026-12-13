// SPDX-FileCopyrightText: 2026 yangbobo2021
import { money } from "../labels"
import { amount, type Bill } from "./data"

export function Paper({ bill: b }: { bill: Bill }) {
  const ar = b.direction === "AR"
  const former = !!b.approved_at
  return (
    <article className="only-print sheet bill-paper">
      <header>
        <div>
          <strong>{b.office.name}</strong>
          <h1>{ar ? "货运费用账单" : "供应商费用核对单"}</h1>
          <p>{ar ? "Freight bill" : "Supplier bill reconciliation"}</p>
        </div>
        <div className="numeric">
          <b>{b.reference || b.number}</b>
          <p>
            {b.number} · V{b.edition}
          </p>
        </div>
      </header>
      {!former && <h2>待核对 · DRAFT</h2>}
      {b.state === "void" && <h2>已冲销 · REVERSED</h2>}
      {b.state === "adjusting" && <h2>更正待审 · CREDIT PENDING</h2>}
      {Number(b.credit) > 0 && b.state !== "void" && (
        <h2>原始账单 · 已有更正单 · ORIGINAL BEFORE CREDITS</h2>
      )}
      {b.state === "held" && <h2>有异议 · DISPUTED</h2>}
      {b.state === "cancelled" && <h2>已撤销 · CANCELLED</h2>}
      <div className="bill-paper-address">
        <div>
          <small>{ar ? "收款方 · Payee" : "付款方 · Payer"}</small>
          <b>{b.office.name}</b>
          <p>{b.office.address}</p>
          {b.office.tax_id && <p>税号 · Tax ID {b.office.tax_id}</p>}
        </div>
        <div>
          <small>{ar ? "付款方 · Bill to" : "收款方 · Supplier"}</small>
          <b>{b.party}</b>
          <p>{b.address}</p>
          {b.tax_id && <p>税号 · Tax ID {b.tax_id}</p>}
        </div>
      </div>
      <div className="bill-paper-date">
        <span>账单日 · Date {b.issue_on}</span>
        <span>到期日 · Due {b.due_on}</span>
        <span>币种 · Currency {b.currency}</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>
              单票 / 运输单号
              <br />
              Job / Master / House
            </th>
            <th>
              费用 / 说明
              <br />
              Item / Details
            </th>
            <th className="numeric">
              未税
              <br />
              Net
            </th>
            <th className="numeric">
              内含税
              <br />
              Incl. tax
            </th>
            <th className="numeric">
              合计
              <br />
              Gross
            </th>
          </tr>
        </thead>
        <tbody>
          {b.lines.map((l) => {
            const s = l.shipment
            return (
              <tr key={l.charge}>
                <td>{l.sequence}</td>
                <td>
                  {s.number} · {s.origin} – {s.destination}
                  {(s.master || s.house) && (
                    <div>
                      {s.master || "—"} / {s.house || "—"}
                    </div>
                  )}
                  {s.reference && <div>Ref. {s.reference}</div>}
                </td>
                <td>
                  {l.item}
                  {l.note && <div>{l.note}</div>}
                </td>
                {[l.net, l.tax, l.amount].map((v, i) => (
                  <td key={i} className="numeric">
                    {money(v, b.currency)}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
      <div className="bill-paper-sum">
        <p>
          未税 · Net {money(b.net, b.currency)}　税额 · Tax {money(b.tax, b.currency)}
        </p>
        <strong>价税合计 · Total {amount(b.amount, b.currency)}</strong>
      </div>
      {b.memo && <p className="bill-paper-memo">{b.memo}</p>}
      <footer>
        此单据仅供运费结算与核对。法定税务凭证另行出具。
        <br />
        For freight settlement and reconciliation. Any required tax document is issued separately.
      </footer>
    </article>
  )
}
