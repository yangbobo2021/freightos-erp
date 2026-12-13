// SPDX-FileCopyrightText: 2026 yangbobo2021
import { day } from "../labels"
import { useLang } from "../api"
import { stateOf, type Summary } from "./data"
export function Tag({ bill: b }: { bill: Summary }) {
  const { t } = useLang()
  const tag =
    b.state === "issued" ? (!Number(b.balance) ? "paid" : b.due_on < day() ? "late" : "issued") : b.state
  return <span className={"bill-tag " + tag}>{stateOf(b, t)}</span>
}
