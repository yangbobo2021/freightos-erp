// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useParams } from "react-router-dom"
import {
  AlertTriangle,
  ArrowRight,
  ChevronRight,
  PackageCheck,
  Plane,
  Container,
  Truck,
  Check,
  Clock3,
} from "lucide-react"
import { useLang } from "../api"
import { stages, timestamp, type T, count } from "../labels"
import { nameOf, modeLabel, icons, stageName, type Vocabulary, modes, directions } from "../movement"
import { Load, Empty } from "../ui"
import { SendFile } from "./papers"
import { usePortal, useClientData } from "./runtime"
import { type Listing, PageTitle, Pages, Filter, Views, SearchField, Reset, useFilters } from "./listing"
import "./track.css"

type Time = string | null
export type Job = {
  id: number
  number: string
  mode: string
  direction: string
  origin: string
  destination: string
  stage: string
  requires_boxes: boolean
  house: string
  master: string
  reference: string
  pieces: number | null
  eta: Time
  etd: Time
  arrived: Time
  departed: Time
  delivered: Time
  alerts: string[]
}
type Leg = {
  mode: string
  origin: string
  destination: string
  depart: Time
  arrive: Time
  departed: Time
  arrived: Time
}
type Tracking = Job & {
  approved_pieces: number | null
  signed_pieces: number | null
  version: number
  direct: boolean
  service: string
  kg: string | null
  cbm: string | null
  milestones: { stage: string; day: Time }[]
  legs: Leg[]
  air: {
    confirmed: number
    total: number
    batches: { pieces: number; flights: (Omit<Leg, "mode"> & { code: string })[] }[]
  } | null
  units: {
    code: string
    equipment: string
    pieces: number | null
    status: [string, string]
    events: { at: string; stage: string }[]
  }[]
  handovers: {
    mode: string
    purpose: string
    collected_at: Time
    received_at: Time
    received: number
    state: string
    incident: string
    forecast: string
  }[]
}

const views: Vocabulary = {
  all: ["全部", "All"],
  live: ["进行中", "Active"],
  attention: ["需关注", "Attention"],
  done: ["已结束", "Finished"],
}
const stagesShown: Vocabulary = {
  ...stages,
  draft: ["准备中", "In preparation"],
  booked: ["订舱或预报", "Booked or advised"],
  loaded: ["已装载", "Loaded"],
  arrived: ["已到达", "Arrived"],
}
const alerts: Vocabulary = {
  recheck: ["运输计划待确认", "Schedule under review"],
  air_issue: ["空运货物异常", "Air shipment discrepancy"],
  sea_claim: ["箱货交接异常", "Container discrepancy"],
  delivery_review: ["交付件数核实中", "Delivery quantity under review"],
  trucking_hold: ["承运交接暂停", "Carrier handover on hold"],
}
const progress: Vocabulary = {
  aboard: ["装船", "Loaded"],
  landed: ["卸船", "Discharged"],
  out: ["出场", "Gate out"],
  custody: ["接管", "In custody"],
  stripped: ["拆箱", "Unpacked"],
  returned: ["还箱", "Returned"],
}
const purpose: Vocabulary = {
  first: ["上门取货", "Collection"],
  main: ["干线运输", "Linehaul"],
  leg: ["分段运输", "Route leg"],
  last: ["末端派送", "Last mile"],
}
const incident: Vocabulary = {
  delay: ["延误", "Delay"],
  refusal: ["拒收", "Refusal"],
  short: ["短少", "Shortage"],
  damage: ["残损", "Damage"],
  other: ["其他异常", "Exception"],
}

function stage(t: T, j: Job, s = j.stage) {
  return stageName(t, s, j) || nameOf(t, stages, s)
}
function RouteLine({ j }: { j: Job }) {
  const { t } = useLang(),
    Icon = icons[j.mode]
  return (
    <div className="ct-lane">
      <div>
        <Icon size={18} />
        {j.origin}
        <ArrowRight size={16} />
        {j.destination}
      </div>
      <small>{modeLabel(t, j)}</small>
    </div>
  )
}
function Status({ j }: { j: Job }) {
  const { t } = useLang()
  return (
    <div className="ct-status">
      <span data-stage={j.stage}>{stage(t, j)}</span>
      {j.alerts.map((a) => (
        <strong key={a}>
          <AlertTriangle size={14} />
          {nameOf(t, alerts, a)}
        </strong>
      ))}
    </div>
  )
}
function Dates({ j }: { j: Job }) {
  const { t } = useLang()
  return (
    <div className="ct-dates">
      <div>
        <small>{j.departed ? t("实际出发", "Departed") : t("预计出发", "Planned departure")}</small>
        <b>{j.departed || j.etd || "—"}</b>
      </div>
      <div>
        <small>{j.arrived ? t("实际到达", "Arrived") : t("预计到达", "Expected arrival")}</small>
        <b>{j.arrived || j.eta || "—"}</b>
      </div>
    </div>
  )
}

