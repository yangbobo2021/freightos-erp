// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ChevronRight } from "lucide-react"
import { useDesk } from "../companion/view"
import { combine, fmt, useText, type Answer, type Frame, type Update } from "./data"

const colors = ["#007e73", "#4e84b8", "#de9850", "#846eb3", "#4baf9d", "#ad6177", "#659643"]
export function Rollup({ data, update }: { data: Answer; update: Update }) {
  const { view } = useDesk(),
    { t, metric, label, show } = useText(data.fields)
  const [pick, set] = useState(""),
    [unit, choose] = useState("")
  const groups = data.groups.length ? data.groups : [{ values: {}, metrics: data.totals }]
  const field =
    pick in data.totals ? pick : Object.keys(data.totals).find((k) => k !== "count") || "count"
  const units = data.totals[field].map((x) => x.unit)
  const focus = units.includes(unit) ? unit : units[0]
  const rows = groups.map((g, i) => {
    const tag =
      Object.entries(g.values)
        .map(([k, v]) => show(k, v))
        .join(" · ") || t("全部命中", "All matches")
    const x = g.metrics[field]?.find((d) => d.unit === focus)
    return { g, tag, x, v: x?.value == null ? null : Number(x.value), color: colors[i % colors.length] }
  })
  const values = rows.map((r) => r.v ?? 0)
  const max = values.reduce((n, x) => Math.max(n, Math.abs(x)), 0) || 1
  const sum = values.reduce((a, b) => a + b, 0)
  const hasNeg = values.some((v) => v < 0)
  const shape = view.definition?.chart || "bar"
  const circle = shape === "donut" && sum > 0 && !hasNeg
  const chart = view.layout === "chart"
  const [hover, highlight] = useState<number>()
  function drill(group: Frame) {
    const clauses = Object.entries(group.values).map(([k, v]) =>
      v == null || v === "" ? { field: k, op: "missing" } : { field: k, op: "eq", value: v },
    )
    if (!clauses.length) return
    update({
      definition: { ...view.definition, where: combine(view.definition?.where, clauses) },
      group: [],
      layout: "table",
    })
  }
  let offset = 0
  const x = (i: number) => 12 + (556 * i) / Math.max(1, rows.length - 1)
  const y = (v: number) => (hasNeg ? 90 - (78 * v) / max : 168 - (154 * v) / max)
  if (!data.counts.matched) return null
  return (
    <>
      {Object.keys(data.totals).length > 1 && (
        <div className="ex-total">
          {Object.entries(data.totals)
            .filter(([k]) => k !== "count")
            .map(([k, items]) => (
              <button
                key={k}
                className="plain"
                aria-pressed={chart && field === k}
                onClick={() => {
                  set(k)
                  if (!chart) update({ layout: "chart" })
                }}
              >
                <span>{metric(k)}</span>
                <strong>{items.map((x) => fmt(x.value, x.unit)).join(" · ")}</strong>
                {items.some((x) => x.missing > 0) && (
                  <small>
                    {t("缺失", "Missing")} {items.reduce((n, x) => n + x.missing, 0)}
                  </small>
                )}
              </button>
            ))}
        </div>
      )}
      {(data.groups.length > 0 || chart) && (
        <section className="ex-rollup">
          <div className="ex-line">
            <strong>{view.group?.map(label).join(" / ") || t("全量汇总", "Grand total")}</strong>
            <select
              aria-label={t("比较指标", "Measure to compare")}
              value={field}
              onChange={(e) => set(e.target.value)}
            >
              {Object.keys(data.totals).map((k) => (
                <option key={k} value={k}>
                  {metric(k)}
                </option>
              ))}
            </select>
            {units.length > 1 && (
              <select
                aria-label={t("比较单位", "Comparison unit")}
                value={focus}
                onChange={(e) => choose(e.target.value)}
              >
                {units.map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
            )}
            <small>
              {data.groups.length
                ? t("选择分组查看明细", "Choose a group to inspect")
                : t("添加分组以比较各组", "Group to compare")}
            </small>
          </div>
          {chart && shape === "donut" && !circle && (
            <p>
              {t(
                "有负值或合计为零，改用条形图。",
                "Showing bars because the total is zero or values are negative.",
              )}
            </p>
          )}
          <div className={circle && chart ? "ex-donut" : "ex-bars"}>
            {chart && circle && (
              <svg viewBox="0 0 200 200" role="img" aria-label={metric(field)}>
                {rows.map((r, i) => {
                  const part = (100 * (r.v || 0)) / sum,
                    start = offset
                  offset += part
                  if (part <= 0) return null
                  return (
                    <circle
                      key={i}
                      cx="100"
                      cy="100"
                      r="75"
                      pathLength="100"
                      fill="none"
                      strokeWidth={hover === i ? 31 : 24}
                      stroke={r.color}
                      strokeDasharray={part + " " + (100 - part)}
                      strokeDashoffset={-start}
                      transform="rotate(-90 100 100)"
                      onMouseEnter={() => highlight(i)}
                      onMouseLeave={() => highlight(undefined)}
                    >
                      <title>{r.tag + " · " + fmt(r.x?.value, focus)}</title>
                    </circle>
                  )
                })}
                <text x="100" y="106" textAnchor="middle" fill="var(--ink)">
                  {hover !== undefined && rows[hover] ? fmt(rows[hover].v, focus) : fmt(sum, focus)}
                </text>
              </svg>
            )}
            {chart && shape === "line" && (
              <svg viewBox="0 0 580 190" role="img" aria-label={metric(field)}>
                <path stroke="#c7d8da" d={"M12 " + y(0) + " H568"} />
                <path
                  stroke="#007e73"
                  fill="none"
                  strokeWidth="2.5"
                  d={rows
                    .map((r, i) =>
                      r.v === null
                        ? ""
                        : (i && rows[i - 1].v !== null ? "L" : "M") + x(i) + " " + y(r.v),
                    )
                    .join(" ")}
                />
                {rows.map(
                  (r, i) =>
                    r.v !== null && (
                      <circle
                        key={i}
                        cx={x(i)}
                        cy={y(r.v)}
                        r={hover === i ? 6 : 3.25}
                        fill="#007e73"
                        onMouseEnter={() => highlight(i)}
                        onMouseLeave={() => highlight(undefined)}
                      >
                        <title>{r.tag + " · " + fmt(r.v, focus)}</title>
                      </circle>
                    ),
                )}
              </svg>
            )}
            <div className="ex-points">
              {rows.map((r, i) => (
                <button
                  key={i}
                  className={hover === i ? "active" : ""}
                  onClick={() => drill(r.g)}
                  disabled={!data.groups.length || !!data.captured}
                  onMouseEnter={() => highlight(i)}
                  onMouseLeave={() => highlight(undefined)}
                >
                  {circle && chart && <i style={{ background: r.color }} />}
                  <span className="truncate" title={r.tag}>
                    {r.tag}
                  </span>
                  {!(chart && circle) && (
                    <div className="ex-track">
                      <i
                        style={{
                          width: (Math.abs(r.v || 0) / max) * (hasNeg ? 50 : 100) + "%",
                          marginLeft: hasNeg
                            ? (r.v ?? 0) >= 0
                              ? "50%"
                              : 50 - (Math.abs(r.v || 0) / max) * 50 + "%"
                            : "0",
                          background: (r.v ?? 0) < 0 ? "#c96349" : undefined,
                        }}
                      />
                    </div>
                  )}
                  <b>{fmt(r.x?.value, focus)}</b>
                  {data.groups.length > 0 && <ChevronRight size={14} />}
                </button>
              ))}
            </div>
          </div>
        </section>
      )}
    </>
  )
}
