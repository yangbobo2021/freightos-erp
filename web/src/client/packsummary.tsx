// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLang } from "../api"
import { type T, fields } from "../labels"
import { nameOf, categories } from "../movement"
import { Flag } from "../ui"
import { amount, type Job, type Manifest, type Total, type Line, columns } from "./packdata"

function notes(t: T, a: Line) {
  const size = a.length_cm ? [a.length_cm, a.width_cm, a.height_cm].map(amount).join(" × ") + " cm" : ""
  const cold = a.temp_min !== undefined ? amount(a.temp_min) + " – " + amount(a.temp_max) + " °C" : ""
  return [
    a.sku && "SKU " + a.sku,
    a.lot && t("批次 ", "Lot ") + a.lot,
    a.serial && "S/N " + a.serial,
    size,
    cold,
  ]
    .filter(Boolean)
    .join(" · ")
}
export function PackSummary({
  job: j,
  manifest: m,
  diff,
}: {
  job?: Job
  manifest: Manifest
  diff?: string[]
}) {
  const { t } = useLang()
  function row(name: string, total: Partial<Total>, compare = false) {
    return (
      <div className="pl-stats" key={name}>
        <b>{name}</b>
        {(["packages", "weight", "net", "volume"] as const).map((k) => (
          <span key={k} data-changed={compare && diff?.includes(k)}>
            {amount(total[k])}
          </span>
        ))}
      </div>
    )
  }
  return (
    <div className="pl-summary">
      <h3>
        {m.reference} · {t("装载汇总", "Handling units")}
      </h3>
      {diff && diff.length > 0 && (
        <Flag danger>
          {t("请与货代核对差异", "Reconcile with your forwarder")} ·{" "}
          {diff.map((k) => nameOf(t, fields, k)).join(" / ")}
        </Flag>
      )}
      <div className="pl-summary-rows">
        <div className="pl-stats pl-head">
          <b>{t("单元", "Unit")}</b>
          <span>{t("件数", "Pcs")}</span>
          <span>{t("毛重", "Gross")} kg</span>
          <span>{t("净重", "Net")} kg</span>
          <span>m³</span>
        </div>
        {m.groups.map((g) => row("#" + g.unit, g))}
        {row(t("合计", "Total"), m.totals, true)}
        {j &&
          row(
            t("单票", "Job"),
            {
              packages: j.packages ?? undefined,
              weight: j.weight ?? undefined,
              volume: j.volume ?? undefined,
            },
            true,
          )}
      </div>
      <h3>{t("包件明细", "Packed items")}</h3>
      <div className="pl-items">
        {m.lines.map((a) => (
          <article key={a.first}>
            <div>
              <b>#{a.unit}</b>
              <small>
                {t("件号", "Nos.")} {a.first}–{a.last}
              </small>
            </div>
            <div>
              <b>
                {a.goods} · {a.country}
              </b>
              <small>
                {nameOf(t, categories, a.category)} · {a.package_type} × {amount(a.packages)}
              </small>
              <small>{notes(t, a)}</small>
              {a.marks && (
                <small>
                  {nameOf(t, columns, "marks")} · {a.marks}
                </small>
              )}
            </div>
            <div>
              <b>
                {amount(a.weight)} kg · {amount(a.volume)} m³
              </b>
              {a.net != null && (
                <small>
                  {t("净重", "Net")} {amount(a.net)} kg
                </small>
              )}
            </div>
          </article>
        ))}
      </div>
      {m.note && <p>{m.note}</p>}
    </div>
  )
}
