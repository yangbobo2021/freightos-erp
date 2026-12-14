// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { ArrowUpRight, ChartColumn, Globe2, MapPin } from "lucide-react"
import { useLang } from "../api"
import { base, decimal, difference, format, text, useTitles, type Datum, type Measure } from "./data"
import { fullName, type OfficeReport, type Office, type Group, type Comparison } from "./offices"

export type Target = { office: Office; prior: boolean }
type TableProps = {
  data: OfficeReport
  metric: Measure
  focus: string
  country: string
  open: (selection: Target) => void
}

function Value({ stat, metric }: { stat: Datum; metric: Measure }) {
  const { t } = useLang()
  return (
    <>
      <b>{format(metric, stat.value, t)}</b>
      <small>{base(stat, t, metric)}</small>
    </>
  )
}

function score(v: Group, m: Measure, by: string) {
  if (by === "gap") {
    const gap = v.vs_total[m.key]
    if (gap == null) return
    const n = decimal(gap, m.places)
    return n < 0n ? -n : n
  }
  const a = v.current.measures[m.key].value,
    b = v.previous.measures[m.key].value
  if (a === null) return
  if (by === "current") return decimal(a, m.places)
  if (b === null) return
  const delta = decimal(a, m.places) - decimal(b, m.places)
  return by === "change" && delta < 0n ? -delta : by === "drop" ? -delta : delta
}

function Delta({ data, metric: m }: { data: Comparison; metric: Measure }) {
  const { t } = useLang()
  const a = data.current.measures[m.key].value,
    b = data.previous.measures[m.key].value
  const value = difference(m, a, b, t)
  return (
    <strong
      className={"br-delta" + (value.startsWith("+") ? " up" : value.startsWith("−") ? " down" : "")}
    >
      {value}
    </strong>
  )
}

export function Headline({
  data,
  metric,
  show,
}: {
  data: OfficeReport
  metric: Measure
  show: (m: Measure) => void
}) {
  const { t } = useLang()
  const m = metric
  return (
    <section className="card br-top">
      <div className="br-summary">
        <div>
          <span>
            {text(t, data.report.title)} · {t("合计", "Selected offices")}
          </span>
          <h2>{text(t, m.title)}</h2>
        </div>
        <div>
          <span>{t("本期", "Current")}</span>
          <Value stat={data.current.measures[m.key]} metric={m} />
        </div>
        <div>
          <span>{t("上期", "Previous")}</span>
          <Value stat={data.previous.measures[m.key]} metric={m} />
        </div>
        <div>
          <span>{t("变化", "Change")}</span>
          <Delta data={data} metric={m} />
        </div>
      </div>
      <div className="br-rules">
        <p>{text(t, m.note || data.report.note)}</p>
        <p>
          {t(
            "以各处当地日为准。比率和平均值从业务记录重算，交接双方分别计数。",
            "Uses local dates. Rates and averages use the underlying records. Handoffs count at both offices.",
          )}
        </p>
        {Object.hasOwn(data.offices[0].vs_total, m.key) && (
          <p>
            {t(
              "较整体为各处本期值减去所选机构的本期合计。",
              "Vs overall shows each current value minus the overall figure for the selected offices.",
            )}
          </p>
        )}
        {data.scope.currency && (
          <p>
            {t(
              "仅计所选原币，没有折算或内部抵销。",
              "Original currency only, without conversion or inter-office eliminations.",
            )}
          </p>
        )}
      </div>
      <details className="br-related">
        <summary>
          <ChartColumn size={16} />
          {t("同一口径的其他指标", "More measures for this selection")} ·{" "}
          {data.report.measures.length - 1}
        </summary>
        <div className="br-other-list">
          {data.report.measures
            .filter((v) => v.key !== m.key)
            .map((v) => (
              <button key={v.key} onClick={() => show(v)}>
                <span>
                  {text(t, v.title)}
                  <ArrowUpRight size={14} />
                </span>
                <b>{format(v, data.current.measures[v.key].value, t)}</b>
                <small>
                  {t("上期 ", "Previous ")}
                  {format(v, data.previous.measures[v.key].value, t)}
                </small>
                <Delta data={data} metric={v} />
              </button>
            ))}
        </div>
      </details>
    </section>
  )
}

function isOffice(row: Group): row is Office {
  return "id" in row
}

