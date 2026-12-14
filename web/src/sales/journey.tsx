// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { ReactNode } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, Route } from "lucide-react"
import { useLang } from "../api"
import { nameOf, stageName, type Vocabulary } from "../movement"
import { Card } from "../panels"
import { Status } from "../ui"
import { decisionName } from "./communication"
import type { Mail, ShipmentCommitment } from "../types"

const progress: Vocabulary = {
  risk: ["计划晚于要求", "Planned late"],
  pending: ["待确认班期", "Awaiting schedule"],
  on_track: ["计划可满足", "Within target"],
  late: ["实际迟到", "Arrived late"],
  met: ["按要求到达", "Arrived on time"],
  unverified: ["已过期，待核实到达", "Overdue, verify arrival"],
  cancelled: ["已取消", "Cancelled"],
}

export function Commitment({
  info,
  job = false,
  children,
}: {
  info: ShipmentCommitment
  job?: boolean
  children?: ReactNode
}) {
  const { t } = useLang()
  if (job && !info.estimated && !info.requested && !info.enquiry) return null
  const alert = ["risk", "late", "unverified"].includes(info.result)
  return (
    <div className={"client-commitment" + (alert ? " behind" : "")}>
      <div>
        {job ? (
          <>
            <b>{t("到达要求", "Arrival target")}</b>
            {children}
            {info.enquiry && (
              <Link className="link" to={"/inbox/" + info.enquiry}>
                {t("查看来源委托", "Enquiry")} ↗
              </Link>
            )}
          </>
        ) : (
          <>
            <Link className="link" to={"/shipments/" + info.id}>
              {info.number} <ArrowRight size={15} />
            </Link>
            <Status value={info.stage} stage text={stageName(t, info.stage, info)} />
          </>
        )}
        {info.result && (
          <strong>
            {info.result === "pending" && info.basis === "air_review"
              ? t("班期变更待核", "Review flight change")
              : info.result === "pending" && info.basis === "air_pending"
                ? t("等待全量确认", "Waiting for all space")
                : nameOf(t, progress, info.result)}
            {info.delta != null && info.delta > 0 && " +" + info.delta + t(" 天", " d")}
          </strong>
        )}
      </div>
      <dl>
        {info.requested && (
          <div>
            <dt>{t("客户要求", "Requested")}</dt>
            <dd>{info.requested}</dd>
          </div>
        )}
        {info.estimated && (
          <div>
            <dt>{t("报价估计", "Estimate")}</dt>
            <dd>{info.estimated}</dd>
          </div>
        )}
        {info.planned && (
          <div>
            <dt>
              {info.basis === "air_confirmed"
                ? t("最后一批预计到达", "Last batch ETA")
                : t("当前计划", "Schedule")}
            </dt>
            <dd>{info.planned}</dd>
          </div>
        )}
        {info.arrived && (
          <div>
            <dt>{t("实际到达", "Arrived")}</dt>
            <dd>{info.arrived}</dd>
          </div>
        )}
        {info.delivered && (
          <div>
            <dt>{t("签收", "Delivered")}</dt>
            <dd>{info.delivered}</dd>
          </div>
        )}
      </dl>
    </div>
  )
}

export function Journey({ row }: { row: Mail }) {
  const { t } = useLang()
  const { shipment, quotes } = row.progress
  if (!shipment && !quotes.length) return null
  return (
    <Card
      title={
        <>
          <Route size={17} />
          {t("业务进展", "Progress")}
        </>
      }
    >
      <div className="enquiry-progress">
        {shipment && <Commitment info={shipment} />}
        {quotes.map((q) => (
          <Link key={q.id} to={"/quotes/" + q.id}>
            <span>
              <b>
                {q.number} · v{q.version}
              </b>
              <small>
                {q.carrier} · {t("有效至", "Valid through")} {q.valid_until}
              </small>
            </span>
            <span>
              <Status value={q.state} />
              {q.decision && <small>{decisionName(t, q.decision)}</small>}
            </span>
          </Link>
        ))}
      </div>
    </Card>
  )
}
