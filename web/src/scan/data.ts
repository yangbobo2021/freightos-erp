// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Doc, Mail } from "../types"
import type { T } from "../labels"
type Spot = { page: number; offset: number; score: number; clipped: boolean }
export type Location = { page: number; offset: number; line: number }
export type Reading = Location & { value: string; uncertain: boolean }
export type ScanMap = {
  scanned: number
  pages: number
  engine: "tesseract" | "vision"
  blank: number[]
  uncertain: number[]
  positions: Spot[]
  truncated: boolean
  digest: string
}
export type Scan = ScanMap & {
  text: string
  name: string
  attachment?: number
  proposal: number
  choices: Record<string, (Reading & { fragment: string; assumed?: string; truncated?: boolean })[]>
}
export type RecordOfScan = {
  at: string
  fields: Record<string, string>
  confirmed: string[]
  sources: {
    proposal: number
    filename: string
    checksum: string
    readings: Record<string, Reading[]>
    decisions: Record<string, { state: "accepted" | "corrected" | "omitted"; line: number | null }>
  }[]
}
export type Mark = { proposal: number; line: number }
export type ValueMap = Record<string, string>
type Options = Record<string, (Scan["choices"][string][number] & { scan: Scan })[]>
export const spot = (t: T, r: Pick<Location, "page" | "offset">) =>
  t("第 " + r.page + " 页 · 第 " + r.offset + " 行", "Page " + r.page + " · line " + r.offset)
function canonical(k: string, v: string) {
  if (["volume", "packages", "weight"].includes(k) && /^[\d,.]+$/.test(v)) {
    const n = Number(v.replace(/,/g, ""))
    if (Number.isFinite(n)) return String(n)
  }
  return v.trim().toUpperCase().replace(/\s+/g, " ")
}

export function compare(scans: Scan[], row: Mail | Doc, values: ValueMap, confirmed: ValueMap) {
  const options: Options = {}
  const disputed = new Set<string>(),
    pending = new Set<string>()
  const safe: ValueMap = {}
  for (const scan of scans)
    for (const [key, rows] of Object.entries(scan.choices)) {
      const list = (options[key] ??= [])
      for (const r of rows) list.push({ ...r, scan })
    }
  for (const [key, items] of Object.entries(options)) {
    const local = "subject" in row ? row.candidates[key]?.map((r) => r.value) || [] : []
    const variants = new Set(
      [...items.map((i) => i.value), row.fields[key], ...local]
        .filter(Boolean)
        .map((v) => canonical(key, v)),
    )
    if (variants.size > 1) {
      disputed.add(key)
      if (values[key]?.trim() && values[key] !== confirmed[key]) pending.add(key)
    } else if (
      !values[key]?.trim() &&
      items.every((i) => !i.uncertain && !i.scan.truncated && !i.scan.blank.length && !i.truncated)
    )
      safe[key] = items[0].value
  }
  return { options, safe, disputed, pending }
}
