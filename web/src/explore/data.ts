// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useApp, useLang } from "../api"
import { stages, states, costStages, documents, money, timestamp } from "../labels"
import { modes, directions, categories } from "../movement"
import type { View, Facts, Pair, Pointer } from "../companion/types"

export type Field = {
  key: string
  type: string
  title: Pair
  note?: Pair
  unit: string
  choices: string[]
  relation: string | null
  computed?: boolean
  source: string
}
export type Subject = {
  key: string
  title: Pair
  identity: string
  proof: Pair
  defaults: string[]
  fields: Field[]
  computed: Field[]
}
export type Catalogue = { subjects: Subject[]; role: string; time_zone: string }
export type Source = Pointer & {
  number: string
  excerpt?: string
  hit?: string
  indexed?: boolean
  side?: string
  amount?: string
  tax?: string
  currency?: string
  estimate?: string
  stage?: string
  when?: string
  event?: string
  checksum?: string
  page?: number
}
export type Row = Pointer & {
  comparison?: { status: string; changed: boolean; values: Record<string, [unknown, unknown]> }
  number: string
  version?: number
  path?: string
  seal?: string
  revision?: number
  values: Facts
  flagged: boolean
  missing: Record<string, string>
  sources: Source[]
}
export type Datum = { value: string | number | null; n: number; unit: string; missing: number }
export type Totals = Record<string, Datum[]>
export type Frame = { values: Facts; metrics: Totals }
export type Term = {
  id: number
  version: number
  title: string
  summary: string
  kind: string
  parameters: View
}
export type Answer = {
  captured?: {
    at: string
    version: number
    sha256: string
    comparison: {
      added: number
      removed: number
      changed: number
      counts: { matched: number; missing: number }
    }
  }
  view: View
  fields: Field[]
  columns: string[]
  digest: string
  basis: {
    concept?: Term
    day: string
    at?: string
    timezone: string
    valuation?: { number: string; version: number }
  }
  counts: { matched: number; excluded: number; population: number; missing: number }
  reasons: { reason: Pair; count: number }[]
  rows: Row[]
  sample: "matched" | "missing"
  page: number
  limit: number
  totals: Totals
  groups: Frame[]
}
export type Update = (v: Partial<View>) => void
export function definition(view: View) {
  const { kind, columns, group, sort, layout, filters, definition } = view
  return { kind, columns, group, sort, layout, filters, definition }
}
export function projected(subject: Subject, all: Subject[], extra: Field[] = []) {
  const fields = [...subject.fields, ...subject.computed]
  for (const link of subject.fields) {
    const other = all.find((x) => x.key === link.relation)
    if (!other) continue
    for (const f of [...other.fields, ...other.computed])
      fields.push({
        ...f,
        key: link.key + "." + f.key,
        title: [link.title[0] + " / " + f.title[0], link.title[1] + " / " + f.title[1]],
      })
  }
  for (const f of extra) if (!fields.some((x) => x.key === f.key)) fields.push(f)
  return fields
}
export const operators: Record<string, Pair> = {
  eq: ["等于", "equals"],
  ne: ["不等于", "is not"],
  contains: ["包含", "contains"],
  starts: ["开头为", "starts with"],
  ends: ["结尾为", "ends with"],
  lt: ["小于", "less than"],
  gt: ["大于", "more than"],
  lte: ["不超过", "at most"],
  gte: ["不低于", "at least"],
  between: ["介于", "between"],
  in: ["属于", "one of"],
  today: ["今天", "today"],
  this_year: ["今年", "this year"],
  this_month: ["本月", "this month"],
  missing: ["为空", "missing"],
  present: ["有值", "present"],
}
export const metrics: Record<string, Pair> = {
  count: ["记录数", "Records"],
  sum: ["合计", "Sum"],
  avg: ["平均", "Average"],
  max: ["最高", "Maximum"],
  min: ["最低", "Minimum"],
  rate: ["占比", "Rate"],
  distinct: ["去重数", "Distinct"],
  present: ["有值数", "Present"],
  missing: ["缺失数", "Missing"],
}
const nouns: Record<string, Record<string, Pair>> = {
  mode: modes,
  direction: { ...directions, AR: ["应收", "AR"], AP: ["应付", "AP"] },
  category: categories,
  state: states,
  stage: stages,
  kind: documents,
  cost_stage: costStages,
  priority: { high: ["紧急", "High"], normal: ["普通", "Normal"] },
}
export function fmt(raw: unknown, unit?: string) {
  if (raw === null || raw === undefined || raw === "") return "—"
  const v = String(raw)
  if (unit && /^[A-Z]{3}$/.test(unit)) return unit + " " + money(v, unit)
  const n = Number(v)
  const text =
    Number.isFinite(n) && Math.abs(n) < 1e14
      ? n.toLocaleString("en-US", { maximumFractionDigits: unit === "%" ? 3 : 4 })
      : v
  return text + (unit === "%" ? "%" : unit ? " " + unit : "")
}

export function useText(fields: Field[]) {
  const { t, lang } = useLang(),
    { geography } = useApp()
  const by = Object.fromEntries(fields.map((f) => [f.key, f]))
  function label(key: string) {
    return by[key] ? t(...by[key].title) : key
  }
  function metric(key: string) {
    const [op, field] = key.split(":")
    return (field ? label(field) + " · " : "") + (metrics[op] ? t(...metrics[op]) : op)
  }
  function show(key: string, v: unknown, row: Facts = {}): string {
    const f = by[key],
      name = key.split(".").at(-1) || key
    if (v == null || v === "") return "—"
    if (Array.isArray(v)) return v.map((x) => show(key, x, row)).join(" / ")
    if (typeof v === "object") return JSON.stringify(v)
    const s = String(v)
    if (["from_country", "to_country", "country"].includes(name))
      return geography?.countries[s]?.[lang] || s
    const localized = nouns[name]?.[s]
    if (localized) return t(...localized)
    if (f?.type === "instant") return timestamp(s)
    if (f?.type === "boolean") return v === true || s === "true" ? t("是", "Yes") : t("否", "No")
    if (f?.type === "integer" || f?.type === "decimal") {
      const prefix = key.split(".").slice(0, -1)
      const currency = row[[...prefix, f.unit.split("/")[0]].join(".")]
      if (f.unit.includes("currency")) return currency ? fmt(s, String(currency)) : s
      return fmt(s, f.unit === "%" ? "%" : "")
    }
    return s
  }
  return { t, lang, by, label, metric, show }
}
export function pointer(row: Row): Pointer {
  return { kind: row.kind, id: row.id, ...(row.version ? { version: row.version } : {}) }
}
export function combine(where: Facts | undefined, items: Facts[]) {
  const all = where ? [...(Array.isArray(where.all) ? where.all : [where]), ...items] : items
  return all.length === 0 ? undefined : all.length === 1 ? all[0] : { all }
}
