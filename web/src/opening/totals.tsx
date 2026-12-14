// SPDX-FileCopyrightText: 2026 yangbobo2021
import { CircleCheck, CircleAlert, FileCheck2 } from "lucide-react"
import { useLang } from "../api"
import { money } from "../labels"
import { directions, modes } from "../movement"
import { Flag } from "../ui"
import { controls, milli, side, type Summary } from "./model"

export function Totals({ summary: s }: { summary: Summary }) {
  const { t } = useLang()
  if ("jobs" in s) {
    const labels = [
      t("方式与方向", "Mode and direction"),
      t("单票", "Shipments"),
      t("新主单", "New masters"),
      t("柜数", "Containers"),
      t("件数", "Pieces"),
      t("毛重 kg", "Gross kg"),
      t("节点", "Milestones"),
      t("分段", "Legs"),
      t("货物行", "Cargo lines"),
      t("交接待办", "Follow-ups"),
    ]
    const row = (r: typeof s | (typeof s.totals)[number]) =>
      [
        r.jobs,
        r.masters,
        r.boxes,
        r.packages,
        money(r.weight),
        r.events,
        r.legs,
        r.cargo,
        r.followups,
      ].map((value, i) => (
        <td key={i} className="numeric">
          <span className="ob-key" aria-hidden>
            {labels[i + 1]}
          </span>
          {value}
        </td>
      ))
    return (
      <section className="card ob-counts ob-job-count">
        <div className="card-header">
          <h2>
            <FileCheck2 size={17} />
            {t("交接清单", "Handover summary")}
          </h2>
          <span className="hint">{s.zone}</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {labels.map((label, i) => (
                  <th key={label} className={i ? "numeric" : ""}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {s.totals.map((r) => (
                <tr key={r.mode + r.direction}>
                  <td>
                    {t(...modes[r.mode])} · {t(...directions[r.direction])}
                  </td>
                  {row(r)}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th>{t("合计", "Total")}</th>
                {row(s)}
              </tr>
            </tfoot>
          </table>
        </div>
        {(s.missing > 0 || s.unassigned > 0) && (
          <div className="ob-note">
            <Flag>
              {t(
                "件重未齐 " +
                  s.missing +
                  " 票，尚未分派 " +
                  s.unassigned +
                  " 票。合计只含已填写的件数和毛重。",
                s.missing +
                  " incomplete quantities or weights, " +
                  s.unassigned +
                  " unassigned. Totals include only the known pieces and weights.",
              )}
            </Flag>
          </div>
        )}
      </section>
    )
  }
  const labels = [
    t("方向与币种", "Side and currency"),
    t("原单数", "Bills"),
    t("原单金额", "Original"),
    t("已结金额", "Settled"),
    t("已抵减", "Credits"),
    t("转入余额", "Carried in"),
  ]
  return (
    <section className="card ob-counts ob-sum">
      <div className="card-header">
        <h2>
          <FileCheck2 size={17} />
          {t("未结余额核对", "Outstanding balances")}
        </h2>
        <span className="hint">
          {t("按方向和原币分别核对", "Reconcile each side and currency separately")}
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {labels.map((v, i) => (
                <th key={v} className={i ? "numeric" : ""}>
                  {v}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {s.totals.map((r) => (
              <tr key={r.direction + r.currency}>
                <td>
                  <b>{side(r.direction, t)}</b> · {r.currency}
                </td>
                <td className="numeric">
                  <span className="ob-key" aria-hidden>
                    {labels[1]}
                  </span>
                  {r.count}
                </td>
                {[r.original, r.settled, r.credits, r.balance].map((n, i) => (
                  <td key={i} className={i === 3 ? "numeric strong accent" : "numeric"}>
                    <span className="ob-key" aria-hidden>
                      {labels[i + 2]}
                    </span>
                    {money(n, r.currency)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export function Control({
  summary,
  data,
  change,
}: {
  summary: Summary
  data: Record<string, string>
  change?: (v: Record<string, string>) => void
}) {
  const { t } = useLang()
  const lines = controls(summary, t)
  const checked = lines.filter(([key, , value]) => milli(value) === milli(data[key] || "")).length
  return (
    <section className="card">
      <div className="card-header">
        <h2>{t("原系统控制总额", "Source control totals")}</h2>
        <strong aria-live="polite" className={checked === lines.length ? "accent" : ""}>
          {t("已核对 ", "Matched ")}
          {checked} / {lines.length}
        </strong>
      </div>
      {change && (
        <p className="ob-note hint">
          {t(
            "请从旧系统的独立汇总表录入。全部相符后才可送审。",
            "Enter values from the independent source report. Every total must match before submission.",
          )}
        </p>
      )}
      <div className="ob-controls">
        {lines.map(([key, label, value]) => {
          const v = data[key] || ""
          const ok = milli(v) === milli(value)
          const entered = v !== ""
          return (
            <label key={key} className={"ob-check " + (ok ? "verified" : entered ? "diff" : "")}>
              <span>{label}</span>
              {change ? (
                <input
                  aria-label={label}
                  type="text"
                  inputMode="decimal"
                  required
                  autoComplete="off"
                  maxLength={22}
                  placeholder={t("原系统合计", "Source total")}
                  aria-invalid={!ok && entered}
                  value={v}
                  onChange={(e) => change({ ...data, [key]: e.target.value.trim() })}
                />
              ) : (
                <b>{v || "—"}</b>
              )}
              <small>
                {ok ? (
                  <>
                    <CircleCheck size={15} />
                    {t("相符", "Matched")}
                  </>
                ) : entered ? (
                  <>
                    <CircleAlert size={15} />
                    {t("与表中合计不符", "Differs from file")}
                  </>
                ) : (
                  t("等待核对", "Awaiting check")
                )}
              </small>
            </label>
          )
        })}
      </div>
    </section>
  )
}
