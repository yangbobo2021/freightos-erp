// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ApiError, createClient } from "../api"
import type { Lang, Session } from "../types"
import type { T } from "../labels"
import type { Contract, Values, Phrase } from "../work/types"
import { write, type Vault } from "./vault"

export type Action = "arrive" | "work" | "handover" | "leave" | "report" | "interrupt"
export type Stop = {
  sequence: number
  site: string
  name: string
  address: string
  note: string
  kind: string
  label: Phrase
  order: string
  instructions: string
  goods: string
  expected: number
  pieces: number
  state: string
  slot: string[]
  appointment: string
  destination: boolean
  km: string
}
type Plan = {
  protocol: number
  user: number
  operator: string
  workspace: number
  company: string
  run: number
  number: string
  plate: string
  member: number
  at: string
  earliest: string
  version: number
  km: string
  stops: Stop[]
  forms: Record<Action, Contract>
}
type Ack = { number: string; event: string; version: number; at: string }
type Item = {
  action: Action
  data: Values
  key: string
  attempted?: boolean
  ack?: Ack
  rejected?: string
}
export type RecordBook = Plan & { items: Item[] }

export async function prepare(ws: number, run: number, lang: Lang): Promise<RecordBook> {
  const plan = await createClient(lang, "", ws)<Plan>("field/" + run + "/kit")
  if (plan.protocol !== 1 || plan.workspace !== ws || plan.run !== run || !plan.stops.length)
    throw Error("请更新页面 / Reload the app")
  return { ...plan, items: [] }
}

function available(x: Stop | undefined, hold: boolean): Action[] {
  if (!hold && x) {
    if (x.state === "planned") return x.destination ? ["arrive", "interrupt"] : ["arrive"]
    if (x.state === "arrived") return ["work", "report"]
    if (x.state === "handling") return ["handover", "report"]
    if (x.state === "handled" || x.state === "diverted") return ["leave", "report"]
  }
  return []
}
export function progress(book: RecordBook, t: T) {
  const stops = book.stops.map((x) => ({ ...x }))
  let hold = false
  let at = Date.parse(book.earliest),
    km = Number(book.km)
  let version = book.version

  for (const item of book.items) {
    const { data: d, action } = item
    const x = stops[0]
    const time = Date.parse(String(d.at))
    if (!x || !available(x, hold).includes(action) || Number(d.sequence) !== x.sequence)
      throw Error(t("站序已变化，请核实。", "Check the stop sequence."))
    if (action !== "interrupt" && String(d.site).trim().toUpperCase() !== x.site.toUpperCase())
      throw Error(t("现场代码与当前站点不符。", "Wrong site for this stop."))
    if (!Number.isFinite(time) || time < at)
      throw Error(t("请按实际顺序记录发生时间。", "Record actual times in chronological order."))
    if (x.km) km = Number(x.km)
    at = time
    if (item.ack) version = item.ack.version
    switch (action) {
      case "arrive": {
        const n = Number(d.km)
        if (x.destination ? n <= km : n !== km)
          throw Error(t("请核实里程表读数。", "Check the meter reading."))
        km = n
        if (x.kind === "base") stops.shift()
        else x.state = x.kind === "stage" ? "handled" : "arrived"
        break
      }
      case "work":
        x.state = "handling"
        break
      case "handover": {
        if (String(d.order).trim().toUpperCase() !== x.order)
          throw Error(t("请核对委托编号。", "Check the order number."))
        if ((d.photo || d.signature) && !d.authorised)
          throw Error(t("影像与签名需获得授权。", "Obtain permission to retain images."))
        x.pieces += Number(d.pieces)
        if (x.pieces > x.expected)
          throw Error(t("数量超过本站待交件数。", "This exceeds the pending pieces."))
        if (x.pieces === x.expected) x.state = "handled"
        break
      }
      case "leave":
        stops.shift()
        break
      case "report":
      case "interrupt":
        hold = true
        break
    }
  }
  const x = stops[0] as Stop | undefined
  if (x?.km) km = Number(x.km)
  const actions = available(x, hold)
  return { version, stop: x, hold, actions, km }
}

export function edit(book: RecordBook, action: Action, data: Values, t: T, replace?: number) {
  const items = book.items.slice()
  const item = { action, data, key: crypto.randomUUID() }
  if (replace === undefined) items.push(item)
  else {
    if (!items[replace].rejected || items[replace].ack) throw Error(t("记录已变化", "Record changed"))
    items[replace] = item
  }
  const next = { ...book, items }
  progress(next, t)
  return next
}

function updated(v: Vault, index: number, item: Item) {
  const items = v.book.items.slice()
  items[index] = item
  return write(v, { ...v.book, items })
}

export async function transfer(
  initial: Vault,
  lang: Lang,
  t: T,
  accept: (v: Vault) => void,
  signal: AbortSignal,
) {
  let vault = initial
  const b = vault.book
  // Fetch fresh session state. A different account must not receive the original driver's payload.
  const session = await createClient(lang, "")<Session>("session", { signal })
  const same =
    session.user?.id === b.user &&
    session.user.username === b.operator &&
    session.workspaces?.some((w) => w.id === b.workspace && w.role === "driver")
  if (!same)
    throw Error(
      t("请先用准备本次运单的司机账号重新登录。", "Sign in as the original driver before uploading."),
    )
  const api = createClient(lang, session.csrf, b.workspace)
  for (let i = 0; i < b.items.length; i++) {
    if (signal.aborted || document.hidden || !navigator.onLine) return
    const item = vault.book.items[i]
    if (item.ack) continue
    if (item.rejected) throw Error(item.rejected)
    // Persist the attempt before submitting so a lost response cannot allow a change of payload.
    vault = await updated(vault, i, { ...item, attempted: true })
    accept(vault)
    const { version } = progress(vault.book, t)
    const current = vault.book.items[i]
    let ack: Ack
    try {
      ack = await api<Ack>("field/" + b.run + "/kit/" + b.member + "/" + item.action, {
        data: current.data,
        version,
        key: current.key,
        signal,
      })
      if (!ack.event || ack.number !== b.number || ack.version <= version)
        throw Error(t("回执不完整，保留待补传。", "Incomplete receipt. Record retained."))
    } catch (e) {
      if (e instanceof ApiError && e.status === 400) {
        vault = await updated(vault, i, { ...current, rejected: e.message })
        accept(vault)
      }
      if (e instanceof ApiError && e.status === 409)
        throw Error(
          t(
            "运次版本冲突，已暂停补传。请核对线上记录并联系调度。",
            "Trip changed. Upload paused. Review the live trip with dispatch.",
          ),
        )
      throw e
    }
    // Keep the event number and quantities for reconciliation. Release uploaded image copies.
    const data: Values = {}
    for (const k of ["at", "site", "sequence", "km", "order", "pieces", "reference"])
      if (k in item.data) data[k] = item.data[k]
    vault = await updated(vault, i, { ...current, data, ack })
    accept(vault)
  }
}
