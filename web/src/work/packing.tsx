// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { RotateCcw, RotateCw, Box, Layers3 } from "lucide-react"
import { useLang } from "../api"
import "./packing.css"

type Vec = [number, number, number]
type Block = { at: Vec; unit: Vec; grid: Vec }
type Part = {
  id: number
  sku: string
  lot: string
  tote: string
  units: string
  quantity: string
  packed: string
  blocks: Block[]
}
export type Layout = { inner: Vec; outer: Vec; parts: Part[] }
type Solid = { at: Vec; size: Vec; index: number }
const palette = ["#168781", "#3981be", "#ba7b26", "#85539e", "#84a23d", "#c25b45", "#546378"]

function units(block: Block, index: number, limit: number): Solid[] {
  const { unit, grid, at } = block
  const n = grid[0] * grid[1] * grid[2]
  if (n > limit) return [{ at, size: unit.map((u, i) => u * grid[i]) as Vec, index }]
  return Array.from({ length: n }, (_, k) => {
    const offset = [k % grid[0], Math.floor(k / grid[0]) % grid[1], Math.floor(k / grid[0] / grid[1])]
    return { at: at.map((a, i) => a + offset[i] * unit[i]) as Vec, size: unit, index }
  })
}

function rotate(v: Vec, n: number, inner: Vec): Vec {
  const [x, y, z] = v
  const [a, b] = inner
  if (n === 1) return [b - y, x, z]
  if (n === 2) return [a - x, b - y, z]
  if (n === 3) return [y, a - x, z]
  return [x, y, z]
}

function outline({ at, size }: Solid, angle: number, inner: Vec) {
  const a = rotate(at, angle, inner)
  const b = rotate(at.map((v, i) => v + size[i]) as Vec, angle, inner)
  const [x, y, z] = a.map((v, i) => Math.min(v, b[i]))
  const [X, Y, Z] = a.map((v, i) => Math.max(v, b[i]))
  const corners: Vec[] = [
    [x, y, z],
    [X, y, z],
    [X, Y, z],
    [x, Y, z],
    [x, y, Z],
    [X, y, Z],
    [X, Y, Z],
    [x, Y, Z],
  ]
  return { corners, depth: (x + X + y + Y) * 0.5 + (z + Z) * 0.37 }
}

