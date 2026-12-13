// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { Calculator, ChevronRight, ArrowRight } from "lucide-react"
import { useLang } from "../api"
import { day, money } from "../labels"
import {
  categories,
  modes,
  directions,
  bases,
  unitNames,
  nameOf,
  modeLabel,
  type Vocabulary,
} from "../movement"
import { useSubmit, Empty, Load, Flag } from "../ui"
import { useClientData, usePortal } from "./runtime"
import { PageTitle, Pages, SearchField, Filter, Reset, useFilters, type Listing } from "./listing"
import "./prices.css"

export type Lane = {
  mode: string
  direction: string
  origin: string
  destination: string
  category: string
  carrier: string
  equipment: string
}
type Fee = { item: string; basis: string; currency: string; price: string }
export type Price = Lane & {
  id: number
  rate: string
  seq: number
  start: string
  end: string
  until: string
  basis: string
  currency: string
  price: string
  minimum: string
  divisor: number
  step: string
  terms: string
  extras: Fee[]
  breaks: { threshold: string; price: string; higher: boolean }[]
}
export type Totals = {
  lines: (Fee & { units: string; total: string; minimum: boolean; freight: boolean })[]
  totals: Record<string, string>
}
type Estimate = Totals & {
  ready: string
  departure: string
  arrival: string
  deadline: string | null
  latest: string | null
  possible: boolean
  on_time: boolean
  within: boolean
  quantity: number
  weight: string | null
  volume: string | null
}
const units: Vocabulary = { ...bases, freight: ["按主运费计量", "Freight quantity"] }
export const qty = (s: string | number) =>
  Number(s).toLocaleString("en-US", { maximumFractionDigits: 3 })

export function Service({ item: r }: { item: Lane }) {
  const { t } = useLang()
  return (
    <div className="cp-lane">
      <b>
        {r.origin} <ArrowRight size={15} /> {r.destination}
      </b>
      <small>
        {modeLabel(t, r)} · {nameOf(t, categories, r.category)} · {nameOf(t, unitNames, r.equipment)} ·{" "}
        {r.carrier}
      </small>
    </div>
  )
}

export function CostLines({ value }: { value: Totals }) {
  const { t } = useLang()
  return (
    <div className="cp-total">
      {value.lines.map((f, i) => (
        <div key={i}>
          <div>
            <b>{f.freight ? t("基本运费", f.item) : f.item}</b>
            <small>
              {nameOf(t, units, f.basis)} · {qty(f.units)} × {money(f.price, f.currency)}
              {f.minimum && " · " + t("最低收费", "Minimum applies")}
            </small>
          </div>
          <span>
            {f.currency} {money(f.total, f.currency)}
          </span>
        </div>
      ))}
      {Object.entries(value.totals).map(([k, n]) => (
        <div key={k} className="cp-balance">
          <b>{t("合计", "Total")}</b>
          <strong>
            {k} {money(n, k)}
          </strong>
        </div>
      ))}
    </div>
  )
}

