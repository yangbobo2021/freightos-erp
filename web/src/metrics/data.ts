// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useApp, useLang } from "../api"
import { stages, states, type T } from "../labels"
import { modes, directions, categories, stageName } from "../movement"

export type Measure = {
  key: string
  title: string
  mode: string
  note: string
  places: number
  unit: string
}
export type Report = {
  key: string
  title: string
  note: string
  group: string
  metric: string
  future: boolean
  commercial: boolean
  financial: boolean
  snapshot: boolean
  measures: Measure[]
  dimensions: Record<string, string>
  dates: Record<string, string>
}
export type Datum = { value: string | null; n: number; sum?: string; denominator?: string }
export type Total = { count: number; measures: Record<string, Datum> }
export type Pair = { current: Datum; previous: Datum; count: number; previous_count: number }
export type Period = Pair & { start: string; end: string; previous_start: string; previous_end: string }
export type Dim = { key: string; label: string }
export type Group = Pair & Dim
export type Item = {
  day: string
  number: string
  href: string
  reference: string
  details: [string, string, string][]
  values: Record<string, string | null>
  dimensions: Record<string, Dim>
}
export type Attr = Record<string, string>
export type RateTable = {
  id: number
  number: string
  series: string
  edition: string
  kind: "accounting" | "planning"
  base: string
  jurisdiction: string
  start: string
  end: string
  units: string[]
}
export type Finance = {
  units: string[]
  may_convert: boolean
  choices: RateTable[]
  basis:
    | (RateTable & { rates: Record<string, string>; source: string; version: number; checksum: string })
    | null
}
export type Result = {
  concept?: import("../explore/data").Term & {
    token: string
    counts: { matched: number; missing: number }
    digest: string
  }
  question_context: string
  finance: Finance | null
  version: string
  office: string
  zone: string
  today: string
  scope: Attr
  selection: Attr
  previous_from: string
  previous_through: string
  report: Report
  current: Total
  previous: Total
  selected: Total
  facets: Record<string, { count: number; choices: (Dim & { count: number })[] }>
  trend: Period[]
  groups: Group[]
  group_count: number
  selected_label: string | null
  results: Item[]
  digest: string
}
export type Change = (values: Attr, reset?: boolean) => void

export function text(t: T, value?: string) {
  if (!value) return ""
  const split = value.indexOf("|")
  return split < 0 ? value : t(value.slice(0, split), value.slice(split + 1))
}
export function useTitles() {
  const { t, lang } = useLang(),
    { geography } = useApp()
  return (field: string, label: string, details?: Record<string, Dim>) => {
    if (field === "stage" && details) {
      const specific = stageName(t, label, {
        mode: details.mode?.key,
        direction: details.direction?.key,
        equipment: details.equipment?.key,
      })
      if (specific) return specific
    }
    if (!label) return t("未登记", "Unspecified")
    if (field === "from_country" || field === "to_country") {
      const name = geography?.countries[label]?.[lang]
      return name ? label + " · " + name : label
    }
    if (field === "pass_through")
      return label === "yes" ? t("代收代付", "Pass-through") : t("常规费用", "Operating")
    if (field === "side") return label === "AR" ? t("应收", "Receivable") : t("应付", "Payable")
    if (field === "band")
      return (
        (
          {
            current: t("未逾期", "Not overdue"),
            late30: t("1–30 天", "1–30 days"),
            late60: t("31–60 天", "31–60 days"),
            late90: t("61–90 天", "61–90 days"),
            older: t("超过 90 天", "Over 90 days"),
          } as Attr
        )[label] || label
      )
    const vocab =
      field === "mode"
        ? modes
        : field === "category"
          ? categories
          : field === "direction"
            ? directions
            : field === "stage"
              ? stages
              : null
    if (vocab && Object.hasOwn(vocab, label)) return t(...vocab[label])
    if (["priority", "state"].includes(field) && Object.hasOwn(states, label)) return t(...states[label])
    if (field === "priority" && label === "normal") return t("普通", "Normal")
    if (
      [
        "model_purpose",
        "model_scope",
        "model_status",
        "intake_route",
        "intake_current",
        "intake_hint",
        "intake_progress",
        "intake_medium",
        "fee_gap",
        "ar_basis",
        "ap_basis",
        "billing_phase",
        "wait_bucket",
        "state",
        "kind",
        "service",
        "relation",
        "reply",
        "channel",
        "reply_channel",
        "attention",
        "history_size",
        "booked_by",
        "customer_reply",
        "leg",
        "selection",
        "strategy",
        "factor",
        "feedback",
        "assessment",
        "event",
      ].includes(field)
    )
      return text(t, label)
    return label
  }
}

