// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useMemo, useRef, useState, useEffect } from "react"
import { geoMercator, geoPath } from "d3-geo"
import { feature } from "topojson-client"
import type { Topology, GeometryCollection } from "topojson-specification"
import atlas from "world-atlas/countries-110m.json"
import { Minus, Plus, LocateFixed } from "lucide-react"
import { useApp, useLang } from "./api"
import type { Port, RouteTotal } from "./types"

const width = 920,
  height = 385
const topology = atlas as unknown as Topology<{ countries: GeometryCollection }>
const countries = feature(topology, topology.objects.countries)
const project = geoMercator()
  .rotate([-118, 0])
  .scale(width / (2 * Math.PI))
  .translate([width / 2, 239])
const geo = geoPath(project)
const world = countries.features
  .map((f) => geo(f))
  .filter(Boolean)
  .join(" ")
const locate = (p: Port) => project([p.lon, p.lat])!
const normalizeX = (x: number) => ((x % width) + width) % width

function trace(row: RouteTotal, from: Port, to: Port) {
  const [x, y] = locate(from)
  const [tx, ty] = locate(to)
  const dx = normalizeX(tx - x + width / 2) - width / 2
  const rise = Math.min(93, Math.abs(dx) * 0.32 + Math.abs(ty - y) * 0.18)
  const cx = x + dx / 2,
    cy = (ty + y) / 2 - rise
  const curve = "M" + x + " " + y + "Q" + cx + " " + cy + " " + (x + dx) + " " + ty
  return { row, curve, sx: x, dx }
}

