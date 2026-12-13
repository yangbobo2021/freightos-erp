// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useLang } from "../api"
import { money } from "../labels"
import type { Group, Daily } from "./data"

export function Calendar({
  group,
  start,
  span,
  on,
  pick,
}: {
  group: Group
  start: string
  span: number
  on: string
  pick: (v: string) => void
}) {
  const { t } = useLang(),
    { currency: code, daily, buckets } = group
  const [hover, set] = useState("")
  const found = new Map(daily.map((r) => [r.date, r]))
  const peak = Math.max(...daily.flatMap((x) => [Number(x.AR), Number(x.AP)]), 1e-4)
  const marked = found.get(hover) || found.get(on)
  const caption = (x: Daily) =>
    [
      x.date,
      t("收款", "In") + " " + money(x.AR, code),
      t("付款", "Out") + " " + money(x.AP, code),
      t("累计", "Cumulative") + " " + money(x.cumulative, code),
    ].join(" · ")
  const unit = marked || buckets.window
  const labels = [
    [t("收款", "Incoming"), unit.AR, "in"],
    [t("付款", "Outgoing"), unit.AP, "out"],
    [t("净流入", "Net flow"), unit.net, "net"],
    [
      marked ? t("累计净流入", "Cumulative") : t("有计划的天数", "Days with flows"),
      marked ? marked.cumulative : "",
      "days",
    ],
  ]
  return (
    <div className="cash-calendar">
      <div className="cash-totals">
        <div>
          <span>
            {code} · {t("预测范围", "Period")}
          </span>
          <b>
            {marked?.date ||
              start.slice(5) +
                " – " +
                new Date(Date.parse(start) + (span - 1) * 86400000).toISOString().slice(5, 10)}
          </b>
        </div>
        {labels.map(([label, v, k]) => (
          <div key={k} className={"cf-" + k}>
            <span>{label}</span>
            <b className={v?.startsWith("-") ? "negative" : ""}>
              {v ? money(v, code) : daily.length + " / " + span}
            </b>
          </div>
        ))}
      </div>
      {daily.length > 0 && (
        <>
          <div className="cash-scroll">
            <div style={{ minWidth: span * 15 }} className="cash-plot" onMouseLeave={() => set("")}>
              {Array.from({ length: span }, (_, i) => {
                const key = new Date(Date.parse(start) + 86400000 * i).toISOString().slice(0, 10)
                const r = found.get(key),
                  active = key === (hover || on)
                const show =
                  i === 0 ||
                  i === span - 1 ||
                  (i % Math.max(1, Math.ceil(span / 8)) === 0 &&
                    i < span - Math.max(1, Math.ceil(span / 8)))
                return (
                  <button
                    key={key}
                    type="button"
                    disabled={!r}
                    aria-label={r ? caption(r) : key}
                    aria-pressed={key === on}
                    onMouseEnter={() => set(key)}
                    onFocus={() => set(key)}
                    onBlur={() => set("")}
                    onClick={() => pick(on === key ? "" : key)}
                    className={active ? "current" : ""}
                  >
                    <i style={{ height: r ? (Number(r.AR) / peak) * 46 + "%" : 0 }} />
                    <i style={{ height: r ? (Number(r.AP) / peak) * 46 + "%" : 0 }} />
                    {show && <span>{key.slice(5)}</span>}
                  </button>
                )
              })}
            </div>
          </div>
          <div className="cash-note">
            <span>
              {t(
                "点击柱形查看当日构成。再点一次取消。",
                "Select a day to inspect its items. Select again to clear.",
              )}
            </span>
            <span>{t("累计从零起算，未含银行存量。", "Cumulative flows exclude bank balances.")}</span>
          </div>
          <details className="cash-table">
            <summary>
              {t("逐日核对", "View daily figures")} · {daily.length}
            </summary>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {[
                      t("日期", "Day"),
                      t("收款", "Incoming"),
                      t("付款", "Outgoing"),
                      t("净流入", "Net flow"),
                      t("累计净流入", "Cumulative"),
                    ].map((x, i) => (
                      <th className={i ? "numeric" : ""} key={i}>
                        {x}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {daily.map((r) => (
                    <tr key={r.date}>
                      <td>
                        <button className="link" onClick={() => pick(r.date)}>
                          {r.date}
                        </button>
                      </td>
                      {[r.AR, r.AP, r.net, r.cumulative].map((x, i) => (
                        <td key={i} className="numeric">
                          {money(x, code)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </div>
  )
}
