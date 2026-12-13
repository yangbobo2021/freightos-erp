// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { timestamp } from "../labels"
import { nameOf, type Vocabulary } from "../movement"
import type { Job } from "../types"
import "./plan.css"

export type AirPlan = {
  file: number
  house: number
  label: string
  number: string
  phase: string
  confirmed: number
  unassigned: number
  pieces: number
  zone: string
  reviewed: boolean
  released: string | null
  etd: string | null
  eta: string | null
  cutoff: string | null
  batches: {
    id: number
    number: string
    pieces: number
    state: string
    review: boolean
    request: string
    flights: {
      id: number
      code: string
      partner: boolean
      origin: string
      destination: string
      status: string
      handling: string
      depart: string
      arrive: string
      departed: string | null
      arrived: string | null
    }[]
  }[]
}
const booking: Vocabulary = {
  requested: ["待承运确认", "Requested"],
  confirmed: ["已确认", "Confirmed"],
  travelling: ["在途", "In transit"],
  arrived: ["已收齐", "Received"],
}
const state: Vocabulary = {
  planned: ["待收运", "Pending"],
  accepted: ["已收运", "Accepted"],
  departed: ["已起飞", "In flight"],
  arrived: ["待理货", "At terminal"],
  completed: ["已交接", "Handed over"],
}
export function FlightPlan({ job }: { job: Job }) {
  const { t } = useLang()
  const a = job.air_plan
  if (!a) return null
  const left = a.pieces - a.confirmed - a.unassigned
  return (
    <section className="house-flight">
      <div>
        <Link className="link" to={"/work/air-files/" + a.file}>
          {a.number} <ArrowUpRight size={15} />
        </Link>
        <span>{a.label}</span>
        <b>
          {a.released
            ? t("已放货 ", "Released ") + timestamp(a.released)
            : a.reviewed
              ? t("已复核", "Verified")
              : t("待复核运单", "Review waybill")}
        </b>
      </div>
      <p>
        {t("确认舱位", "Confirmed")}{" "}
        <b>
          {a.confirmed} / {a.pieces}
        </b>{" "}
        {t("件", "pcs")}
        {!!a.unassigned && (
          <span>
            {" "}
            · {t("待分配 ", "Unassigned ")}
            {a.unassigned}
          </span>
        )}
        {!!left && (
          <span>
            {" "}
            · {t("待核实 ", "Pending ")}
            {left}
          </span>
        )}
      </p>
      {a.batches.map((b) => (
        <article key={b.id}>
          <div>
            <Link to={"/work/air-bookings/" + b.id}>
              {b.number}
              <ArrowUpRight size={13} />
            </Link>
            <b>
              {b.pieces} {t("件", "pcs")}
            </b>
            <span className={b.review ? "changed" : ""}>
              {b.review ? t("改期待核", "Review change") : nameOf(t, booking, b.state)}
            </span>
          </div>
          {b.flights.map((f) => (
            <div key={f.id}>
              <Link to={"/work/flights/" + f.id}>{f.code}</Link>
              {f.partner && <span>{t("代理订舱", "Agent booking")}</span>}
              <span>
                {f.origin.slice(-3)} → {f.destination.slice(-3)}
              </span>
              <span className={f.status === "cancelled" ? "changed" : ""}>
                {f.status === "cancelled" ? t("已停航", "Cancelled") : nameOf(t, state, f.handling)}
              </span>
              <small>
                {f.depart} → {f.arrive}
              </small>
              {(f.departed || f.arrived) && (
                <small>
                  {t("实际", "Actual")} · {f.departed ? timestamp(f.departed) : "—"} →{" "}
                  {f.arrived ? timestamp(f.arrived) : "—"} · {a.zone}
                </small>
              )}
            </div>
          ))}
        </article>
      ))}
      <small>
        {t("整票日期按", "Shipment dates in")} {a.zone}
        {t(
          "，须全量确认，以最后一批为准。各航段计划用机场当地时间。",
          ". Uses the final batch once fully confirmed. Flight times are local to each airport.",
        )}
      </small>
      <p>
        {t("原集运计划", "Master schedule")} · {job.sailing?.etd} → {job.sailing?.eta}
      </p>
    </section>
  )
}
