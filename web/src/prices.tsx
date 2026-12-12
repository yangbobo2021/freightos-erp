// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Plus, Trash2 } from "lucide-react"
import { useLang } from "./api"
import { money, precision, type T } from "./labels"
import type { Draft, Quote, Surcharge, QuoteTotals, WeightBand, RatedWeight } from "./types"
import "./prices.css"
import { bases, modes, nameOf } from "./movement"

// Integer thousandths keep unit rates exact until each currency line is extended.
export function milli(value: Draft[string]) {
  const match = /^(\d+)(?:\.(\d{0,3}))?$/.exec(String(value))
  return match ? BigInt(match[1]) * 1000n + BigInt((match[2] || "").padEnd(3, "0")) : 0n
}
export function amount(n: bigint, places = 2) {
  const a = n < 0n ? -n : n
  const size = a % 10n ? 3 : a % 1000n ? Math.max(places, 2) : places
  return (
    (n < 0n ? "-" : "") +
    String(a / 1000n) +
    (size
      ? "." +
        String(a % 1000n)
          .padStart(3, "0")
          .slice(0, size)
      : "")
  )
}

function factor(d: Draft) {
  const gross = milli(d.weight),
    cube = milli(d.volume)
  const step = milli(d.increment) || 1000n
  const round = (n: bigint, den = 1n) => ((n + step * den - 1n) / (step * den)) * step
  const high = (a: bigint, b: bigint) => (a > b ? a : b)
  switch (d.basis) {
    case "kg":
      return round(gross)
    case "cbm":
      return round(cube)
    case "wm":
      return high(round(gross, 1000n), round(cube))
    case "chargeable":
      return high(round(gross), round(cube * 1000000n, milli(d.divisor) / 1000n || 6000n))
    case "job":
      return 1000n
    default:
      return milli(d.quantity)
  }
}
function extended(rate: string, units: bigint, places: number, min?: Draft[string]) {
  const raw = milli(rate) * units
  const floor = milli(min ?? "0") * 1000n
  const quantum = 10n ** BigInt(3 - places)
  return (((raw > floor ? raw : floor) + quantum * 500n) / (quantum * 1000n)) * quantum
}
export function bands(d: Draft): WeightBand[] {
  if (!["kg", "chargeable"].includes(String(d.basis)) || typeof d.band_data !== "string") return []
  return JSON.parse(d.band_data)
}
function bandValue(d: Draft, side: "buy" | "sell", base: bigint) {
  const floor = d["minimum_" + side]
  const places = precision(String(d.currency))
  let current = extended(String(d[side]), base, places, floor)
  for (const tier of bands(d)) {
    const start = milli(tier.threshold)
    if (start <= base) current = extended(tier[side], base, places, floor)
    else if (tier.higher) {
      const next = extended(tier[side], start, places, floor)
      if (next < current) current = next
    }
  }
  return current
}
function preview(draft: Draft, extras: Surcharge[]): QuoteTotals {
  const data: Record<string, { buy: bigint; sell: bigint }> = {}
  const units = Number(draft.quantity) || 0
  if (!Number.isSafeInteger(units) || units < 1 || units > 999) return {}
  for (const [i, line] of [
    {
      currency: String(draft.currency),
      buy: String(draft.buy),
      sell: String(draft.sell),
      basis: "freight",
    },
    ...extras,
  ].entries()) {
    const row = (data[line.currency] ??= { buy: 0n, sell: 0n })
    const qty =
      line.basis === "unit" ? BigInt(units) * 1000n : line.basis === "freight" ? factor(draft) : 1000n
    row.sell += i ? extended(line.sell, qty, precision(line.currency)) : bandValue(draft, "sell", qty)
    row.buy += i ? extended(line.buy, qty, precision(line.currency)) : bandValue(draft, "buy", qty)
  }
  return Object.fromEntries(
    Object.entries(data).map(([k, r]) => [
      k,
      {
        sell: amount(r.sell, precision(k)),
        buy: amount(r.buy, precision(k)),
        margin: amount(r.sell - r.buy, precision(k)),
      },
    ]),
  )
}

