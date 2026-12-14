// SPDX-FileCopyrightText: 2026 yangbobo2021
import { type ReactNode } from "react"
import { JobReference } from "./prior"
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { money, timestamp } from "../labels"
import { directions, modes, categories } from "../movement"
import { DetailList, Modal, Lane, Status } from "../ui"
import {
  lineTag,
  position,
  side,
  type Batch,
  type Line,
  type Job,
  type Balance,
  type JobLink,
  type FeeLink,
} from "./model"

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="ob-group">
      <h3>{title}</h3>
      {children}
    </section>
  )
}

function JobFacts({ job: j, link }: { job: Job; link?: JobLink }) {
  const { t } = useLang()
  const master = j.master || j.existing
  return (
    <>
      <div className="section-header ob-wrap">
        <h2>
          <Lane from={j.origin} to={j.destination} /> · {t(...modes[j.mode])} ·{" "}
          {t(...directions[j.direction])}
        </h2>
        <Status value={j.stage} stage text={position(j, t)} />
      </div>
      <DetailList
        items={[
          [t("客户", "Customer"), j.party + " · " + j.party_number],
          [t("原建单日", "Opened"), j.opened_on],
          [t("订舱或预报号", "Booking / pre-alert"), j.booking || "—"],
          [t("分单号", "House"), j.direct ? t("直单", "Direct") : j.hbl || "—"],
          [t("发货人", "Shipper"), j.shipper || "—"],
          [t("收货人", "Consignee"), j.consignee || "—"],
          [t("客户参考", "Customer reference"), j.reference || "—"],
          [t("备妥日", "Ready"), j.ready_on || "—"],
          [t("货物", "Cargo"), t(...categories[j.category]) + " · " + (j.goods || "—")],
          [t("装载单元", "Equipment"), j.quantity + " × " + j.equipment],
          [
            t("件数 · 毛重 · 体积", "Pieces · Gross · Volume"),
            (j.packages ?? "—") + " · " + (j.weight ?? "—") + " kg · " + (j.volume ?? "—") + " m³",
          ],
          [t("贸易术语", "Incoterm"), j.incoterm || "—"],
          [t("接手人", "Assigned to"), j.assignee || t("未分派", "Unassigned")],
          [
            t("交接待办", "Follow-up"),
            j.followup ? (
              <>
                {j.followup}
                <br />
                {j.due_on}{" "}
                {link?.followup && (
                  <Link className="link" to={"/tasks/" + link.followup}>
                    {link.task}
                    {link.completed && " ✓"}
                  </Link>
                )}
              </>
            ) : (
              "—"
            ),
          ],
        ]}
      />
      {j.notes && <p className="ob-wrap">{j.notes}</p>}
      {master && (
        <Group
          title={
            j.master
              ? t("新主单", "New master") + " · " + lineTag(master.row!, t)
              : t("已有集运", "Existing consolidation")
          }
        >
          <DetailList
            items={[
              [
                t("主单记录", "Master file"),
                link?.master ? (
                  <Link className="link" to={"/consols/" + link.master}>
                    {master.master || master.number} → {link.master_number}
                  </Link>
                ) : (
                  master.master || master.number
                ),
              ],
              [t("主单号", "Master number"), master.mbl || "—"],
              [t("承运人", "Carrier"), master.carrier],
              [t("运输工具及班次", "Conveyance and service"), master.vessel + " · " + master.voyage],
              [t("预计启运及到达", "ETD and ETA"), master.etd + " → " + master.eta],
              [t("截关日", "Cut-off"), master.cutoff || "—"],
            ]}
          />
          {master.notes && <p className="ob-wrap">{master.notes}</p>}
        </Group>
      )}
      {!!j.events.length && (
        <Group title={t("已核实节点", "Reported milestones")}>
          <ol className="ob-timeline">
            {j.events.map((event) => (
              <li key={event.row}>
                <div>
                  <b>{position(j, t, event.stage)}</b>
                  <small>
                    {lineTag(event.row, t)} · {event.occurred_on}
                  </small>
                </div>
                <span>{event.evidence}</span>
              </li>
            ))}
          </ol>
        </Group>
      )}
      {!!j.legs.length && (
        <Group title={t("分段与实际交接", "Legs and handovers")}>
          {j.legs.map((r) => (
            <article key={r.row} className="ob-part">
              <h4>
                {r.sequence} · {t(...modes[r.mode])} · {r.origin} → {r.destination}
              </h4>
              <span>
                {r.carrier} · {r.service} {r.reference}
              </span>
              <small>
                {lineTag(r.row, t)} · {t("计划", "Planned")} {r.depart_at} → {r.arrive_at}
              </small>
              {r.departed_at && (
                <p>
                  {t("实际启运", "Departed")} · {r.departed_at} · {r.dispatch_evidence}
                </p>
              )}
              {r.arrived_at && (
                <p>
                  {t("实际到达", "Arrived")} · {r.arrived_at} · {r.arrival_evidence}
                </p>
              )}
            </article>
          ))}
        </Group>
      )}
      {!!j.boxes.length && (
        <Group title={t("货柜及封志", "Containers and seals")}>
          <div className="ob-units">
            {j.boxes.map((b) => (
              <span key={b.row}>
                <small>{lineTag(b.row, t)}</small> {b.code} · {b.seal || "—"}
              </span>
            ))}
          </div>
        </Group>
      )}
      {!!j.cargo.length && (
        <Group title={t("货物明细", "Cargo lines")}>
          {j.cargo.map((r) => (
            <article key={r.row} className="ob-part">
              <h4>
                {lineTag(r.row, t)} · {r.goods} · {t(...categories[r.category])}
              </h4>
              <span>
                {r.packages} × {r.package_type} · {r.weight} kg · {r.volume} m³ · {r.country}
              </span>
              <div className="ob-units">
                {[
                  [t("净重 kg", "Net kg"), r.net],
                  [t("唛头", "Marks"), r.marks],
                  [t("单元", "Unit"), r.planned_unit],
                  ["SKU", r.sku],
                  [t("归类", "Classification"), r.hs_code],
                  [t("批次", "Lot"), r.lot],
                  [t("序列号", "Serial"), r.serial],
                  [t("货值", "Value"), r.currency && r.currency + " " + money(r.value!, r.currency)],
                  [t("温度范围 °C", "Temperature °C"), r.temp_min && r.temp_min + " – " + r.temp_max],
                  [t("专项凭据", "Review reference"), r.clearance_ref],
                ].map(([key, value]) =>
                  value ? (
                    <span key={key}>
                      <small>{key}</small> {value}
                    </span>
                  ) : null,
                )}
              </div>
              {r.notes && <p>{r.notes}</p>}
            </article>
          ))}
        </Group>
      )}
    </>
  )
}

