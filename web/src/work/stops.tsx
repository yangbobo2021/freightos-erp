// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useId, useState } from "react"
import { MapPinned, ArrowUp, CircleCheck } from "lucide-react"
import { useLang } from "../api"
import type { Visit } from "./types"
import "./stops.css"

function locate(rows: Visit[]) {
  const mid = rows.reduce((s, p) => s + p.lat, 0) / rows.length
  const dx = Math.max(0.01, Math.cos((mid * Math.PI) / 180))
  const start = rows[0].lon
  const x = rows.map((p) => (((p.lon - start + 540) % 360) - 180) * dx)
  const y = rows.map((p) => -p.lat)
  const mx = Math.max(...x),
    nx = Math.min(...x),
    my = Math.max(...y),
    ny = Math.min(...y)
  const zoom = Math.min(388 / Math.max(0.0001, mx - nx), 200 / Math.max(0.0001, my - ny))
  return rows.map((v, i) => ({
    ...v,
    index: i,
    x: 240 + (x[i] - (mx + nx) / 2) * zoom,
    y: 146 + (y[i] - (my + ny) / 2) * zoom,
  }))
}
type Point = ReturnType<typeof locate>[number]
function arc(a: Point, b: Point) {
  const x = b.x - a.x,
    y = b.y - a.y
  const dist = Math.hypot(x, y)
  const bend = Math.min(0.17, 33 / Math.max(1, dist))
  if (dist < 1) return ""
  return (
    "M" +
    a.x +
    " " +
    a.y +
    " Q" +
    ((a.x + b.x) / 2 - y * bend) +
    " " +
    ((a.y + b.y) / 2 + x * bend) +
    " " +
    b.x +
    " " +
    b.y
  )
}
export function StopMap({ rows, title, embedded }: { rows: Visit[]; title: string; embedded: boolean }) {
  const { t } = useLang()
  const [active, pick] = useState(0)
  const points = locate(rows)
  const p = points[Math.min(active, points.length - 1)]
  const grid = "net" + useId().replace(/[^a-zA-Z0-9]/g, "")
  const sites = points.filter((v, i) => points.findIndex((a) => a.code === v.code) === i)
  const selected = sites.find((v) => p.code === v.code)!
  return (
    <section aria-label={title} className={"work-block stop-map " + (embedded ? "embedded" : "card")}>
      <h2>
        <MapPinned size={17} />
        {title}
      </h2>
      <div className="stop-layout">
        <div className="stop-plot">
          <div className="stop-north">
            <ArrowUp size={15} /> N
          </div>
          <svg
            viewBox="0 0 480 292"
            role="img"
            aria-label={t("站点和空驶区间示意", "Sites and empty legs")}
          >
            <defs>
              <pattern width="24" height="24" id={grid} patternUnits="userSpaceOnUse">
                <path d="M0 24V0H24" stroke="#d9e6e6" strokeWidth="1" fill="none" />
                <circle cx="0" cy="0" r="2" fill="#bdd1d4" />
              </pattern>
            </defs>
            <rect width="480" height="292" fill={"url(#" + grid + ")"} />
            {points.slice(1).map((v) => (
              <path
                key={v.index}
                d={arc(points[v.index - 1], v)}
                fill="none"
                stroke={v.empty ? "#a16b26" : "#087f75"}
                strokeWidth={p.index === v.index ? 4 : 2.5}
                strokeDasharray={v.empty ? "6 6" : undefined}
                opacity={v.index === active || !active ? 1 : 0.45}
              />
            ))}
            {[...sites.filter((a) => a !== selected), selected].map((v) => {
              const current = v === selected
              const text = v.code.length <= 10 ? v.code : v.code.slice(0, 9) + "…"
              const align = v.x > 375 ? "end" : v.x < 95 ? "start" : "middle"
              return (
                <g
                  key={v.code}
                  onClick={() => pick(v.index)}
                  transform={"translate(" + v.x + "," + v.y + ")"}
                >
                  <title>{v.name}</title>
                  {current && <circle r={23} fill="#088e79" opacity=".14" />}
                  <circle
                    r={15}
                    fill={current ? "#006d65" : "#fff"}
                    stroke="#09736a"
                    strokeWidth={2.5}
                  />
                  <text
                    textAnchor="middle"
                    y={4}
                    fontSize={13}
                    fontWeight="700"
                    fill={current ? "white" : "#126260"}
                  >
                    {v.index}
                  </text>
                  <text
                    textAnchor={align}
                    y={v.y > 211 ? -24 : 33}
                    fontSize={13}
                    fontWeight="650"
                    stroke="#f3f8f8"
                    strokeWidth={4}
                    paintOrder="stroke"
                    fill="#203e4a"
                  >
                    {text}
                  </text>
                </g>
              )
            })}
          </svg>
          <footer>
            <i />
            {t("载货", "Loaded")}
            <i className="deadhead" />
            {t("空驶", "Empty")}
            <span>{t("按坐标连线，仅示站序", "Coordinates only · no navigation")}</span>
          </footer>
        </div>
        <div className="stop-order" role="group" aria-label={t("查看各站", "Inspect stops")}>
          {points.map((v) => (
            <button
              type="button"
              key={v.index}
              onClick={() => pick(v.index)}
              aria-pressed={v.index === p.index}
            >
              <b>{v.state === "complete" ? <CircleCheck size={14} /> : v.index}</b>
              <span>
                {t(...v.action)} · {v.code}
                <small>{v.reference || v.name}</small>
              </span>
              <time>{(v.arrived || v.time).slice(11, 16)}</time>
            </button>
          ))}
        </div>
      </div>
      <div className="stop-current" aria-live="polite">
        <div>
          <b>{p.name}</b>
          <small>
            {p.lat.toFixed(5)} · {p.lon.toFixed(5)}
          </small>
        </div>
        <div>
          <small>{p.arrived ? t("实际到达", "Arrived") : t("预计时间", "Planned")}</small>
          <time>{(p.arrived || p.time).replace("T", " ")}</time>
        </div>
        <div>
          <small>{t("前段", "Inbound leg")}</small>
          <b>
            {p.distance} km · {p.minutes} min
          </b>
        </div>
        <div>
          <small>{t("作业后在车", "Load after stop")}</small>
          <b>{p.load} kg</b>
        </div>
      </div>
    </section>
  )
}