export function Prices() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Price>>("prices" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("专属价", "My rates")} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField label={t("线路、承运人或价表号", "Location, carrier or rate reference")} />
          <Filter name="mode" label={t("全部方式", "All modes")} choices={modes} />
          <Filter name="direction" label={t("全部方向", "All directions")} choices={directions} />
          <Filter name="category" label={t("全部货类", "All cargo")} choices={categories} />
        </div>
        <div className="cp-caption">
          {t(
            "仅显示当前可查的协议版本。选择线路试算费用和运输时间。",
            "Select an authorized tariff to estimate charges and transit times.",
          )}
        </div>
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.results.length && (
              <Empty action={<Reset />}>{t("没有匹配的生效价表", "No matching active tariffs")}</Empty>
            )}
            {data.results.map((r) => (
              <Link className="cp-entry" key={r.id} to={"/client/prices/" + r.id + query}>
                <Service item={r} />
                <div>
                  <b>
                    {r.currency} {money(r.price, r.currency)}
                  </b>
                  <small>{nameOf(t, units, r.basis)}</small>
                </div>
                <div>
                  {r.rate} · V{r.seq}
                  <small>
                    {r.start} – {r.end}
                  </small>
                </div>
                <ChevronRight size={16} />
              </Link>
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
    </section>
  )
}

function CalculatorForm({ r }: { r: Price }) {
  const { t } = useLang(),
    { api } = usePortal()
  const [result, show] = useState<Estimate>()
  const seed = result
    ? [
        result.quantity + " x " + r.equipment,
        t("货好日期", "Ready on") + ": " + result.ready,
        result.weight && t("毛重", "Weight") + ": " + result.weight + " kg",
        result.volume && t("体积", "Volume") + ": " + result.volume + " m³",
        result.deadline && t("到达期限", "Arrive by") + ": " + result.deadline,
      ]
        .filter(Boolean)
        .join("\n") + "\n"
    : ""
  const { busy, run, error } = useSubmit(async (form, key) => {
    const data = Object.fromEntries([...form].filter(([, v]) => v !== ""))
    const next = await api<Estimate>("client/prices/" + r.id + "/estimate", { data, key })
    show(next)
  })
  return (
    <section className="portal-sheet ct-box">
      <h2>
        <Calculator size={18} />
        {t("运费与时效试算", "Estimate charges and timing")}
      </h2>
      <form className="stack" onChange={() => show(undefined)} onSubmit={run}>
        <fieldset className="cp-form" disabled={busy}>
          <label>
            {t("备货日期", "Ready on")}
            <input type="date" min={day()} name="ready" required defaultValue={day()} />
          </label>
          <label>
            {t("期望到达（可选）", "Required by (optional)")}
            <input type="date" min={day()} name="deadline" />
          </label>
          <label>
            {t("运输单元数", "Transport units")}
            <input name="quantity" type="number" defaultValue={1} min={1} max={999} required />
          </label>
          <label>
            {t("毛重 kg", "Gross kg")}
            <input name="weight" type="number" min="0.001" step="0.001" inputMode="decimal" />
          </label>
          <label>
            {t("体积 m³", "Volume m³")}
            <input name="volume" type="number" min="0.001" step="0.001" inputMode="decimal" />
          </label>
          <button className="btn primary" type="submit">
            {t("试算费用", "Calculate")}
          </button>
        </fieldset>
        {error && <Flag danger>{error}</Flag>}
        <small>
          {t(
            "试算仅供参考，不锁定价格或占用舱位。",
            "Estimates are indicative. No price lock or capacity reservation.",
          )}
        </small>
      </form>
      {result && (
        <div className="cp-result" aria-live="polite">
          {!result.possible && (
            <Flag>
              {!result.within
                ? t("计划超出本版适用期", "Outside the tariff period")
                : !result.on_time
                  ? t("晚于期望到达日", "After your requested arrival date")
                  : t("请向货代确认可用舱位", "Check capacity with your forwarder")}
            </Flag>
          )}
          <div className="ct-time">
            <span>{t("预计出发", "Planned departure")}</span>
            <time>{result.departure}</time>
          </div>
          <div className="ct-time">
            <span>{t("预计送达", "Expected delivery")}</span>
            <time>{result.arrival}</time>
          </div>
          {result.latest && (
            <div className="ct-time">
              <span>{t("按目标倒推备妥日", "Ready by for target")}</span>
              <time>{result.latest}</time>
            </div>
          )}
          {result.within && <CostLines value={result} />}
        </div>
      )}
      <Link
        className="btn"
        style={{ marginTop: 16 }}
        to={"/client/inquiries/new?price=" + r.id}
        state={{ seed }}
      >
        {t("按此价询价", "Request a quote")}
        <ArrowRight size={15} />
      </Link>
    </section>
  )
}

export function PriceDetail() {
  const { t } = useLang(),
    { id } = useParams()
  const { data: r, error, retry } = useClientData<Price>("prices/" + id)
  if (!r) return <Load error={error} retry={retry} />
  return (
    <section className="portal-page">
      <PageTitle title={r.rate + " · V" + r.seq} back={["/client/prices", t("专属价", "My rates")]} />
      <div className="ct-details">
        <section className="portal-sheet ct-box">
          <Service item={r} />
          <div className="cp-total">
            <div>
              <b>{nameOf(t, bases, r.basis)}</b>
              <strong>
                {r.currency} {money(r.price, r.currency)}
              </strong>
            </div>
            {Number(r.minimum) > 0 && (
              <div>
                <b>{t("最低运费", "Minimum freight")}</b>
                <span>
                  {r.currency} {money(r.minimum, r.currency)}
                </span>
              </div>
            )}
            {!["unit", "job"].includes(r.basis) && (
              <div>
                <b>{t("向上进位", "Rounding step")}</b>
                <span>{qty(r.step)}</span>
              </div>
            )}
            {r.basis === "chargeable" && (
              <div>
                <b>{t("体积系数", "Divisor")}</b>
                <span>{r.divisor} cm³/kg</span>
              </div>
            )}
            {r.breaks.map((b) => (
              <div key={b.threshold}>
                <div>
                  <b>≥ {qty(b.threshold)} kg</b>
                  <small>
                    {b.higher
                      ? t("可按此档起重计价", "Higher break allowed")
                      : t("达到起重后适用", "At or above threshold")}
                  </small>
                </div>
                <span>
                  {r.currency} {money(b.price, r.currency)}
                </span>
              </div>
            ))}
            {r.extras.map((e, i) => (
              <div key={i}>
                <div>
                  <b>{e.item}</b>
                  <small>{nameOf(t, units, e.basis)}</small>
                </div>
                <span>
                  {e.currency} {money(e.price, e.currency)}
                </span>
              </div>
            ))}
          </div>
          <div className="ct-group">
            <h3>
              {t("适用范围", "Scope")} · {r.start} – {r.end}
            </h3>
            <p className="client-help">{r.terms}</p>
            <small>
              {t("查阅至", "Access through")} {r.until}
            </small>
          </div>
        </section>
        <CalculatorForm r={r} key={r.id} />
      </div>
    </section>
  )
}