export function Results({ data, metric: m, focus, country, open }: TableProps) {
  const { t } = useLang(),
    title = useTitles()
  const [order, set] = useState("change")
  const relative = Object.hasOwn(data.offices[0].vs_total, m.key)
  const names = {
    ...(relative ? { gap: t("与整体差距", "Gap vs overall") } : {}),
    change: t("变化幅度", "Absolute change"),
    current: t("本期从高到低", "Current, high to low"),
    drop: t("降幅优先", "Declines first"),
    rise: t("增幅优先", "Increases first"),
    name: t("代码", "Code"),
  }
  useEffect(() => {
    const row = country
      ? document.getElementById("region-" + country)
      : focus
        ? document.getElementById("office-" + focus)
        : null
    if (row) row.scrollIntoView({ block: "center" })
  }, [country, focus, data.digest])
  function table(regional: boolean) {
    const rows = [...(regional ? data.regions : data.offices)]
    if (order !== "name")
      rows.sort((a, b) => {
        const left = score(a, m, order),
          right = score(b, m, order)
        if (left === right) return 0
        if (left === undefined) return 1
        if (right === undefined) return -1
        return left > right ? -1 : 1
      })
    const peak = rows.reduce((n, v) => {
      const abs = score(v, m, "change") || 0n
      return n > abs ? n : abs
    }, 0n)
    return (
      <section className="card br-table">
        <div className="card-header">
          <h2>
            {regional ? <Globe2 size={16} /> : <MapPin size={16} />}
            {regional
              ? t("按所在国家或地区", "By office country or region")
              : t("按机构", "By office")}{" "}
            <span>{rows.length}</span>
          </h2>
          {!regional && (
            <select
              aria-label={t("排序依据", "Ranking")}
              value={order}
              onChange={(e) => set(e.target.value)}
            >
              {Object.entries(names).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </div>
        <table aria-label={regional ? t("地区比较", "Regions") : t("机构比较", "Offices")}>
          <thead>
            <tr>
              <th>{regional ? t("所在地", "Location") : t("机构及当地时区", "Office and time zone")}</th>
              <th>{t("本期", "Current")}</th>
              <th>{t("上期", "Previous")}</th>
              <th>{t("变化", "Change")}</th>
              {!regional && <th>{t("原报表", "Source reports")}</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const w = isOffice(row) ? row : null
              const id = w ? "office-" + w.id : "region-" + row.country
              const name = w ? fullName(w) : title("to_country", row.country)
              const highlight = w ? String(w.id) === focus : row.country === country
              const group = data.offices.filter((x) => x.country === row.country)
              const change = score(row, m, "rise")
              const width =
                peak && change ? Number(((change < 0n ? -change : change) * 1000n) / peak) / 10 : 0
              return (
                <tr key={id} id={id} className={highlight ? "br-focus" : ""}>
                  <th scope="row">
                    <b>{name}</b>
                    {w ? (
                      <>
                        <small>
                          {title("to_country", w.country)} · {w.zone}
                        </small>
                        {w.other_currencies.length > 0 && (
                          <small>
                            {t("另有原币 ", "Also held ")}
                            {w.other_currencies.join(" / ")}
                          </small>
                        )}
                      </>
                    ) : (
                      <small>{group.map((o) => o.code || o.name).join(" · ")}</small>
                    )}
                  </th>
                  <td data-caption={t("本期", "Current")}>
                    <Value stat={row.current.measures[m.key]} metric={m} />
                    {relative && (
                      <small className="br-baseline">
                        {t("较整体 ", "Vs overall ")}
                        {difference(m, row.vs_total[m.key], "0", t)}
                      </small>
                    )}
                  </td>
                  <td data-caption={t("上期", "Previous")}>
                    <Value stat={row.previous.measures[m.key]} metric={m} />
                  </td>
                  <td data-caption={t("变化", "Change")}>
                    <Delta data={row} metric={m} />
                    {change !== undefined && (
                      <div aria-hidden className="br-bars">
                        <i
                          className={change < 0n ? "negative" : "positive"}
                          style={{ width: width / 2 + "%" }}
                        />
                      </div>
                    )}
                  </td>
                  {w && (
                    <td>
                      <div className="br-open">
                        {[false, true].map((prior) => (
                          <button
                            key={String(prior)}
                            className="link"
                            aria-label={
                              name +
                              " · " +
                              (prior ? t("核对上期", "Check previous") : t("核对本期", "Check current"))
                            }
                            onClick={() => open({ office: w, prior })}
                          >
                            {prior ? t("上期", "Previous") : t("本期", "Current")}
                            <ArrowUpRight size={13} />
                          </button>
                        ))}
                      </div>
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </section>
    )
  }
  return (
    <>
      {table(false)}
      {table(true)}
    </>
  )
}
