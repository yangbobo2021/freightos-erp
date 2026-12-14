// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { money, timestamp } from "../labels"
import {
  buckets,
  ageNames,
  eventNames,
  type Event,
  type OpenItem,
  type Summary,
  type Period,
} from "../statements/data"
import { type Vocabulary, nameOf } from "../movement"
import { Flag } from "../ui"
import "./invoices.css"
import "./clientstatements.css"

export type StatementCopy = {
  number: string
  period: Period
  office: string
  summary: Summary
  history: Omit<Event, "reference" | "charge" | "number" | "shipment" | "remittance" | "transaction">[]
  open: Omit<OpenItem, "number" | "shipment" | "charge">[]
}

export type Message = { at: string; kind: string; note: string; actor?: string; evidence?: string }
export const status: Vocabulary = {
  pending: ["待核对", "To review"],
  issue: ["有差异", "Discrepancy"],
  answered: ["财务已答复", "Finance replied"],
  agreed: ["核对一致", "Agreed"],
}

export function Exchange({ list }: { list: Message[] }) {
  const { t } = useLang()
  return (
    <div className="if-lines">
      {list.map((x, i) => (
        <div key={i}>
          <div className="if-ends">
            <b>{nameOf(t, status, x.kind)}</b>
            <small>
              {x.actor} · {timestamp(x.at)}
            </small>
          </div>
          {x.note && <p>{x.note}</p>}
          {x.evidence && (
            <small>
              {t("内部依据", "Internal evidence")} · {x.evidence}
            </small>
          )}
        </div>
      ))}
    </div>
  )
}

export function StatementPaper({
  doc,
  links = {},
}: {
  doc: StatementCopy
  links?: Record<string, number>
}) {
  const { t } = useLang()
  const { summary: s, period: p } = doc
  const m = (x: string) => money(x, s.currency)
  const age = ageNames(t)
  const charges = [
    [t("期初未结", "Opening"), s.opening],
    ...(s.transfer ? [[t("期初迁入净额", "Net carried in"), s.transfer]] : []),
    [t("本期开立", "Billed"), s.booked],
    [t("冲减", "Credits"), s.credits],
    [t("收款核销", "Receipts applied"), s.bank],
    [t("收款冲回", "Receipts reversed"), s.reversed],
    ...(s.fx_applied ? [[t("异币抵账净额", "Net cross-currency settlement"), s.fx_applied]] : []),
    [t("预款抵扣", "Advances applied"), s.offset],
    [t("抵扣冲回", "Advances restored"), s.restored],
    [t("期末未结", "Closing"), s.closing],
  ]
  const prepaid = [
    [t("期初预款", "Opening advances"), s.advance_opening],
    [t("本期预收", "Advances"), s.advances],
    [t("退回", "Refunded"), s.refunds],
    [t("抵扣", "Applied"), s.offset],
    [t("抵扣冲回", "Restored"), s.restored],
    [t("期末可用", "Unused at close"), s.available],
  ]
  const names = eventNames(t)
  return (
    <div className="if-paper sc-report">
      <div className="if-ends">
        <div>
          <small>
            {doc.office} · {doc.number}
          </small>
          <h2>{t("往来对账单", "Statement of account")}</h2>
        </div>
        <div>
          <strong>
            {s.party} · {s.currency}
          </strong>
          <small>
            {p.from_on} → {p.as_of}
          </small>
        </div>
      </div>
      {s.inferred && (
        <Flag>
          {t(
            "部分开立日按现存凭据推定，已在对应行标明。",
            "Some issue dates have been inferred. See marked rows.",
          )}
        </Flag>
      )}
      <div className="sc-tables">
        {[charges, prepaid].map((group, i) => (
          <div key={i}>
            <h3>{i === 0 ? t("应付货代", "Due to forwarder") : t("预款", "Advances")}</h3>
            {group.map(([k, v]) => (
              <div className="if-ends" key={k}>
                <span>{k}</span>
                <b>{m(v)}</b>
              </div>
            ))}
          </div>
        ))}
      </div>
      <div className="if-ends">
        <span>
          {t("本期现金净额", "Net cash")} · {m(s.cash)}
          {s.fx_cash && (
            <small>
              {t("其中异币收付净额", "Including cross-currency cash")} · {m(s.fx_cash)}
            </small>
          )}
        </span>
        <span>
          {t("本期净税额", "Net tax")} · {m(s.tax)}
        </span>
      </div>
      <h3>
        {t("期末账龄", "Aging at close")} · {t("逾期", "Overdue")} {m(s.overdue)}
      </h3>
      <div className="sc-bands">
        {buckets.map((k, i) => (
          <div key={k}>
            <small>{age[i]}</small>
            <b>{m(s[k])}</b>
          </div>
        ))}
      </div>
      <h3>
        {t("期末未结", "Open items")} · {s.count}
      </h3>
      {doc.open.length > 0 && (
        <div className="if-lines">
          {doc.open.map((l, i) => (
            <div key={i} className="if-ends">
              <div>
                {Object.prototype.hasOwnProperty.call(links, l.invoice) ? (
                  <Link className="link" to={"/client/bills/" + links[l.invoice]}>
                    {l.invoice} ↗
                  </Link>
                ) : (
                  <b>{l.invoice}</b>
                )}
                <p>{[l.job, l.item].filter(Boolean).join(" · ")}</p>
                <small>
                  {l.issued}
                  {l.inferred && " *"} → {l.due}{" "}
                  {l.days > 0 && " · " + t("逾期 " + l.days + " 天", l.days + " days overdue")}
                </small>
              </div>
              <div>
                <strong>{m(l.balance)}</strong>
                <small>
                  {m(l.amount)} · {t("已核销", "Applied")} {m(l.paid)}
                </small>
              </div>
            </div>
          ))}
        </div>
      )}
      <h3>
        {t("期间变动", "Activity")} · {s.items}
      </h3>
      {!!doc.history.length && (
        <div className="if-lines">
          {doc.history.map((e, i) => (
            <div key={i} className="if-ends">
              <div>
                <b>
                  {e.day}
                  {e.inferred && " *"} · {names[e.event]}
                </b>
                <p>{[e.invoice, e.job, e.item].filter(Boolean).join(" · ")}</p>
              </div>
              <div>
                <b>
                  {t("未结", "Due")} {m(e.delta)} → {m(e.balance)}
                  {e.cash_delta && (
                    <small>
                      {t("银行变动", "Bank change")} · {m(e.cash_delta)}
                    </small>
                  )}
                </b>
                <small>
                  {t("预款", "Advances")} {m(e.funds)} → {m(e.available)}
                </small>
              </div>
            </div>
          ))}
        </div>
      )}
      <small>
        {t(
          "按业务发生日列示截至期末的余额。变动行依次列出本次增减和变动后的余额。",
          "Balances at the cutoff use effective dates. Each line shows change and resulting balance.",
        )}
      </small>
    </div>
  )
}