export function CartonView({ layout }: { layout: Layout }) {
  const { t } = useLang()
  const [angle, turn] = useState(0)
  const [focus, pick] = useState(-1)
  const [top, toggle] = useState(false)
  const project = ([x, y, z]: Vec) => (top ? [x, y] : [(x - y) * 0.866, (x + y) * 0.42 - z])
  const vertices = (p: Vec[], ids: number[]) => ids.map((i) => project(p[i]).join(",")).join(" ")
  const container = outline(
    { at: [0, 0, 0], size: layout.inner, index: -1 },
    angle,
    layout.inner,
  ).corners
  const inner = container.map(project)
  const min = (k: number) => Math.min(...inner.map((v) => v[k]))
  const max = (k: number) => Math.max(...inner.map((v) => v[k]))
  const pad = Math.max(...layout.inner) * 0.1
  const viewport = [
    min(0) - pad,
    min(1) - pad,
    max(0) - min(0) + pad * 2,
    max(1) - min(1) + pad * 2,
  ].join(" ")
  let budget = 320
  const boxes = layout.parts
    .flatMap((part, i) =>
      part.blocks.flatMap((b) => {
        const list = units(b, i, budget)
        budget -= list.length
        return list
      }),
    )
    .map((s) => ({ ...outline(s, angle, layout.inner), index: s.index }))
    .sort((a, b) => a.depth - b.depth)
  const active = focus >= 0 ? layout.parts[focus] : undefined
  const total = layout.parts.reduce(
    (sum, p) => sum + p.blocks.reduce((n, b) => n + b.grid[0] * b.grid[1] * b.grid[2], 0),
    0,
  )
  return (
    <section className="card packing-view">
      <header>
        <h2>
          <Box size={17} />
          {t("箱内排布", "Inside the carton")}
        </h2>
        <div className="actions">
          <button
            type="button"
            className="icon"
            aria-label={t("向左旋转", "Turn left")}
            onClick={() => turn((angle + 3) % 4)}
          >
            <RotateCcw size={16} />
          </button>
          <button
            type="button"
            className="icon"
            aria-label={t("向右旋转", "Turn right")}
            onClick={() => turn((angle + 1) % 4)}
          >
            <RotateCw size={16} />
          </button>
          <button type="button" className="btn" aria-pressed={top} onClick={() => toggle(!top)}>
            <Layers3 size={15} />
            {top ? t("立体", "3D") : t("俯视", "Top")}
          </button>
        </div>
      </header>
      <div className="packing-layout">
        <div className="packing-scene">
          <svg viewBox={viewport} role="img" aria-label={t("装箱建议示意图", "Proposed carton layout")}>
            <polygon
              points={vertices(container, [0, 1, 2, 3])}
              fill="#d7e1e1"
              stroke="#92a8ad"
              vectorEffect="non-scaling-stroke"
            />
            {[0, 1, 2, 3].map((k) => (
              <polyline
                key={k}
                points={vertices(container, [k, k + 4])}
                fill="none"
                stroke="#80979c"
                strokeDasharray="4 4"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {boxes.map(({ corners, index }, j) => {
              const fill = palette[index % palette.length]
              const muted = !!active && index !== focus
              const part = layout.parts[index]
              return (
                <g
                  key={j}
                  onClick={() => pick(focus === index ? -1 : index)}
                  opacity={muted ? 0.07 : 1}
                  className="packing-solid"
                >
                  <title>
                    {part.sku} · {part.lot} · {part.tote}
                  </title>
                  {(top
                    ? [[4, 5, 6, 7]]
                    : [
                        [1, 2, 6, 5],
                        [2, 3, 7, 6],
                        [4, 5, 6, 7],
                      ]
                  ).map((face, i) => (
                    <g key={i}>
                      <polygon points={vertices(corners, face)} fill={fill} />
                      <polygon
                        points={vertices(corners, face)}
                        fill={top || i === 2 ? "#fff" : "#072537"}
                        fillOpacity={top || i === 2 ? 0.18 : i === 1 ? 0.3 : 0.06}
                        stroke="white"
                        vectorEffect="non-scaling-stroke"
                        strokeWidth={0.85}
                      />
                    </g>
                  ))}
                </g>
              )
            })}
            <polyline
              points={vertices(container, [4, 5, 6, 7, 4])}
              fill="none"
              stroke="#617b84"
              vectorEffect="non-scaling-stroke"
              strokeDasharray="4 3"
            />
          </svg>
          <div>
            {t("内尺寸", "Inside")} · {layout.inner.join(" × ")} mm
          </div>
        </div>
        <div className="packing-legend">
          <button type="button" aria-pressed={!active} onClick={() => pick(-1)}>
            <strong>{t("全部", "All")}</strong>
            <span>
              {total} {t("单元", "packs")}
            </span>
          </button>
          {layout.parts.map((part, i) => (
            <button
              key={part.id}
              type="button"
              aria-pressed={i === focus}
              onClick={() => pick(focus === i ? -1 : i)}
            >
              <i style={{ background: palette[i % palette.length] }} />
              <span>
                <strong>{part.sku}</strong>
                <small>
                  {part.tote} · {part.lot}
                </small>
              </span>
              <span>
                {part.packed} / {part.quantity}
              </span>
            </button>
          ))}
          <p>
            {t(
              "选择商品查看来源与装箱进度。图中不含缓冲材料。",
              "Select a product to isolate its packs. Dunnage is excluded.",
            )}{" "}
            {total > boxes.length ? t("大批量按整组绘制。", "Large runs are grouped.") : ""}
          </p>
        </div>
      </div>
    </section>
  )
}