export function Shipments() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Job>>("jobs" + query)
  return (
    <section className="portal-page">
      <PageTitle title={t("货物追踪", "Track freight")} />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField
            label={t("单号、客户参考、箱号或地点", "Reference, shipment, container or place")}
          />
          <Filter name="mode" label={t("全部运输方式", "All modes")} choices={modes} />
          <Filter name="direction" label={t("全部方向", "All directions")} choices={directions} />
          <Filter name="stage" label={t("全部进度", "All stages")} choices={stagesShown} />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {data.results.length === 0 && (
              <Empty action={<Reset />}>
                {t("当前范围内没有匹配的单票", "No matching shipments within your access")}
              </Empty>
            )}
            {data.results.map((j) => (
              <Link
                key={j.id}
                className="ct-entry"
                to={"/client/jobs/" + j.id + query}
                aria-label={j.number}
              >
                <div className="ct-number">
                  <b>{j.number}</b>
                  <small>{[j.reference, j.house || j.master].filter(Boolean).join(" · ") || "—"}</small>
                </div>
                <RouteLine j={j} />
                <Dates j={j} />
                <Status j={j} />
                <ChevronRight size={17} />
              </Link>
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
    </section>
  )
}

function Stops({ leg, flight }: { leg: Leg; flight?: string }) {
  const { t } = useLang()
  return (
    <div className="ct-stop">
      <strong>{flight || nameOf(t, modes, leg.mode)}</strong>
      {(
        [
          ["origin", "depart", "departed"],
          ["destination", "arrive", "arrived"],
        ] as const
      ).map(([node, start, end]) => {
        const a = leg[start],
          b = leg[end]
        return (
          <div key={node}>
            <b>{leg[node]}</b>
            {a && (
              <span>
                {t("计划", "Planned")} · {flight ? a : timestamp(a)}
              </span>
            )}
            {b && (
              <span className="accent">
                {t("实际", "Actual")} · {timestamp(b)}
              </span>
            )}
          </div>
        )
      })}
    </div>
  )
}

function Transport({ j }: { j: Tracking }) {
  const { t } = useLang()
  return (
    <>
      {j.air && (
        <section className="portal-sheet ct-box">
          <h2>
            <Plane size={18} />
            {t("分批航程", "Flight batches")}
          </h2>
          <p>
            {t("已确认舱位", "Confirmed capacity")} · {j.air.confirmed} / {j.air.total} {t("件", "pcs")}
          </p>
          {j.air.batches.map((batch, k) => (
            <div key={k} className="ct-group">
              <h3>
                {t("批次", "Batch")} {k + 1} · {batch.pieces} {t("件", "pcs")}
              </h3>
              {batch.flights.map((flight, i) => (
                <Stops leg={{ ...flight, mode: "air" }} flight={flight.code} key={i} />
              ))}
            </div>
          ))}
          <small>
            {t(
              "计划时刻按机场当地时间及其 UTC 偏移显示。",
              "Flight schedules use airport local times with UTC offsets.",
            )}
          </small>
        </section>
      )}
      {!!j.units.length && (
        <section className="portal-sheet ct-box">
          <h2>
            <Container size={18} />
            {t("本票箱货", "Your containers")}
          </h2>
          {j.units.map((u, i) => (
            <div key={i} className="ct-group">
              <h3>
                {u.code} · {u.equipment}
              </h3>
              <p>
                {t(...u.status)}
                {u.pieces !== null && " · " + u.pieces + " " + t("件", "pcs")}
              </p>
              {u.events.map((e) => (
                <div className="ct-time" key={e.stage}>
                  <span>{nameOf(t, progress, e.stage)}</span>
                  <time>{timestamp(e.at)}</time>
                </div>
              ))}
            </div>
          ))}
        </section>
      )}
      {!!j.legs.length && (
        <section className="portal-sheet ct-box">
          <h2>
            <Truck size={18} />
            {t("分段运输", "Transport legs")}
          </h2>
          {j.legs.map((leg, k) => (
            <Stops key={k} leg={leg} />
          ))}
        </section>
      )}
      {!!j.handovers.length && (
        <section className="portal-sheet ct-box">
          <h2>
            <PackageCheck size={18} />
            {t("承运交接", "Carrier handovers")}
          </h2>
          {j.handovers.map((h, i) => (
            <div key={i} className="ct-group">
              <h3>
                {nameOf(t, purpose, h.purpose)} · {nameOf(t, modes, h.mode)}
              </h3>
              {h.state === "hold" && (
                <p className="negative">
                  {t("暂停", "On hold")} · {nameOf(t, incident, h.incident)}
                </p>
              )}
              {h.collected_at && (
                <div className="ct-time">
                  <span>{t("提货", "Collected")}</span>
                  <time>{timestamp(h.collected_at)}</time>
                </div>
              )}
              {h.received_at ? (
                <div className="ct-time">
                  <span>
                    {t("签收", "Received")} · {h.received} {t("件", "pcs")}
                  </span>
                  <time>{timestamp(h.received_at)}</time>
                </div>
              ) : (
                h.state !== "hold" && (
                  <div className="ct-time">
                    <span>{t("预计交接", "Expected handover")}</span>
                    <time>{timestamp(h.forecast)}</time>
                  </div>
                )
              )}
            </div>
          ))}
        </section>
      )}
    </>
  )
}

export function Shipment() {
  const { id } = useParams(),
    { t } = useLang(),
    { grant } = usePortal()
  const { data: j, error, retry } = useClientData<Tracking>("jobs/" + id)
  if (!j) return <Load error={error} retry={retry} />
  const facts = [
    [t("客户参考", "Your reference"), j.reference],
    [t("分单号", "House bill"), j.house],
    [t("直单号", "Direct bill"), j.master],
    [t("运输服务", "Service"), j.service],
    [t("委托件数", "Booked pieces"), j.pieces],
    [t("委托重量", "Booked weight"), j.kg && count(j.kg) + " kg"],
    [t("委托体积", "Booked volume"), j.cbm && count(j.cbm) + " m³"],
    [t("核准交付件数", "Approved for delivery"), j.approved_pieces],
    [t("实际签收件数", "Signed quantity"), j.signed_pieces],
  ]
  return (
    <section className="portal-page">
      <PageTitle
        title={j.number}
        actions={
          <>
            <Link className="btn" to={"/client/notices?job=" + j.id}>
              {t("本票通知", "View notices")}
            </Link>
            {grant.permissions.includes("service") && (
              <Link className="btn" to={"/client/services?job=" + j.id}>
                {t("本票服务", "Services")}
              </Link>
            )}
            {grant.permissions.includes("packing") && (
              <Link className="btn" to={"/client/packing/" + j.id}>
                {t("本票装箱单", "Packing list")}
              </Link>
            )}
            {grant.permissions.includes("documents") && (
              <>
                <Link className="btn" to={"/client/papers?job=" + j.id}>
                  {t("本票补件", "Submissions")}
                </Link>
                {!["closed", "cancelled"].includes(j.stage) && <SendFile job={j} />}
              </>
            )}
          </>
        }
        back={["/client/jobs", t("货物追踪", "Track freight")]}
      />
      <section className="ct-route">
        <RouteLine j={j} />
        <Dates j={j} />
        <Status j={j} />
      </section>
      <div className="ct-details">
        <div className="ct-side">
          <section className="portal-sheet ct-box">
            <h2>{t("运输节点", "Milestones")}</h2>
            <ol>
              {j.milestones.map((m) => (
                <li
                  key={m.stage}
                  className={m.day ? "recorded" : ""}
                  aria-current={m.stage === j.stage ? "step" : undefined}
                >
                  <i>{m.day ? <Check size={13} /> : <Clock3 size={13} />}</i>
                  <span>{stage(t, j, m.stage)}</span>
                  <time>{m.day || "—"}</time>
                </li>
              ))}
            </ol>
            {j.stage === "arrived" && (
              <p>
                {t(
                  "货物已到达，放行和签收请分别核实。",
                  "Arrived. Check release and delivery separately.",
                )}
              </p>
            )}
          </section>
        </div>
        <div className="ct-side">
          <section className="portal-sheet ct-box">
            <h2>{t("单票资料", "Shipment details")}</h2>
            <dl className="ct-facts">
              {facts
                .filter((f) => f[1] !== null && f[1] !== "")
                .map(([key, value]) => (
                  <div key={key}>
                    <dt>{key}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
            </dl>
          </section>
          <Transport j={j} />
          <small>
            {t(
              "单票日期和实际时刻按货代所在时区显示",
              "Shipment dates and actual times use the forwarder’s time zone",
            )}{" "}
            · {grant.zone}
          </small>
        </div>
      </div>
    </section>
  )
}
