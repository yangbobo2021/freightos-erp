// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { amount } from "../billing/data"
import { directions, modes, nameOf, stageName } from "../movement"
import { stages } from "../labels"
import type { Item, Money, Recipient, Taxed } from "./data"

export function Totals({ values, expanded = false }: { values: (Money | Taxed)[]; expanded?: boolean }) {
  const { t } = useLang()
  return (
    <div className={"run-totals" + (expanded ? " split" : "")}>
      {values.map((v) => (
        <div key={v.currency}>
          <strong>{amount(v.amount, v.currency)}</strong>
          {expanded && "tax" in v && (
            <small>
              {t("未税", "Net")} {amount(v.net, v.currency)} · {t("内含税", "Tax")}{" "}
              {amount(v.tax, v.currency)}
            </small>
          )}
        </div>
      ))}
    </div>
  )
}

export function Party({ row: d }: { row: Recipient }) {
  const { t } = useLang()
  return (
    <div className="run-party">
      <div>
        <strong>{d.party}</strong>{" "}
        <span className="hint">
          {d.code}
          {d.site_label && " · " + d.site_label}
        </span>
      </div>
      <div className="hint">
        {[d.country, d.registration, d.address || t("地址未填", "No address on file")]
          .filter(Boolean)
          .join(" · ")}
      </div>
      <div className="hint">
        {d.days}
        {t(" 天账期", " days")} · {t("到期", "Due")} {d.due_on}
      </div>
    </div>
  )
}

export function Job({ row: r }: { row: Item }) {
  const { t } = useLang(),
    j = r.shipment
  const refs = [j.house, j.master, j.booking, j.reference].filter(Boolean)
  return (
    <div className="run-job">
      <Link target="_blank" rel="noreferrer" className="link" to={"/shipments/" + j.id + "?tab=charges"}>
        {j.number}
      </Link>
      <span>
        {j.origin} → {j.destination}
      </span>
      <small>
        {[
          nameOf(t, modes, j.mode),
          nameOf(t, directions, j.direction),
          stageName(t, r.stage, j) || nameOf(t, stages, r.stage),
        ].join(" · ")}
      </small>
      {refs.length > 0 && <small>{Array.from(new Set(refs)).join(" · ")}</small>}
    </div>
  )
}
export function Fee({ row: r }: { row: Item }) {
  return (
    <div className="run-fee">
      <strong>{r.item}</strong>
      <small>
        <Link className="link" to={"/charges/" + r.id} target="_blank" rel="noreferrer">
          {r.number}
        </Link>{" "}
        · {r.created_on}
      </small>
    </div>
  )
}
