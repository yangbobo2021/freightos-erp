// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, Route } from "lucide-react"
import { lazy, Suspense, useState } from "react"
import { Load, Modal } from "../ui"
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { timestamp, type T } from "../labels"
import { nameOf, type Vocabulary } from "../movement"
import type { Job } from "../types"
import "./plan.css"

const Handoffs = lazy(() => import("./handoffs"))

export type AirPlan = {
  file: number
  file_state: string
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
    proof: {
      title: [string, string]
      kind: "accept" | "depart" | "arrive"
      flight: number
      code: string
      airport: string
      at: string
    } | null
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
  arrived: ["到货已核对", "Arrival reconciled"],
}
const state: Vocabulary = {
  planned: ["待收运", "Pending"],
  accepted: ["已收运", "Accepted"],
  departed: ["已起飞", "In flight"],
  arrived: ["待理货", "At terminal"],
  completed: ["已交接", "Handed over"],
}
export function airNext(t: T, job: Job, next: string) {
  const a = job.air_plan
  if (!a) return null
  const file = (title: string) => ({ title, to: "/work/air-files/" + a.file })
  const booking = (id: number, title: string) => ({ title, to: "/work/air-bookings/" + id })
  if (["delivered", "released"].includes(next) && !a.released)
    return file(
      a.file_state === "reconciled"
        ? t("办理分单放货", "Release waybill")
        : t("核对到货拆单", "Review breakdown"),
    )
  if (!["booked", "loaded", "departed", "arrived"].includes(next)) return null
  const review = a.batches.find((b) => b.review)
  if (review) return booking(review.id, t("核对航班变更", "Review flight changes"))
  if (a.unassigned) return file(t("分配剩余舱位", "Book remaining cargo"))
  const request = a.batches.find((b) => b.state === "requested")
  if (request) return booking(request.id, t("核实订舱回执", "Verify booking response"))
  if (next === "booked") return null
  if (!a.reviewed) return file(t("复核运单", "Review waybill"))
  for (const b of a.batches) {
    const first = b.flights[0]
    if (first?.handling === "planned") return booking(b.id, t("办理航段收运", "Record acceptance"))
    if (next === "loaded") continue
    if (!first?.departed) return booking(b.id, t("核实航段起飞", "Verify uplift"))
    if (next === "arrived" && b.state !== "arrived")
      return booking(b.id, t("核对航段交接", "Review handover"))
  }
  return null
}

export function FlightPlan({ job }: { job: Job }) {
  const { t } = useLang()
  const [show, setShow] = useState(false)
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
              {f.id === b.proof?.flight && (
                <small className="flight-proof">
                  <Link to={"/work/air-bookings/" + b.id}>
                    {t(...b.proof.title)}
                    <ArrowUpRight size={13} />
                  </Link>
                  {b.proof.airport.slice(-3)} · {b.proof.at}
                </small>
              )}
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
      <button type="button" className="btn tiny trace-open" onClick={() => setShow(true)}>
        <Route size={15} />
        {t("逐段核对交接", "Trace handovers")}
      </button>
      {show && (
        <Modal title={t("空运交接核对", "Air handovers")} size="large" close={() => setShow(false)}>
          <Suspense fallback={<Load />}>
            <Handoffs job={job} />
          </Suspense>
        </Modal>
      )}
    </section>
  )
}
