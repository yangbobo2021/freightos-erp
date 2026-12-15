// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Role } from "../types"
import { ops } from "../labels"
import type { Mode } from "./types"

export function noticeAccess(role: Role) {
  return ops.includes(role) || role === "dispatch"
}
export function carrierMode(value: string): Mode | undefined {
  if (
    /签收(?:单号|凭单|回单|证明)|凭单号|\b(?:proof of delivery|delivery receipt|pod (?:no|number|ref))\b/i.test(
      value,
    ) &&
    /签收(?:人|时间)|实收件数|\b(?:signed by|received by|received pieces|pieces received|delivered at|signed at)\b/i.test(
      value,
    )
  )
    return "pod"
  const air =
    /(?:航班|航空主运单|主运单|分运单|\b(?:flt|flight|[mh]?\/?awb)\b)|(?:[a-z0-9]{2,3}[ -]?\d{1,5}[a-z]?\s+[A-Z]{3}\s*[-→/]\s*[A-Z]{3})/i.test(
      value,
    )
  const ocean =
    /船名|航次|主提单|分提单|开船|船期|截关|\b(?:vessel|voy(?:age)?|sailing|[mh]\/?b\/?l|cntr|container)\b/i.test(
      value,
    )
  return air === ocean ? undefined : air ? "air" : "ocean"
}
// Route a likely carrier change to a local review step. Preserve ordinary
// tracking, pricing and reporting questions and allow an explicit override.
export function isChange(value: string, role: Role) {
  if (
    noticeAccess(role) &&
    carrierMode(value) === "pod" &&
    !/[?？]|询价|报价|查询|查一下|多少|what|when|how|why|where/i.test(value)
  )
    return true
  if (
    !noticeAccess(role) ||
    !value ||
    /[?？]|询价|报价|查件|查询|查一下|委托|\b(?:track|quote|RFQ|quotation|what|when|why|how|where)\b/i.test(
      value,
    )
  )
    return false
  const mode = carrierMode(value)
  if (!mode || mode === "pod" || (mode === "ocean" && role === "dispatch")) return false
  if (
    mode === "ocean" &&
    /^\s*(?:(?:ship|vessel)\s+)?(?:AT[AD]\b|actual (?:time of |vessel )?(?:departure|sailing|arrival)\b|实际(?:开航|离港|开船|启航|到港|抵港)).{0,65}20\d\d/im.test(
      value,
    )
  )
    return true
  return /停航|航班取消|取消航班|甩柜|换船|改期|改配|延误|延至|推迟|顺延|调整后|变更后|新(?:船名|到达|航次|起飞|截关|截货)|\b(?:reschedul(?:ed?|ing)|delay(?:ed)?|revised|postponed|rerouted|cancel(?:l?ed|lation)?|CXL|suspended|rolled|(?:new|updated)\s+(?:ET[AD]|ST[AD]|vessel|voyage|arrival|departure|cut[ -]?off))\b/i.test(
    value,
  )
}