export const measure = (r: Result) => r.report.measures.find((m) => m.key === r.scope.metric)!
export function number(value: string | null | undefined) {
  if (value == null) return "—"
  const [units, frac] = value.split(".")
  return units.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (frac ? "." + frac : "")
}
export function format(m: Measure, v: string | null | undefined, t: T, units = true) {
  const u = text(t, m.unit)
  return number(v) + (v != null && units && u ? (u === "%" ? "" : " ") + u : "")
}

export function decimal(n: string, places: number) {
  const [a, f = ""] = n.replace(/^-/, "").split(".")
  return BigInt(a + f.padEnd(places, "0")) * (n.startsWith("-") ? -1n : 1n)
}
export function difference(m: Measure, value: string | null, before: string | null, t: T) {
  if (value === null || before === null) return "—"
  const p = Math.max(m.places, (value.split(".")[1] || "").length, (before.split(".")[1] || "").length)
  const n = decimal(value, p) - decimal(before, p)
  const d = (n >= 0n ? n : -n).toString().padStart(p + 1, "0")
  const raw = p ? d.slice(0, -p) + "." + d.slice(-p) : d
  return (n > 0n ? "+" : n < 0n ? "−" : "") + number(raw) + (m.unit === "%" ? t(" 个百分点", " pp") : "")
}
export function base(r: Datum, t: T, m: Measure) {
  if (!r.n) return t("无有效样本", "No observations")
  if (m.mode === "rate") return t("符合 ", "Matched ") + number(r.sum) + " / " + number(r.denominator)
  if (m.mode === "mean" && r.sum !== undefined) {
    if (m.unit === "%") return t("样本 ", "Observed ") + r.n
    const v = new Intl.NumberFormat("en-US", { maximumFractionDigits: m.places }).format(Number(r.sum))
    return t("共 ", "Total ") + v + " " + text(t, m.unit) + " · " + t("样本 ", "n = ") + r.n
  }
  if (m.mode === "ratio") return number(r.sum) + " / " + number(r.denominator)
  return t("样本 ", "Observed ") + r.n
}
export function interval(start: string, end: string) {
  return start === end ? start : start + " – " + end
}
export const titles = (t: T) => ({
  day: t("日", "Day"),
  week: t("周", "Week"),
  month: t("月", "Month"),
})
export const picks = (t: T): Attr => ({
  all: t("全部记录", "All records"),
  present: t("有值样本", "Observed"),
  absent: t("缺失或不适用", "Missing or N/A"),
  positive: t("大于零", "Above zero"),
  zero: t("等于零", "Zero"),
  negative: t("小于零", "Below zero"),
})
export function selectedCaption(data: Result, title: (k: string, v: string) => string, t: T) {
  const point = data.trend.find((i) => i.start === data.selection.slice)
  return [
    data.selection.segment ? title(data.scope.group, data.selected_label || "") : "",
    point
      ? data.report.snapshot
        ? t("截至 ", "As of ") + point.end
        : interval(point.start, point.end)
      : "",
    data.selection.include !== "all" ? picks(t)[data.selection.include] : "",
  ]
    .filter(Boolean)
    .join(" · ")
}
