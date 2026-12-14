// SPDX-FileCopyrightText: 2026 yangbobo2021
import { paperText, type PaperLanguage } from "../paper-language"
import { money } from "../labels"
import { amount, type Bill } from "./data"

export function Paper({ bill: b, language }: { bill: Bill; language: PaperLanguage }) {
  const text = paperText(language)
  const ar = b.direction === "AR"
  const [title, enTitle] = b.gateway
    ? b.gateway.adjustment
      ? ["联运结算差额单", "Hub adjustment"]
      : ["联运费用结算单", "Hub settlement"]
    : ar
      ? ["货运费用账单", "Freight bill"]
      : ["供应商费用核对单", "Supplier bill reconciliation"]
  const former = !!b.approved_at
  return (
    <article className="only-print sheet bill-paper" lang={language === "dual" ? undefined : language}>
      <header>
        <div>
          <strong>{b.office.name}</strong>
          <h1>{language === "en" ? enTitle : title}</h1>
          {language === "dual" && <p>{enTitle}</p>}
        </div>
        <div className="numeric">
          <b>{b.reference || b.number}</b>
          <p>
            {b.number} · V{b.edition}
          </p>
        </div>
      </header>
      {!former && <h2>{text("待核对", "DRAFT")}</h2>}
      {b.state === "void" && <h2>{text("已冲销", "REVERSED")}</h2>}
      {b.state === "adjusting" && <h2>{text("更正待审", "CREDIT PENDING")}</h2>}
      {Number(b.credit) > 0 && b.state !== "void" && (
        <h2>{text("原始账单 · 已有更正单", "ORIGINAL BEFORE CREDITS")}</h2>
      )}
      {b.state === "held" && <h2>{text("有异议", "DISPUTED")}</h2>}
      {b.state === "cancelled" && <h2>{text("已撤销", "CANCELLED")}</h2>}
      <div className="bill-paper-address">
        <div>
          <small>{ar ? text("收款方", "Payee") : text("付款方", "Payer")}</small>
          <b>{b.office.name}</b>
          <p>{b.office.address}</p>
          {b.office.tax_id && (
            <p>
              {text("税号", "Tax ID")} {b.office.tax_id}
            </p>
          )}
        </div>
        <div>
          <small>{ar ? text("付款方", "Bill to") : text("收款方", "Supplier")}</small>
          <b>{b.party}</b>
          <p>{b.address}</p>
          {b.tax_id && (
            <p>
              {text("税号", "Tax ID")} {b.tax_id}
            </p>
          )}
        </div>
      </div>
      <div className="bill-paper-date">
        <span>
          {text("账单日", "Date")} {b.issue_on}
        </span>
        <span>
          {text("到期日", "Due")} {b.due_on}
        </span>
        <span>
          {text("币种", "Currency")} {b.currency}
        </span>
      </div>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>{text("单票 / 运输单号", "Job / Master / House", true)}</th>
            <th>{text("费用 / 说明", "Item / Details", true)}</th>
            <th className="numeric">{text("未税", "Net", true)}</th>
            <th className="numeric">{text("内含税", "Incl. tax", true)}</th>
            <th className="numeric">{text("合计", "Gross", true)}</th>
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
                  {s.reference && (
                    <div>
                      {text("参考号", "Ref.")} {s.reference}
                    </div>
                  )}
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
          {text("未税", "Net")} {money(b.net, b.currency)}　{text("税额", "Tax")}{" "}
          {money(b.tax, b.currency)}
        </p>
        <strong>
          {text("价税合计", "Total")} {amount(b.amount, b.currency)}
        </strong>
      </div>
      {b.memo && <p className="bill-paper-memo">{b.memo}</p>}
      <footer>
        {text(
          "此单据仅供运费结算与核对。法定税务凭证另行出具。",
          "For freight settlement and reconciliation. Any required tax document is issued separately.",
          true,
        )}
      </footer>
    </article>
  )
}