function BalanceFacts({ line: r, link, batch }: { line: Balance; link?: FeeLink; batch?: Batch }) {
  const { t } = useLang()
  const cash = (v: string) => r.currency + " " + money(v, r.currency)
  return (
    <>
      <div className="section-header ob-wrap">
        <h2>
          {r.invoice} · {side(r.direction, t)}
        </h2>
        <strong>{cash(r.balance)}</strong>
      </div>
      <DetailList
        items={[
          [t("往来方", "Counterparty"), r.party + " · " + r.party_number],
          [t("项目", "Item"), r.item],
          [t("原开立日", "Original issue"), r.issued_on],
          [t("原到期日", "Original due"), r.due_on],
          [t("原单金额", "Original amount"), cash(r.original)],
          [t("已结金额", "Settled"), cash(r.settled)],
          [t("已抵减金额", "Credits"), cash(r.credits)],
          [t("转入余额", "Carried in"), cash(r.balance)],
          [
            t("原业务编号", "Original job"),
            link?.prior_job ? <JobReference match={link.prior_job} /> : r.job_reference || "—",
          ],
          [t("当前未结", "Currently open"), link?.remaining ? cash(link.remaining) : "—"],
        ]}
      />
      {batch?.adjustments
        ?.filter((a) => a.row === r.row)
        .map((a) => (
          <Group key={a.id} title={a.number + " · " + a.effective_on}>
            <p>
              {a.preparer} · {a.reason}
            </p>
            {a.decided_at && (
              <p>
                {a.reviewer} · {timestamp(a.decided_at)} · {a.comment}
              </p>
            )}
          </Group>
        ))}
    </>
  )
}

export function SourceRow({ line: r, batch, close }: { line: Line; batch?: Batch; close: () => void }) {
  const { t } = useLang()
  const link = batch?.links[r.row]
  return (
    <Modal title={lineTag(r.row, t) + " · " + r.external} close={close} size="large">
      <div className="modal-body ob-facts">
        {"invoice" in r ? (
          <BalanceFacts line={r} link={link && "line" in link ? link : undefined} batch={batch} />
        ) : (
          <JobFacts job={r} link={link && "shipment" in link ? link : undefined} />
        )}
      </div>
      <footer className="form-footer">
        <div className="actions">
          {link?.number && (
            <Link
              className="btn"
              to={"shipment" in link ? "/shipments/" + link.shipment : "/charges/" + link.charge}
            >
              {link.number} →
            </Link>
          )}
          <button className="btn primary" type="button" onClick={close}>
            {t("返回明细", "Back to lines")}
          </button>
        </div>
      </footer>
    </Modal>
  )
}
