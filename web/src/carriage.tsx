// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowUpRight, PackageCheck } from "lucide-react"
import { useLang } from "./api"
import { timestamp, terminalStage, type T } from "./labels"
import { Card } from "./panels"
import type { Job } from "./types"
import type { Phrase } from "./work/types"

export type Delegation = {
  id: number
  number: string
  purpose: "first" | "leg" | "main" | "last"
  kind: Phrase
  sequence: number
  leg: number | null
  carrier: string
  tracking: string
  status: Phrase
  state: string
  due: string
  packages: number
  received: number
}

export type DeliveryVariance = {
  number: string
  link: string
  status: Phrase
  state: string
  booked: number
  amend: boolean
  maximum: number
  released: number | null
}

const route = (order: Delegation) => "/work/carrier-orders/" + order.id

export function carrierNext(t: T, job: Job, next: string) {
  const scope = job.delivery_variance
  if (
    next === "delivered" &&
    scope &&
    (!scope.released || !job.carrier_orders.some((r) => r.purpose === "last"))
  )
    return {
      title: scope.released
        ? t("登记实收", "Record signed delivery")
        : t("核实交付件数", "Check delivery quantity"),
      to: scope.link,
    }
  const outstanding = job.carrier_orders.filter((r) => r.state !== "done")
  const segment = job.legs.find((l) => !l.void_reason && !l.arrived_at)
  const pending = outstanding.find((r) => {
    if (next === "booked") return r.purpose === "main" && !job.consol
    if (next === "loaded" || next === "departed")
      return r.purpose === "first" || (next === "departed" && (r.purpose === "main" || r.sequence === 1))
    if (next === "arrived") return r.purpose === "main" || r.leg === segment?.id
    if (next === "delivered") return r.purpose === "last"
    return false
  })
  if (pending && pending.purpose === "last" && scope?.amend)
    return { title: t("更正交付范围", "Amend delivery order"), to: route(pending) }
  if (pending)
    return {
      title:
        pending.state === "hold"
          ? t("核实承运异常", "Resolve carrier issue")
          : t("核对承运交接", "Review handover"),
      to: route(pending),
    }
  if (next === "arrived" && segment)
    return { title: t("处理分段交接", "Review route leg"), to: "/shipments/" + job.id + "?tab=legs" }
}

export function Carriage({ job, canEdit }: { job: Job; canEdit: boolean }) {
  const { t } = useLang()
  const orders = job.carrier_orders
  const scope = job.delivery_variance
  const create =
    canEdit && job.stage !== "delivered" && !terminalStage(job.stage) && scope?.maximum !== 0
  const held = (order: Delegation) =>
    order.purpose === "last" && scope && (!scope.released || scope.amend)
  if (!orders.length && !create && !scope) return null
  return (
    <Card
      title={
        <>
          <PackageCheck size={18} />
          {t("外包运输", "External transport")}
        </>
      }
      actions={
        <Link className="btn" to={"/work/carrier-orders?shipment=" + job.id}>
          {create ? t("安排提送与承运", "Arrange transport") : t("全部委托", "All orders")}
          <ArrowUpRight size={14} />
        </Link>
      }
    >
      {scope && (
        <div className="carriage-list">
          <Link
            to={scope.link}
            data-state={scope.released || scope.state === "undelivered" ? "done" : "hold"}
          >
            <div>
              <b>{t("短少交付", "Short delivery")}</b>
              <small>{scope.number}</small>
            </div>
            <div>
              {scope.booked}
              <small>{t("原委托件数", "Booked pieces")}</small>
            </div>
            <div>
              {scope.released ?? scope.maximum}
              <small>
                {scope.released ? t("核准交付件数", "Approved pieces") : t("可交上限", "Maximum pieces")}
              </small>
            </div>
            <strong>{t(...scope.status)}</strong>
            <ArrowUpRight size={16} />
          </Link>
        </div>
      )}
      {!orders.length ? (
        scope ? null : (
          <p className="hint">
            {t(
              "可委托取货、派送、干线直运或已有的运输段。承运人回执与签收凭据将关联到本票。",
              "Arrange collection, delivery, direct carriage or a planned leg. Track confirmations and receipts here.",
            )}
          </p>
        )
      ) : (
        <div className="carriage-list">
          {orders.map((o) => (
            <Link to={route(o)} key={o.id} data-state={held(o) ? "hold" : o.state}>
              <div>
                <b>
                  {t(...o.kind)} {o.leg && o.sequence}
                </b>
                <small>{o.number}</small>
              </div>
              <div>
                <span>{o.carrier}</span>
                <small>{o.tracking}</small>
              </div>
              <div>
                <span>{timestamp(o.due)}</span>
                <small>
                  {o.state === "done"
                    ? t("实际签收", "Signed")
                    : ["moving", "hold"].includes(o.state)
                      ? t("预计交付", "Delivery ETA")
                      : t("取货截止", "Collect by")}
                </small>
              </div>
              <div>
                {held(o) ? (
                  <>
                    <strong>
                      {scope?.amend ? t("待更正委托", "Amend order") : t("待核件数", "Check pieces")}
                    </strong>
                    <small>
                      {t("已收", "Received")} {o.received} · {t("原委托暂停", "Order held")}
                    </small>
                  </>
                ) : (
                  <>
                    <strong>{t(...o.status)}</strong>
                    <small>
                      {t("已收", "Received")} {o.received} / {o.packages}
                    </small>
                  </>
                )}
              </div>
              <ArrowUpRight size={16} />
            </Link>
          ))}
        </div>
      )}
    </Card>
  )
}
