// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect } from "react"
import { Clock3, Route } from "lucide-react"
import { useLang } from "../api"
import { day, timestamp } from "../labels"
import { directions, icons, modes, nameOf, type Vocabulary } from "../movement"
import { clocks, stages, urgency, type Entry } from "./data"

export function useFresh(retry: () => void, paused = false) {
  useEffect(() => {
    if (paused) return
    function refresh() {
      if (!document.hidden) retry()
    }
    const timer = window.setInterval(refresh, 60000)
    document.addEventListener("visibilitychange", refresh)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", refresh)
    }
  }, [retry, paused])
}
export function Options({ words, counts }: { words: Vocabulary; counts?: Record<string, number> }) {
  const { t } = useLang()
  return (
    <>
      {Object.entries(words).map(([k, pair]) => (
        <option key={k} value={k}>
          {t(...pair)}
          {counts ? " · " + (counts[k] || 0) : ""}
        </option>
      ))}
    </>
  )
}

export function Stage({ entry: r }: { entry: Entry }) {
  const { t } = useLang()
  return <span className={"rq-stage s-" + r.stage}>{nameOf(t, stages, r.stage)}</span>
}

export function RouteLabel({ entry: r }: { entry: Entry }) {
  const { t } = useLang()
  const Icon = icons[r.mode] || Route
  return (
    <div className="rq-route">
      <b>
        <Icon size={15} />
        {r.origin || "—"} <span>→</span> {r.destination || "—"}
      </b>
      <small>
        {[nameOf(t, modes, r.mode), nameOf(t, directions, r.direction)].filter(Boolean).join(" · ") ||
          t("待核对路线", "Check route")}
      </small>
    </div>
  )
}

export function Deadline({ entry: r }: { entry: Entry }) {
  const { t } = useLang()
  if (!r.active)
    return (
      <div>
        <strong>{t("已结案", "Closed")}</strong>
        <small>
          {r.issued_at
            ? t("出具 ", "Issued ") + timestamp(r.issued_at).slice(5)
            : t("未出具报价", "No issued quote")}
        </small>
      </div>
    )
  if (!r.due || !r.clock)
    return (
      <div>
        <span>—</span>
        <small>{t("未设定时限", "No deadline")}</small>
      </div>
    )
  const date = timestamp(r.due),
    today = day()
  const label =
    date.slice(0, 10) === today
      ? t("今天 ", "Today ") + date.slice(11)
      : date.slice(today.slice(0, 4) === date.slice(0, 4) ? 5 : 0)
  return (
    <div className={"rq-clock u-" + r.urgency}>
      <strong title={date}>
        <Clock3 size={14} />
        {label}
      </strong>
      <small>
        {nameOf(t, clocks, r.clock)}
        {r.urgency !== "on_time" && " · " + nameOf(t, urgency, r.urgency)}
      </small>
    </div>
  )
}
export const dateInput = (iso: string, offset: number) =>
  timestamp(new Date(Date.parse(iso) + offset * 60000).toISOString()).replace(" ", "T")
