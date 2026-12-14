// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import {
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  History,
  ListChecks,
  RotateCw,
  TriangleAlert,
} from "lucide-react"
import { Link, useNavigate } from "react-router-dom"
import { useApp, useLang, useQuery } from "../api"
import { fields } from "../labels"
import type { Brief } from "../decisions"
import { fieldLabel, nameOf, type Vocabulary } from "../movement"
import { FormFooter, Load, Modal, useSubmit } from "../ui"
import { PrepareNotice } from "../notices"
import "./impact.css"

type Target = { number: string; to: string }
type Phrase = [string, string]
type Difference = {
  kind: string
  ref: string
  to: string
  before: Phrase | null
  after: Phrase | null
  alert: boolean
  changed: boolean
}
type Impact = {
  status: "inactive" | "current" | "invalid" | "expired" | "following"
  operation: "refresh" | "continue" | null
  version: number
  open_actions: number
  shipment: number | null
  target: Target | null
  token: string | null
  rows: Difference[]
  duties: (Target & { id: number; title: string; owner: string; due: string; priority: string })[]
  impacts: { purpose: string; to: string; records: { to: string; ref: string }[]; total: number }[]
}
const kinds: Vocabulary = {
  cost: ["费用依据", "Charge evidence"],
  margin: ["预计毛利", "Projected profit"],
  charge: ["客户应收", "AR charge"],
  billstate: ["账单及余额", "Bill and balance"],
  gateway: ["同方未结", "Party balance"],
  gateway_change: ["分润调整待复核", "Pending hub change"],
  line: ["未核销", "Open charge"],
  order: ["付款申请", "Payment request"],
  advance: ["预款余额", "Advance balance"],
  reported: ["待核客户报付", "Payment advice"],
  statement: ["对账单", "Statement"],
  account: ["整户未结 / 可催", "Open / collectible"],
  promise: ["兑现 / 承诺", "Paid / promised"],
  job: ["单票节点", "Shipment"],
  deadline: ["要求到达", "Required arrival"],
  target: ["到达与承诺", "Arrival vs commitment"],
  master: ["主单班期", "Master schedule"],
  container: ["集装箱", "Equipment"],
  document: ["单证", "Document"],
  leg: ["运输段", "Leg"],
  air: ["航空运单", "Air waybill"],
  flight: ["航段配载", "Flight allocation"],
  booking: ["海运订舱", "Ocean booking"],
  unit: ["装载单元", "Load unit"],
  bill: ["提单", "Bill of lading"],
  claim: ["点收差异", "Tally discrepancy"],
  delivery: ["交付件数", "Delivery quantity"],
  carrier: ["承运交接", "Carrier handover"],
  broker: ["放行依据", "Release evidence"],
  notice: ["业务通知", "Notice"],
  service: ["服务工单", "Service request"],
  submission: ["客户交件", "Customer file"],
  source: ["原委托", "Enquiry"],
  field: ["委托资料", "Enquiry data"],
  history_scope: ["相似委托", "Comparable history"],
  history_field: ["历史依据", "Field history"],
  client: ["客户", "Customer"],
  objective: ["选择依据", "Objective"],
  price: ["运价 · 成本 / 售价", "Rate · Buy / sell"],
  date: ["业务日期", "Business date"],
}
const guidance: Vocabulary = {
  margin: ["核对计费依据与当前毛利", "Check billing evidence and projected profit"],
  service: ["核对客户请求和已有分工", "Check customer requests and current assignments"],
  timing: ["复核承运安排与客户交期", "Compare the schedule with the requested arrival"],
  documents: ["核对单证与放行依据是否仍有效", "Confirm documents and release evidence are current"],
  handover: ["核实下一次交接条件", "Check conditions for the next handover"],
  notify: ["检查是否需要更新客户或代理通知", "Review whether the client or agent needs an update"],
}

export function useImpact(row: Brief, can: boolean) {
  return useQuery<Impact>(
    can && ["review", "done"].includes(row.state) ? "briefs/" + row.id + "/changes" : null,
  )
}

function Continue({ row, data, close }: { row: Brief; data: Impact; close: () => void }) {
  const { api, notice, refresh } = useApp()
  const { t } = useLang()
  const go = useNavigate()
  const after = data.operation === "continue"
  const submit = useSubmit(async (form, key) => {
    const result = await api<{ id: number }>("briefs/" + row.id + "/follow", {
      version: row.version,
      key,
      data: { token: data.token, reason: form.get("reason") },
    })
    close()
    refresh()
    notice(t("已生成待确认的新方案", "A new plan is ready for review"))
    go("/studio/" + result.id)
  })
  const title = after ? t("准备后续方案", "Prepare next plan") : t("按最新依据重算", "Recalculate")
  return (
    <Modal close={close} title={title} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <strong>
            {row.number} · {data.target?.number || row.title}
          </strong>
          <p>
            {after
              ? t(
                  "保留已执行行动，按当前资料建立待确认的后续方案。",
                  "The original result stays on file. Prepare a new plan using current evidence.",
                )
              : t(
                  "原方案将保留为历史版本，新的建议仍需你确认。",
                  "The original will remain in history. The new proposal needs confirmation.",
                )}
          </p>
          <p className="hint">
            {t(
              "本次不会新增报价、分派任务或发送通知。",
              "No quotes, assignments or messages will be issued.",
            )}
          </p>
          <label>
            {t("核对依据", "Verification note")}
            <textarea name="reason" required rows={3} maxLength={600} />
          </label>
        </div>
        <FormFooter close={close} busy={submit.busy} error={submit.error} submit={title} />
      </form>
    </Modal>
  )
}

