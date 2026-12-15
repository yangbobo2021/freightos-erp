// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { T } from "../labels"
import type { Mode, Stage } from "./types"
export const modes = (t: T): Record<Mode, string> => ({
  air: t("空运", "Air"),
  ocean: t("海运", "Ocean"),
  pod: t("签收回单", "Receipt"),
})
export const progress = (t: T): Record<Stage, string> => ({
  open: t("待核对", "Open"),
  posted: t("已办理", "Posted"),
  dismissed: t("已归档", "Filed"),
})
export function field(t: T, key: string): string {
  const names: Record<string, string> = {
    flight: t("航班号", "Flight"),
    master: t("主单号", "Master"),
    house: t("分单号", "House"),
    booking: t("订舱号", "Booking"),
    unit: t("箱号", "Container"),
    hint: t("人工检索", "Manual lookup"),
    route: t("航线", "Route"),
    vessel: t("船名", "Vessel"),
    voyage: t("航次", "Voyage"),
    cutoff: t("截止", "Cut-off"),
    depart: t("预计起飞", "Departure"),
    arrive: t("预计抵达", "Arrival"),
    etd: t("预计离港", "ETD"),
    eta: t("预计到港", "ETA"),
  }
  return key.startsWith("old_") ? t("原", "Previous ") + field(t, key.slice(4)) : names[key] || key
}
export const issue = (t: T, k: string): string =>
  (
    ({
      overflow: t("签收记录超过 100 行，请分批核实。", "More than 100 receipts. Check smaller batches."),
      caution: t(
        "原件中有否定、待核实或异常表述",
        "Check negative, pending or exception wording in the original",
      ),
      field: t("有多种读法或缺项，请逐项选择", "Conflicting or incomplete readings. Check each value"),
      manual_match: t(
        "仅凭补充的编号定位，请核对承运人证明",
        "Matched by manual lookup only. Verify the carrier evidence",
      ),
      manual: t("含人工改值", "Manual entry"),
      ignored: t("有新值未采用", "Some readings were not used"),
      mismatch: t("部分标识或原时刻不一致", "Some references or times differ"),
      multiple: t("涉及多个编号或候选班次", "Multiple references or possible services"),
      quoted: t("已跳过引用的旧邮件", "Quoted messages skipped"),
      certain: t("已核实", "Verified"),
      unread: t("有附件未读，请检查原件", "Unread attachment. Check the original"),
      truncated: t("读取范围有限，请检查原件", "Partial extraction. Check the original"),
      scan: t("附件经本地识别，请逐项对照原件", "Locally scanned text. Verify against the original"),
      long: t("已跳过过长的行", "Long lines skipped"),
      cancel: t("有停航或取消提示，请单独核实", "Possible cancellation. Verify separately"),
      many: t("原文标记过多，请拆分后核对", "Too many values. Split this notice for review"),
      uncertain: t("含待确认表述", "Provisional wording"),
      time: t("缺少完整时刻", "Missing time"),
      incomplete: t("内容不完整", "Incomplete value"),
      invalid: t("无效内容", "Invalid value"),
      zone: t("时区待核实", "Check time zone"),
      fold: t("当地时刻重复，须注明偏移", "Ambiguous time. Specify the UTC offset"),
      gap: t("该当地时刻不存在", "Nonexistent local time"),
    }) as Record<string, string>
  )[k] || k
export function clock(v: string | null | undefined) {
  return (
    v?.replace(
      /^(\d{4}-\d\d-\d\d)T(\d\d:\d\d)(:\d\d)?([+-]\d\d:\d\d|Z)$/,
      (_, d, h, s, z) => d + " " + h + (s && s !== ":00" ? s : "") + " " + z,
    ) || "—"
  )
}
export const atLine = (t: T, section: number, line: number) =>
  t("第 " + (section + 1) + " 段 · 第 " + line + " 行", "Part " + (section + 1) + " · Line " + line)
export const sourceId = (s: number, l: number) => "notice-" + s + "-" + l
