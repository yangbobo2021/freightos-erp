// SPDX-FileCopyrightText: 2026 yangbobo2021
import { fields, type T } from "../labels"

type Cell = string | number
export type Values = Record<string, Cell>
type Problem = { row: number; key: string; code: string }
export type Sheet = {
  digest: string
  checksum: string
  sheet: string
  header: number
  count: number
  first: number | null
  last: number | null
  totals: Values
  reported: Values
  total_row: number | null
  problems: Problem[]
  problem_count: number
  usable: boolean
  missing: string[]
}
export type Line = { row: number; raw: Record<string, string>; values: Values; cube: string | null }
export type Check = {
  job: number
  job_version: number
  version: number
  number: string
  quantity: number
  category: string
  special: boolean
  values: Values
  differences: string[]
  checks: string[]
  blocked: string[]
}
export type Detail = Sheet & {
  columns: { key: string; unit: string; each: boolean; index: number; title: string }[]
  reported_raw: Values
  lines: Line[]
  transfer?: Check
}
export type Preview = {
  job: string
  document: string
  rows: number[]
  changes: { row: number; values: Values }[]
  lines: Values[]
  totals: Values
  digest: string
  clearance: string
  evidence: string
}
export const amounts = ["packages", "weight", "volume"]
export const editable = ["goods", "country", "package_type", "unit"]
export const dims = ["length_cm", "width_cm", "height_cm"]

const names: Record<string, [string, string]> = {
  ...fields,
  goods: ["品名", "Goods"],
  package_type: ["包装类型", "Package type"],
  unit: ["单元序号", "Unit no."],
  country: ["原产国", "Origin country"],
  category: ["货类", "Cargo type"],
  marks: ["唛头", "Marks"],
  net: ["净重 (kg)", "Net (kg)"],
  weight: ["毛重 (kg)", "Gross (kg)"],
  volume: ["体积 (m³)", "Volume (m³)"],
  length_cm: ["长 (cm)", "Length (cm)"],
  width_cm: ["宽 (cm)", "Width (cm)"],
  height_cm: ["高 (cm)", "Height (cm)"],
  temp_min: ["温度下限", "Min °C"],
  temp_max: ["温度上限", "Max °C"],
  sku: ["货号", "SKU"],
  lot: ["批次", "Lot"],
  serial: ["序列号", "Serial"],
}
export const field = (key: string, t: T) => (names[key] ? t(...names[key]) : key)
export const lineLabel = (n: number, t: T) =>
  n ? t("第 " + n + " 行", "Row " + n) : t("工作簿", "Workbook")
export const measureName = (unit: string) =>
  (({ m3: "m³", cm3: "cm³", ft3: "ft³" }) as Record<string, string>)[unit] || unit
export const issue: Record<string, [string, string]> = {
  duplicate: ["表头重复", "Duplicate column"],
  unit: ["请核实单位或改用明确单位", "Missing, unsupported or conflicting unit"],
  formula: ["含公式或单元格错误，请提供核实后的数值", "Formula or cell error. Supply checked values."],
  subtotal: ["请移除小计，仅保留末行合计", "Remove subtotals. Keep one grand total."],
  multiple: [
    "含多张表、重复表头或多个合计，请分开提交",
    "Separate tables, repeated headings or multiple totals.",
  ],
  unlabelled: [
    "疑似合计行，请在原表明确标注合计",
    "Possible total row. Label it clearly on the source sheet.",
  ],
  trailing: ["合计后仍有内容，请核对资料范围", "There is more content after the grand total."],
  missing: ["缺少必要数值", "Missing value"],
  empty: ["未找到有效明细", "No detail rows."],
  dimension: [
    "请用正数填写尺寸，换算成厘米后最多两位小数",
    "Use positive dimensions with up to two decimal places in cm.",
  ],
  dimensions: ["单件长宽高或件数不完整", "Incomplete dimensions or package count."],
  limit: ["超出读取范围，请分表核实", "Reading limit reached. Split the table."],
  gross: ["净重大于毛重", "Net exceeds gross."],
  cube: ["尺寸算出的体积与原表不符", "Volume differs from dimensions."],
  range: ["数量或数值超出允许范围", "Number outside the supported range."],
  incomplete: ["各行数据不齐，无法汇总", "Incomplete column. Cannot total."],
  total: ["明细合计和原表合计不一致", "Sum of rows differs from the reported total."],
  hidden: ["包含隐藏的行、列或工作表", "Hidden rows, columns or sheet."],
  file: ["文件格式无法完整读取", "File could not be read in full."],
  number: ["请用数字和小数点，件数须为正整数", "Use a decimal point. Package counts must be whole."],
}
export const reasons: Record<string, [string, string]> = {
  role: ["请由有货物录入权限的同事转入。", "Ask a cargo editor to import."],
  kind: ["只可从装箱单或其他类原件转入。", "Use a packing list or an original classified as Other."],
  review: ["请先完成有效单证的复核。", "Review the active document first."],
  incomplete: [
    "须有核算通过的件数、毛重和体积。",
    "Checked packages, gross weight and volume are required.",
  ],
  document: ["与单证复核值不同", "Differs from reviewed document"],
  shipment: ["与单票不同", "Differs from shipment"],
  stage: ["已离开可编辑阶段。", "This shipment stage is locked."],
  existing: ["单票已有货物明细。", "Cargo already exists."],
  reserved: ["请在客户装箱单核实已有方案。", "Check existing customer packing plans."],
}
export function needsNote(s: Sheet, values: Record<string, string>) {
  return (
    !s.usable ||
    amounts.some(
      (k) =>
        s.totals[k] != null &&
        (!values[k]?.trim() || Number(values[k].replaceAll(",", "")) !== Number(s.totals[k])),
    )
  )
}
