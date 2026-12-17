// SPDX-FileCopyrightText: 2026 yangbobo2021
import { commercial, finance, leads, ops, sales, type T } from "./labels"
import { ledgerLinks } from "./ledgerLinks"
import type { Role } from "./types"
import type { Report } from "./metrics/data"
import type { Module, Phrase } from "./work/types"

export type Destination = { path: string; name: Phrase }
type Place = Destination & { kind: Phrase; context?: Phrase; terms?: string[] }

const extras: Record<string, string> = {
  "/responsibilities": "责任人 负责人 值班 交接 在办 分派 时效 跟踪 ownership dispatcher handover",
  "/studio": "AI 智能 助手 方案 复盘 决策 建议 assistant decisions proposals",
  "/bills":
    "应收账单 应付账单 开账 账单复核 核销 结算 发票 账单管理 AR AP invoices billing accounts payable receivable",
  "/bill-runs": "批量开账 合开 批量制单 制单批次 draft batch billing runs",
  "/charges": "费用明细 费用结算 录费用 charge lines",
  "/collections": "催款 催收 收款 chase collection",
  "/remittances": "收款 付款 结清 核销 资金流水 payments refunds receipts",
  "/aging": "未清 应收 应付 逾期 账期 aging ageing overdue balances",
  "/settings": "账号 机构 岗位 权限 语言 组织 邀请 team language members office",
  "/inbox": "收单 邮件 转委托 mail booking enquiries",
  "/documents": "附件 文件 提单 documents files",
  "/consols": "集拼 拼箱 拼单 consolidation",
  "/work/air-files": "空运中心 航空档案 MAWB HAWB 航空运单 air waybills",
  "/work/air-bookings": "空运订舱 航空订舱 空运交接 航司订舱 air bookings",
  "/work/ocean-bookings": "海运订舱 船公司订舱 FCL LCL ocean bookings",
}

function phrase(source: string): Phrase {
  const [zh, en] = source.split("|")
  return [zh, en || zh]
}

function destinations(routes: Destination[], role: Role, modules: Module[], reports: Report[]) {
  const pages = new Map<string, Place>()
  function add(d: Place) {
    const old = pages.get(d.path)
    // One destination can appear in the main menu and a specialist directory.
    if (old) {
      old.terms = [...(old.terms || []), ...d.name, ...(d.terms || [])]
      return
    }
    pages.set(d.path, d)
  }
  const menu: Phrase = ["工作区", "Workspace"],
    accounts: Phrase = ["结算", "Finance"],
    operation: Phrase = ["作业", "Workflow"]
  routes.forEach((d) => {
    if (!d.path.startsWith("/work/")) add({ ...d, kind: menu })
  })
  add({ path: "/directory/sites", name: ["网点与货品", "Sites and commodities"], kind: menu })
  add({ path: "/settings", name: ["空间设置", "Settings"], kind: menu })
  if (leads.includes(role)) {
    add({
      path: "/responsibilities?tab=analysis",
      name: ["停留分析", "Dwell analysis"],
      terms: ["卡点 瓶颈 超时 任务流转 bottlenecks dwell time"],
      kind: menu,
    })
    add({ path: "/responsibilities?tab=roster", name: ["值班安排", "Duty roster"], kind: menu })
    add({ path: "/duties", name: ["岗位交接", "Staff handover"], kind: menu })
    add({ path: "/teamwork", name: ["团队分派", "Team assignments"], kind: menu })
  }
  if (sales.includes(role))
    add({ path: "/capacity", name: ["智能承运分配", "Plan carrier capacity"], kind: menu })
  if (ops.includes(role) || role === "auditor")
    add({
      path: "/opening-shipments",
      name: ["在办交接", "Cutover"],
      terms: ["在办单票", "Opening shipments"],
      kind: menu,
    })
  ledgerLinks(role).forEach((d) => add({ ...d, kind: accounts }))
  const can = commercial.includes(role)
  if (can) {
    const prepare = finance.includes(role)
    add({
      path: prepare ? "/bill-runs" : "/bill-runs?view=history",
      name: prepare ? ["批量制单", "Prepare receivables"] : ["制单批次", "Billing runs"],
      kind: accounts,
    })
  }
  for (const m of modules)
    for (const b of m.boards) {
      add({
        path: "/work/" + b.slug,
        name: b.title,
        context: m.title,
        kind: operation,
        terms: [...b.noun, ...b.subtitle],
      })
    }
  for (const r of reports) {
    const path = (can ? "/analytics" : "/performance") + "?report=" + encodeURIComponent(r.key)
    const report = phrase(r.title)
    add({ path, name: report, kind: ["报表", "Report"] })
    for (const measure of r.measures)
      add({
        path: path + "&metric=" + encodeURIComponent(measure.key),
        name: phrase(measure.title),
        context: report,
        kind: ["指标", "Measure"],
      })
  }
  return Array.from(pages.values())
}

const compact = (s: string) =>
  s
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, "")

export function findDestinations(
  routes: Destination[],
  role: Role,
  modules: Module[],
  reports: Report[],
  t: T,
  input: string,
) {
  const needle = compact(input)
  if (!needle && input.trim()) return []
  const words = input.toLowerCase().split(/\s+/u).map(compact).filter(Boolean)
  const results = destinations(routes, role, modules, reports).flatMap((d) => {
    const title = d.name.map(compact)
    const context = (d.context || []).map(compact)
    const aliases = [...(d.terms || []), ...(extras[d.path.split("?")[0]] || "").split(" ")]
      .filter(Boolean)
      .map(compact)
    const tokens = [...title, ...aliases, ...context, ...d.kind.map(compact)]
    const score =
      !needle || title.includes(needle)
        ? 0
        : aliases.includes(needle)
          ? 1
          : title.some((v) => v.startsWith(needle))
            ? 2
            : title.some((v) => v.includes(needle))
              ? 3
              : aliases.some((v) => v.includes(needle))
                ? 4
                : words.every((w) => tokens.some((v) => v.includes(w)))
                  ? 5
                  : -1
    return score < 0
      ? []
      : [
          {
            score,
            path: d.path,
            title: d.kind,
            number: t(...d.name),
            label: d.context ? t(...d.context) : "",
            reference: "",
            kind: "place",
            more: false,
          },
        ]
  })
  return results.sort((a, b) => a.score - b.score)
}
