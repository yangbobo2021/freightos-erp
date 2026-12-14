// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, Stamp } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang } from "./api"
import { day, stages, terminalStage, type T } from "./labels"
import { Card } from "./panels"
import type { Job } from "./types"
import type { Phrase } from "./work/types"

export type BrokerCase = {
  id: number
  number: string
  country: string
  office: string
  broker: string
  side: Phrase
  gate: string
  state: string
  status: Phrase
  due: string
  reference: string
  pending: number | null
  valid: boolean
  required: boolean
}
const route = (c: BrokerCase) => "/work/broker-cases/" + c.id

export function brokerNext(t: T, job: Job, next: string) {
  const current = job.broker_cases.filter((c) => c.required)
  const due = current.find((c) => !c.valid)
  if (due) {
    if (due.state === "hold") return { title: t("核实报关暂停", "Review customs hold"), to: route(due) }
    if (due.pending)
      return { title: t("核对报关交单", "Review broker pack"), to: "/work/dossiers/" + due.pending }
    return { title: t("核对报关放行", "Check customs clearance"), to: route(due) }
  }
  const ready = current.find((c) => c.gate === next && c.valid)
  if (ready && ["cleared", "released"].includes(next))
    return { title: t("凭回执登记放行", "Post verified clearance"), to: route(ready) }
}

export function Brokerage({ job, canEdit }: { job: Job; canEdit: boolean }) {
  const { t } = useLang()
  const create = canEdit && job.stage !== "delivered" && !terminalStage(job.stage)
  if (!job.broker_cases.length && !create) return null
  return (
    <Card
      title={
        <>
          <Stamp size={18} />
          {t("报关协同", "Customs coordination")}
        </>
      }
      actions={
        <Link className="btn" to={"/work/broker-cases?shipment=" + job.id}>
          {create ? t("委托报关行", "Appoint broker") : t("查看全部委托", "View appointments")}
          <ArrowUpRight size={14} />
        </Link>
      }
    >
      {!job.broker_cases.length ? (
        <p className="hint">
          {t(
            "需要代理办理时，可分别指定起运地和目的地报关行，跟踪交单、补件与放行回执。",
            "Appoint an origin or destination broker and track documents, corrections and clearance evidence.",
          )}
        </p>
      ) : (
        <div className="carriage-list">
          {job.broker_cases.map((c) => (
            <Link
              key={c.id}
              to={route(c)}
              data-state={
                c.valid
                  ? "done"
                  : c.state === "hold" || c.state === "released" || c.state === "change"
                    ? "hold"
                    : c.state
              }
            >
              <div>
                <b>{t(...c.side)}</b>
                <small>{c.number}</small>
              </div>
              <div>
                {c.broker}
                <small>
                  {c.country} · {c.office}
                </small>
              </div>
              <div>
                <strong>
                  {!c.valid && c.state === "released"
                    ? t("资料已变更", "Evidence changed")
                    : t(...c.status)}
                </strong>
                <small>
                  {c.reference ||
                    (c.pending ? t("待交单", "Open pack") : t("待受理", "Awaiting receipt"))}
                </small>
              </div>
              <div>
                {c.due}
                <small>
                  {!c.valid && c.pending && c.due < day()
                    ? t("交单逾期", "Overdue")
                    : t("节点", "Gate") + " · " + t(...stages[c.gate])}
                </small>
              </div>
              <ArrowUpRight size={15} />
            </Link>
          ))}
        </div>
      )}
    </Card>
  )
}