function Delta({ d, mode }: { d: Difference; mode: string }) {
  const { t } = useLang()
  const title = nameOf(t, kinds, d.kind)
  const ref =
    d.kind === "field" || d.kind === "history_field"
      ? fieldLabel(t, mode, d.ref) || (fields[d.ref] ? t(...fields[d.ref]) : d.ref)
      : d.ref
  const heading = (
    <>
      {title} {ref}
    </>
  )
  return (
    <div className={"change-fact" + (d.alert ? " warning" : "")}>
      {d.to ? (
        <Link className="link" to={d.to}>
          {heading}
          <ArrowUpRight size={13} />
        </Link>
      ) : (
        <b>{heading}</b>
      )}
      <div>
        {d.changed && d.before && (
          <>
            <s>{t(...d.before)}</s>
            <ArrowRight size={14} />
          </>
        )}
        {d.after ? <span>{t(...d.after)}</span> : <span>{t("不再适用", "No longer applicable")}</span>}
        {d.changed && d.before && d.after && d.before[0] === d.after[0] && (
          <small>{t("关联凭据已更新", "Underlying evidence changed")}</small>
        )}
      </div>
    </div>
  )
}

export function ChangeCheck({ row, check }: { row: Brief; check: ReturnType<typeof useImpact> }) {
  const { t } = useLang()
  const { refresh, ask } = useApp()
  const [confirm, show] = useState(false)
  const data = check.data
  if (!data) return check.error ? <Load {...check} /> : null
  if (data.version !== row.version)
    return (
      <button className="btn" onClick={refresh}>
        <RotateCw size={14} />
        {t("方案已有更新，重新读取", "Reload the updated plan")}
      </button>
    )
  if (data.status === "inactive") return null
  const stale = data.status === "expired" || data.status === "invalid"
  const warn = stale || data.rows.some((v) => v.alert)
  const changes = data.rows.filter((v) => v.changed).length
  const next = data.operation === "continue"
  const heading =
    data.status === "invalid"
      ? t("请核对原始资料", "Review original evidence")
      : stale
        ? t("原方案已失效", "This proposal is out of date")
        : data.status === "following"
          ? t("后续进展", "Since confirmation")
          : t("依据已核验", "Evidence current")
  const details = data.rows.length + data.duties.length > 0
  const closed = !data.operation && row.replacement_id
  return (
    <section
      className={"change-check" + (warn ? " warn" : "")}
      aria-label={t("变更核验", "Evidence check")}
    >
      <div className="change-head">
        <strong>
          {warn ? (
            <TriangleAlert size={16} />
          ) : next ? (
            <History size={16} />
          ) : (
            <CheckCircle2 size={16} />
          )}
          {heading}
        </strong>
        {data.target && (
          <Link className="link" to={data.target.to}>
            {data.target.number}
            <ArrowUpRight size={13} />
          </Link>
        )}
        <button className="plain" disabled={check.loading} onClick={check.retry}>
          <RotateCw size={14} />
          {t("重新核验", "Recheck")}
        </button>
      </div>
      {stale && !data.operation && (
        <p>
          {row.assignment.current
            ? t(
                "请先退回或收回移交，再核对变化并修订方案。",
                "Return or recall this assignment before revising the plan.",
              )
            : t(
                "请重新核对来源和人工修订值，原建议不能直接执行。",
                "Review the source and manual corrections. This proposal cannot be applied.",
              )}
        </p>
      )}
      {details && (
        <details key={data.status} open={warn && !closed}>
          <summary>
            {t("查看变化和待办", "Review changes and duties")}
            <span>
              {changes} {t("处变化", "changes")} · {data.duties.length} {t("项已有待办", "open duties")}
            </span>
          </summary>
          <div className="change-content">
            {data.rows.map((r, i) => (
              <Delta key={i} d={r} mode={row.brief.facts?.mode || ""} />
            ))}
            {data.impacts.map((e) => (
              <div className="change-impact" key={e.purpose}>
                <Link to={e.to}>
                  <ListChecks size={16} />
                  {nameOf(t, guidance, e.purpose)}
                  <ArrowUpRight size={13} />
                </Link>
                {e.records.map((r, i) => (
                  <Link className="link" key={i} to={r.to}>
                    {r.ref}
                  </Link>
                ))}
                {e.total > e.records.length && <small>+{e.total - e.records.length}</small>}
                {e.purpose === "service" && data.shipment && (
                  <button
                    type="button"
                    className="link"
                    onClick={() =>
                      ask({
                        shipment: data.shipment!,
                        number: data.target?.number,
                        question: t("客户工单和补件等谁跟进？", "Who is handling customer requests?"),
                        runLocally: true,
                      })
                    }
                  >
                    {t("查看下一步", "Check next steps")}
                  </button>
                )}
                {e.purpose === "notify" && data.shipment && <PrepareNotice id={data.shipment} />}
              </div>
            ))}
            {data.duties.map((r) => (
              <Link className="change-duty" to={r.to} key={r.id}>
                <span>
                  {r.number} · {r.title}
                </span>
                <span>
                  {r.owner || t("待分派", "Unassigned")} · {r.due}
                  <ArrowUpRight size={13} />
                </span>
              </Link>
            ))}
          </div>
        </details>
      )}
      {data.operation && (
        <div className="change-footer">
          <span>
            {next
              ? t("原执行结果将保留", "Original result retained")
              : t("重算后仍需确认", "Review required after recalculation")}
          </span>
          <button className="btn" onClick={() => show(true)} disabled={check.loading}>
            {next ? t("准备后续方案", "Prepare next plan") : t("按最新依据重算", "Recalculate")}
            <ArrowRight size={14} />
          </button>
        </div>
      )}
      {confirm && data.operation && <Continue row={row} data={data} close={() => show(false)} />}
    </section>
  )
}
