// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, Container, FileCheck2 } from "lucide-react"
import { Link } from "react-router-dom"

import { useLang } from "../api"
import { timestamp, type T } from "../labels"
import { nameOf, type Vocabulary } from "../movement"
import type { Job } from "../types"
import "./plan.css"

type TextPair = [string, string]
export type SeaPlan = {
  id: number
  number: string
  reference: string
  state: string
  status: TextPair
  service: string
  kind: TextPair
  partner: boolean
  review: boolean
  zone: string
  packed: number
  calls: { departed?: string; arrived?: string }
  papers: {
    id: number
    reference: string
    master: boolean
    state: string
    status: TextPair
    expires: string | null
  }[]
  units: {
    id: number
    code: string
    equipment: string
    pieces: number
    state: string
    status: TextPair
    awaiting: boolean
    events: { stage: string; at: string }[]
  }[]
  claim: { id: number; number: string } | null
  next: { title: TextPair; to: string } | null
}

const handovers: Vocabulary = {
  aboard: ["装船", "On board"],
  landed: ["卸船", "Discharge"],
  out: ["提离", "Gate out"],
  custody: ["转场接收", "Custody receipt"],
  stripped: ["点收", "Outturn"],
  returned: ["还箱", "Empty return"],
}

export function seaNext(t: T, job: Job) {
  const pending = job.sea_plan?.next
  return pending ? { title: t(...pending.title), to: pending.to } : null
}

export function SeaProgress({ job }: { job: Job }) {
  const { t } = useLang()
  const s = job.sea_plan
  if (!s) return null
  return (
    <section className="sea-progress">
      <header>
        <Link className="link" to={"/work/ocean-bookings/" + s.id}>
          {s.number}
          <ArrowUpRight size={14} />
        </Link>
        <span>{t(...s.kind)}</span>
        <b className={s.review ? "sea-alert" : ""}>
          {s.review ? t("变更待核对", "Review change") : t(...s.status)}
        </b>
      </header>
      {(s.calls.arrived || s.calls.departed) && (
        <div className="sea-calls">
          {s.calls.departed && (
            <span>
              {t("实际开航", "Departed")} · {timestamp(s.calls.departed)}
            </span>
          )}
          {s.calls.arrived && (
            <span>
              {t("实际到港", "Arrived")} · {timestamp(s.calls.arrived)}
            </span>
          )}
          <small>{s.zone}</small>
        </div>
      )}
      {s.units.length > 0 && (
        <>
          <p>
            {s.partner ? t("本票预报", "Manifested for this job") : t("本票实装", "Packed for this job")}{" "}
            <b>
              {s.packed} / {job.packages || "—"}
            </b>{" "}
            {t("件", "pcs")}
          </p>
          {s.units.map((u) => (
            <article key={u.id}>
              <div>
                <Container size={15} />
                <Link to={"/work/sea-units/" + u.id}>{u.code}</Link>
                <span>
                  {u.equipment} · {u.pieces} {t("件", "pcs")}
                </span>
                <b className={u.awaiting ? "sea-alert" : ""}>
                  {u.awaiting ? t("转场待接收", "Custody pending") : t(...u.status)}
                </b>
              </div>
              {!!u.events.length && (
                <details>
                  <summary>
                    {t("交接时间", "Handling times")} · {s.zone}
                  </summary>
                  {u.events.map((e) => (
                    <div key={e.stage}>
                      <span>{nameOf(t, handovers, e.stage)}</span>
                      <time dateTime={e.at}>{timestamp(e.at)}</time>
                    </div>
                  ))}
                </details>
              )}
            </article>
          ))}
        </>
      )}
      {s.papers.map((b) => (
        <article key={b.id}>
          <div>
            <FileCheck2 size={15} />
            <span>{b.master ? t("主单", "Master") : t("分单", "House")}</span>
            <Link to={"/work/ocean-bills/" + b.id}>{b.reference}</Link>
            <b>{t(...b.status)}</b>
          </div>
          {b.expires && (
            <p>
              {t("提货截止", "Valid through")} · {timestamp(b.expires)} · {s.zone}
            </p>
          )}
        </article>
      ))}
      {s.claim && (
        <Link className="sea-alert" to={"/work/sea-claims/" + s.claim.id}>
          {t("点收差异", "Tally discrepancy")} · {s.claim.number}
        </Link>
      )}
    </section>
  )
}