export function totalText(totals: QuoteTotals, key: "buy" | "sell" | "margin", client = false) {
  return Object.entries(totals)
    .filter(([, v]) => !client || Number(v.sell) > 0)
    .map(([code, v]) => code + " " + money(v[key], code))
    .join("  /  ")
}

export function QuoteFigures({ totals }: { totals: QuoteTotals }) {
  const { t } = useLang()
  return (
    <div className="price-totals">
      {Object.entries(totals).map(([code, row]) => (
        <div className="figures" key={code}>
          <div>
            <small>{t("销售总额", "Sell total")}</small>
            <strong>
              {code} {money(row.sell, code)}
            </strong>
          </div>
          <div>
            <small>{t("预计成本", "Cost")}</small>
            <strong>
              {code} {money(row.buy, code)}
            </strong>
          </div>
          <div>
            <small>{t("预计毛利", "Margin")}</small>
            <strong className={Number(row.margin) < 0 ? "negative" : "accent"}>
              {code} {money(row.margin, code)}
            </strong>
          </div>
        </div>
      ))}
    </div>
  )
}

export function clientLines(row: Quote, t: T) {
  return row.breakdown.flatMap((line, i) => {
    if (!Number(line.sell)) return []
    const s = i ? row.surcharges[i - 1] : row
    const label = i
      ? line.item
      : row.mode === "ocean"
        ? t("海运费", "Ocean freight")
        : nameOf(t, modes, row.mode) + t("运费", " freight")
    const floor =
      line.rated?.sell.floor ??
      (!i && milli(row.sell) * milli(line.units) < milli(row.minimum_sell) * 1000n)
    return [
      {
        title: label,
        basis: nameOf(t, bases, s.basis === "freight" ? row.basis : s.basis),
        quantity: String(Number(line.rated?.sell.units || line.units)),
        price: s.currency + " " + money(line.rated?.sell.unit || s.sell, s.currency),
        total: s.currency + " " + money(line.sell, s.currency),
        floor: floor ? t("最低收费", "Minimum charge") : "",
      },
    ]
  })
}
export function QuoteLines({ row, client = false }: { row: Quote; client?: boolean }) {
  const { t } = useLang()
  if (client)
    return (
      <div className="bill-print">
        <table>
          <thead>
            <tr>
              <th>{t("项目", "Item")}</th>
              <th>{t("计量", "Basis")}</th>
              <th>{t("数量", "Qty")}</th>
              <th>{t("单价", "Price")}</th>
              <th>{t("小计", "Subtotal")}</th>
            </tr>
          </thead>
          <tbody>
            {clientLines(row, t).map((r, i) => (
              <tr key={i}>
                <td>{r.title}</td>
                <td>{r.basis}</td>
                <td>{r.quantity}</td>
                <td>{r.price}</td>
                <td>
                  {r.total} {r.floor && <small>{r.floor}</small>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  return (
    <div className="fees-inside">
      {row.surcharges.map((line, i) => (
        <div className="fee-line" key={i}>
          <div>
            <b>{line.item}</b>
            <small>
              {line.party || "—"} · {nameOf(t, bases, line.basis === "freight" ? row.basis : line.basis)}{" "}
              × {Number(row.breakdown[i + 1].units)}
            </small>
          </div>
          <div>
            <b>
              {line.currency} {money(line.sell, line.currency)}
            </b>
            <small>
              {t("单位成本", "Unit cost")} {money(line.buy, line.currency)}
            </small>
          </div>
        </div>
      ))}
    </div>
  )
}

interface Props {
  draft: Draft
  items: Surcharge[]
  currencies: string[]
  set: (items: Surcharge[]) => void
}
export function ExtraEditor({ draft, items, currencies, set }: Props) {
  const { t } = useLang()
  const add = () =>
    set([
      ...items,
      {
        item: "",
        party: "",
        currency: String(draft.currency || "USD"),
        basis: "job",
        buy: "",
        sell: "",
      },
    ])
  const update = (index: number, field: keyof Surcharge, value: string) =>
    set(items.map((l, i) => (i === index ? { ...l, [field]: value } : l)))
  return (
    <>
      <div className="extras">
        <div className="section-header">
          <h3>
            {t("附加费用", "Surcharges")} · {items.length}
          </h3>
          <button type="button" className="btn tiny" onClick={add} disabled={items.length >= 30}>
            <Plus size={14} />
            {t("加一项费用", "Add fee")}
          </button>
        </div>
        {!!items.length && (
          <small>
            {t(
              "有成本时填写应付单位。卖价为 0 的费用不进入客户报价。",
              "Enter the supplier for costs. Items with zero sell price stay internal.",
            )}
          </small>
        )}
        {items.map((line, i) => (
          <div key={i} className="fee-fields">
            <div className="section-header">
              <h3>
                {t("附加费", "Charge")} {i + 1}
              </h3>
              <button
                type="button"
                className="icon"
                disabled={i < Number(draft.lockedFees || 0)}
                aria-label={t("移除此项", "Remove line")}
                onClick={() => set(items.filter((_, n) => n !== i))}
              >
                <Trash2 size={14} />
              </button>
            </div>
            {i < Number(draft.lockedFees || 0) && (
              <small>{t("协议约定费用", "Included in agreement")}</small>
            )}
            <div className="form-grid">
              <label>
                {t("费用项目", "Item")}
                <input
                  disabled={i < Number(draft.lockedFees || 0)}
                  name={"fee-" + i + "-item"}
                  required
                  maxLength={100}
                  value={line.item}
                  onChange={(e) => update(i, "item", e.target.value)}
                />
              </label>
              <label>
                {t("应付单位", "Supplier")}
                <input
                  disabled={i < Number(draft.lockedFees || 0)}
                  name={"fee-" + i + "-party"}
                  required={Number(line.buy) > 0}
                  maxLength={160}
                  value={line.party}
                  onChange={(e) => update(i, "party", e.target.value)}
                />
              </label>
              <label>
                {t("计费方式", "Basis")}
                <select
                  disabled={i < Number(draft.lockedFees || 0)}
                  name={"fee-" + i + "-basis"}
                  value={line.basis}
                  onChange={(e) => update(i, "basis", e.target.value)}
                >
                  <option value="job">{t("按票", "Per job")}</option>
                  <option value="unit">{t("按运输单元", "Per unit")}</option>
                  <option value="freight">{t("同主运费", "Same as freight")}</option>
                </select>
              </label>
              <label>
                {t("币种", "Currency")}
                <select
                  disabled={i < Number(draft.lockedFees || 0)}
                  name={"fee-" + i + "-currency"}
                  value={line.currency}
                  onChange={(e) => update(i, "currency", e.target.value)}
                >
                  {currencies.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </label>
              {(["buy", "sell"] as const).map((key) => (
                <label key={key}>
                  {key === "sell" ? t("单位卖价", "Unit sell") : t("单位成本", "Unit cost")}
                  <input
                    type="number"
                    required
                    disabled={i < Number(draft.lockedFees || 0)}
                    name={"fee-" + i + "-" + key}
                    min={0}
                    max="9999999999.99"
                    step=".001"
                    value={line[key]}
                    onChange={(e) => update(i, key, e.target.value)}
                  />
                </label>
              ))}
            </div>
          </div>
        ))}
      </div>
      {!!draft.sell && !!draft.buy && (
        <>
          <p className="hint">
            {t("基础运费计量", "Freight basis")} · {nameOf(t, bases, String(draft.basis))} ×{" "}
            {Number(factor(draft)) / 1000}
          </p>
          <QuoteFigures totals={preview(draft, items)} />
        </>
      )}
    </>
  )
}

export function WeightApplied({ data, currency }: { data?: RatedWeight; currency: string }) {
  const { t } = useLang()
  if (!data) return null
  return (
    <div className="weight-applied">
      {(["buy", "sell"] as const).map((side) => {
        const r = data[side]
        return (
          <div key={side}>
            <b>{side === "buy" ? t("采购计费", "Buy basis") : t("销售计费", "Sell basis")}</b>
            <span>
              {Number(r.units)} kg × {currency} {money(r.unit, currency)}
            </span>
            {!!Number(r.threshold) && (
              <span>
                {r.higher ? t("进档", "As-weight") : t("适用档", "Break")} +{Number(r.threshold)}
              </span>
            )}
            {r.floor && <span>{t("按最低收费", "Minimum")}</span>}
            <strong>{money(r.total, currency)}</strong>
          </div>
        )
      })}
    </div>
  )
}
export function BandList({ bands, currency }: { bands: WeightBand[]; currency: string }) {
  const { t } = useLang()
  return (
    <div className="weight-applied">
      {bands.map((b) => (
        <div key={b.threshold}>
          <b>+{Number(b.threshold)} kg</b>
          <span>
            {currency} · {t("买价", "Buy")} {money(b.buy, currency)} / {t("卖价", "Sell")}{" "}
            {money(b.sell, currency)}
          </span>
          <span>{b.higher ? t("允许进档", "As-weight allowed") : t("按实档", "Actual bands only")}</span>
        </div>
      ))}
    </div>
  )
}
export function BandEditor({ draft, set }: { draft: Draft; set: (rows: WeightBand[]) => void }) {
  const { t } = useLang(),
    rows = bands(draft)
  if (draft.rate) return rows.length ? <BandList bands={rows} currency={String(draft.currency)} /> : null
  return (
    <section className="band-editor">
      <div className="actions">
        <b>
          {t("重量档", "Weight breaks")} · {rows.length}
        </b>
        <button
          className="btn tiny"
          type="button"
          disabled={rows.length >= 40}
          onClick={() => set([...rows, { threshold: "", buy: "", sell: "", higher: true }])}
        >
          <Plus size={14} />
          {t("添加重量档", "Add weight break")}
        </button>
      </div>
      {!!rows.length && (
        <p className="hint">
          {t(
            "按起算公斤升序填写。低于首档时使用基础价，勾选允许进档后可按更高重量档计价，收付分别取低。附加费沿用原计费量。",
            "Enter breaks in ascending order. Base prices apply below the first tier. Compare opted-in higher breaks independently on each side. Surcharges retain original units.",
          )}
        </p>
      )}
      {rows.map((r, i) => {
        const update = (patch: Partial<WeightBand>) =>
          set(rows.map((item, index) => (index === i ? { ...item, ...patch } : item)))
        return (
          <div className="band-row" key={i}>
            {(["threshold", "buy", "sell"] as const).map((key) => (
              <label key={key}>
                {key === "threshold"
                  ? t("起算 kg", "From kg")
                  : key === "buy"
                    ? t("买价", "Buy")
                    : t("卖价", "Sell")}
                <input
                  type="number"
                  name={"break-" + i + "-" + key}
                  step=".001"
                  min=".001"
                  max="9999999999"
                  required
                  value={r[key]}
                  onChange={(e) => update({ [key]: e.target.value })}
                />
              </label>
            ))}
            <label className="check">
              <input
                type="checkbox"
                checked={r.higher}
                onChange={(e) => update({ higher: e.target.checked })}
              />
              {t("允许进档", "As-weight")}
            </label>
            <button
              type="button"
              className="icon"
              aria-label={t("删除重量档", "Remove break")}
              onClick={() => set(rows.filter((_, index) => index !== i))}
            >
              <Trash2 size={15} />
            </button>
          </div>
        )
      })}
    </section>
  )
}