type Props = {
  routes: RouteTotal[]
  selected?: RouteTotal
  onSelect: (r: RouteTotal) => void
  large?: boolean
}
export function RouteMap({ routes, selected, onSelect, large }: Props) {
  const { ports } = useApp(),
    { t, lang } = useLang()
  const [hover, setHover] = useState<RouteTotal>()
  const [k, zoom] = useState(1)
  const [{ x, y }, pan] = useState({ x: 0, y: 0 })
  const drag = useRef<{ x: number; y: number; left: number; top: number } | undefined>(undefined)
  const links = useMemo(
    () =>
      routes.flatMap((row) =>
        ports[row.origin] && ports[row.destination]
          ? [trace(row, ports[row.origin], ports[row.destination])]
          : [],
      ),
    [ports, routes],
  )
  const chosen = hover || selected
  const frame = useRef<HTMLDivElement>(null)
  const [density, setDensity] = useState(1)
  useEffect(() => {
    const resize = new ResizeObserver((entries) => {
      const entry = entries[0].contentRect
      const ratio = Math.max(width / entry.width, height / entry.height)
      setDensity(Math.min(2.1, Math.max(1, ratio * 0.8)))
    })
    resize.observe(frame.current!)
    return () => resize.disconnect()
  }, [])
  const nodes = useMemo(() => {
    const seen = new Set<string>()
    const occupied: { x: number; y: number }[] = []
    const codes = chosen ? [chosen.origin, chosen.destination] : []
    const order = [...codes, ...links.flatMap(({ row }) => [row.origin, row.destination])]
    return order.flatMap((key) => {
      if (seen.has(key) || !ports[key]) return []
      seen.add(key)
      const [px, py] = locate(ports[key])
      const name = ports[key][lang]
      const size = ((name.length * (lang === "zh" ? 15 : 8) + 20) * density) / k
      const lx = Math.max(size / 2 + 5, Math.min(width - size / 2 - 5, px)),
        ly = py - (24 * density) / k
      const label = occupied.every(
        (p) =>
          Math.abs(p.x - lx) > Math.max(size, (78 * density) / k) ||
          Math.abs(p.y - ly) > (32 * density) / k,
      )
      if (label) occupied.push({ x: lx, y: ly })
      return [{ px, py, lx, ly, key, name, size, label, active: codes.includes(key) }]
    })
  }, [ports, links, chosen, lang, k, density])
  const scale = (value: number) => {
    zoom(value)
    if (value === 1) pan({ x: 0, y: 0 })
    else pan({ x: (x * value) / k, y: (y * value) / k })
  }
  return (
    <div ref={frame} className={"map-view" + (large ? " large-map" : "")}>
      <svg
        className="world"
        role="group"
        aria-label={t("计划航线示意图", "Planned routes")}
        viewBox={"0 0 " + width + " " + height}
        preserveAspectRatio="xMidYMid meet"
        onPointerDown={(e) => {
          if (k <= 1 || (e.target instanceof SVGPathElement && e.target.classList.contains("hit-route")))
            return
          drag.current = { x: e.clientX, y: e.clientY, left: x, top: y }
          e.currentTarget.setPointerCapture(e.pointerId)
        }}
        onPointerMove={(e) => {
          if (!drag.current || !e.buttons) return
          const p = drag.current
          const f = width / e.currentTarget.clientWidth
          const limit = (d: number, a: number) =>
            Math.min((d * (k - 1)) / 2, Math.max((-d * (k - 1)) / 2, a))
          pan({
            x: limit(width, p.left + (e.clientX - p.x) * f),
            y: limit(height, p.top + (e.clientY - p.y) * f),
          })
        }}
        onPointerUp={() => (drag.current = undefined)}
        onPointerCancel={() => (drag.current = undefined)}
        style={{ cursor: k > 1 ? "grab" : "default", touchAction: k > 1 ? "none" : "auto" }}
      >
        <defs>
          <pattern id="dots" width="24" height="24" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r=".85" fill="#bed4dd" />
          </pattern>
        </defs>
        <rect x="0" y="0" width={width} height={height} fill="url(#dots)" />
        <g
          transform={
            "translate(" +
            (x + width / 2) +
            " " +
            (y + height / 2) +
            ") scale(" +
            k +
            ") translate(" +
            -width / 2 +
            " " +
            -height / 2 +
            ")"
          }
        >
          <path className="land" d={world} strokeWidth={0.9 / k} />
          {links.map(({ row, curve, sx, dx }) => {
            const active = chosen?.origin === row.origin && chosen.destination === row.destination
            const line = active ? "#ea7235" : row.sea ? "#078b82" : "#5196c8"
            return (
              <g key={row.origin + row.destination} opacity={chosen && !active ? 0.34 : 1}>
                {(sx + dx < 0 ? [0, width] : sx + dx > width ? [0, -width] : [0]).map((offset) => (
                  <g key={offset} transform={"translate(" + offset + " 0)"}>
                    <path
                      d={curve}
                      fill="none"
                      stroke={line}
                      strokeWidth={((active ? 3.5 : 1.9) * Math.sqrt(density)) / k}
                      strokeDasharray={row.sea || active ? undefined : "5 4"}
                    />
                    <path
                      className="hit-route"
                      role="button"
                      tabIndex={offset ? undefined : 0}
                      aria-label={row.origin + " → " + row.destination}
                      d={curve}
                      strokeWidth={13 / k}
                      onMouseEnter={() => setHover(row)}
                      onMouseLeave={() => setHover(undefined)}
                      onFocus={() => setHover(row)}
                      onBlur={() => setHover(undefined)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault()
                          onSelect(row)
                        }
                      }}
                      onClick={() => onSelect(row)}
                    />
                  </g>
                ))}
              </g>
            )
          })}
          <g pointerEvents="none">
            {nodes.map((n) => (
              <g key={n.key}>
                <circle
                  cx={n.px}
                  cy={n.py}
                  r={(n.active ? 10 : 8) / k}
                  fill={n.active ? "#ef884544" : "#00978435"}
                />
                <circle
                  cx={n.px}
                  cy={n.py}
                  r={(4.8 * Math.sqrt(density)) / k}
                  stroke="white"
                  strokeWidth={1.8 / k}
                  fill={n.active ? "#ed7337" : "#067b73"}
                />
              </g>
            ))}
            {nodes
              .filter((n) => n.label)
              .map((n) => (
                <g
                  key={n.key}
                  transform={"translate(" + n.lx + " " + n.ly + ") scale(" + density / k + ")"}
                >
                  <rect
                    x={(-n.size * k) / density / 2}
                    y="-13"
                    width={(n.size * k) / density}
                    height="26"
                    rx="5"
                    fill={n.active ? "#183844" : "white"}
                    opacity=".95"
                  />
                  <text
                    y="5"
                    textAnchor="middle"
                    fontSize="14"
                    fontWeight="550"
                    fill={n.active ? "white" : "#284c59"}
                  >
                    {n.name}
                  </text>
                </g>
              ))}
          </g>
        </g>
      </svg>
      <div className="map-tools">
        <button aria-label={t("放大", "Zoom in")} disabled={k >= 3} onClick={() => scale(k + 0.5)}>
          <Plus />
        </button>
        <button aria-label={t("缩小", "Zoom out")} disabled={k <= 1} onClick={() => scale(k - 0.5)}>
          <Minus />
        </button>
        {k > 1 && (
          <button aria-label={t("重置地图", "Center map")} onClick={() => scale(1)}>
            <LocateFixed />
          </button>
        )}
      </div>
      {hover && (
        <div className="map-pop">
          {hover.origin} → {hover.destination} · {hover.count} {t("票", "jobs")}
        </div>
      )}
      {!links.length && <div className="map-pop">{t("暂无可定位航线", "No mapped routes")}</div>}
    </div>
  )
}
