// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Check, ClipboardCheck, Undo2 } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { day, money, staff } from "../labels"
import type { Charge } from "../types"
import { Flag, Load } from "../ui"
import { ShipmentField } from "../editor"
import { Amounts, choice } from "./statement"
import { EnquirySummary } from "./enquiry"
import { identify } from "./types"
import { DeltaRows, term, instant } from "./facts"
import { useDesk } from "./view"
import type { TaskSession } from "./useTask"
import type { Proposal, Parameter, Contract, Delta, Draft, Pointer, Facts } from "./types"

const offerings = [
  "shipments.partial_update",
  "shipments.advance",
  "tasks.create",
  "tasks.accept",
  "tasks.complete",
  "tasks.partial_update",
  "quotes.review",
  "quotes.accept",
  "quotes.void",
  "bills.submit",
  "bills.approve",
  "bills.reject",
  "charges.invoice",
  "charges.pay",
  "documents.archive",
  "legs.event",
  "containers.release",
]

function Input({
  field,
  raw,
  change,
  locked,
}: {
  field: Parameter
  raw: unknown
  change: (v: unknown) => void
  locked: boolean
}) {
  const { t } = useLang(),
    { members } = useApp()
  const name = field.key
  const input = {
    value: raw == null ? "" : String(raw),
    disabled: locked,
    required: field.required,
    name,
  }
  if (name === "shipment")
    return (
      <ShipmentField
        value={raw ? Number(raw) : null}
        locked={locked}
        required={field.required}
        update={change}
      />
    )
  const label = term(name)
  return (
    <label>
      {t(...(label[0] === name ? field.title : label))}
      {name === "owner" ? (
        <select {...input} onChange={(e) => change(e.target.value ? Number(e.target.value) : null)}>
          <option value="">{t("待分派", "Unassigned")}</option>
          {members
            .filter((m) => m.active && staff.includes(m.role))
            .map((m) => (
              <option value={m.id} key={m.id}>
                {m.name}
              </option>
            ))}
        </select>
      ) : field.choices ? (
        <select {...input} onChange={(e) => change(e.target.value)}>
          <option value="">{t("选择", "Choose")}</option>
          {field.choices.map((key) => (
            <option key={key} value={key}>
              {choice(t, name, key)}
            </option>
          ))}
        </select>
      ) : ["notes", "note", "reason", "evidence", "resolution", "body"].includes(name) ? (
        <textarea
          {...input}
          rows={name === "body" ? 6 : 2}
          maxLength={Number(field.max_length) || undefined}
          onChange={(e) => change(e.target.value)}
        />
      ) : (
        <input
          {...input}
          type={field.type === "date" ? "date" : field.type === "instant" ? "datetime-local" : "text"}
          inputMode={field.type === "decimal" ? "decimal" : undefined}
          maxLength={Number(field.max_length) || undefined}
          onChange={(e) => change(e.target.value)}
        />
      )}
    </label>
  )
}
function Preview({ uid, task }: { uid: string; task: TaskSession }) {
  const { t, lang } = useLang(),
    { workspace } = useApp()
  const { data, error, retry } = useQuery<Proposal>("actions/" + uid)
  const [cancel, show] = useState(false)
  const [reason, set] = useState("")
  if (!data) return <Load error={error} retry={retry} />
  const priority = (r: Proposal["impact"][number]) => (r.statement ? 2 : r.kind === "rfq-events" ? 0 : 1)
  const impact = [...data.impact].sort((a, b) => priority(b) - priority(a))
  const charges = new Map(
    impact
      .filter((r) => r.kind === "charges" && r.id && r.number && r.statement?.currency)
      .map((r) => [r.id, { charge: r.id, charge_number: r.number, currency: r.statement?.currency }]),
  )
  return (
    <div className="pf-preview">
      <h4>
        <ClipboardCheck size={16} /> {t("本次影响", "Proposed changes")} · {data.impact.length}
      </h4>
      {data.action === "inbox.create" ? (
        <EnquirySummary rows={impact} />
      ) : (
        impact.map((row, index) => {
          const charge = row.changes.charge?.[1] ?? row.changes.charge?.[0]
          const linked = typeof charge === "number" ? charges.get(charge) : undefined
          return (
            <div key={index} className="pf-impact">
              <b>
                {row.effect === "create"
                  ? t("新增", "Create")
                  : row.effect === "delete"
                    ? t("移除", "Remove")
                    : t("更新", "Update")}{" "}
                · {t(...term(row.kind))} {row.number || ""}
              </b>
              <Amounts statement={row.statement} />
              {row.kind === "rfq-events" ? (
                <>
                  <p>{String(row.changes.evidence?.[1] || "")}</p>
                  <details>
                    <summary>{t("核对操作明细", "Review log details")}</summary>
                    <DeltaRows items={row.changes} kind={row.kind} />
                  </details>
                </>
              ) : (
                <DeltaRows items={row.changes} kind={row.kind} statement={row.statement || linked} />
              )}
            </div>
          )
        })
      )}
      <small>
        {t("确认有效期至", "Confirm by")} {instant(data.expires_at, workspace.time_zone, lang)} ·{" "}
        {workspace.time_zone}
      </small>
      <small>
        {t(
          "将重新检查权限、记录版本和审批要求。",
          "Permission, changes and approval rules will be rechecked.",
        )}
      </small>
      {data.sources_changed && (
        <Flag danger>
          {t(
            "预览依据已变化，请撤回后重新核对。",
            "Evidence has changed. Withdraw the preview and review the new facts.",
          )}
        </Flag>
      )}
      {cancel ? (
        <div className="stack">
          <label>
            {t("撤回理由", "Reason to withdraw")}
            <input value={reason} onChange={(e) => set(e.target.value)} maxLength={300} />
          </label>
          <div className="actions">
            <button className="btn" disabled={task.saving} onClick={() => show(false)}>
              {t("返回", "Back")}
            </button>
            <button
              className="btn destructive"
              disabled={task.saving || !reason.trim()}
              onClick={() => void task.decide(data, reason).catch(() => {})}
            >
              {t("确认撤回", "Confirm withdrawal")}
            </button>
          </div>
        </div>
      ) : (
        <div className="actions">
          <button className="btn" disabled={task.saving} onClick={() => show(true)}>
            <Undo2 size={14} />
            {t("撤回", "Withdraw")}
          </button>
          <button
            className="btn primary"
            disabled={task.saving || task.changed || data.status !== "proposed" || data.sources_changed}
            onClick={() => void task.decide(data).catch(() => {})}
          >
            <Check size={15} />
            {t("确认执行", "Confirm action")}
          </button>
        </div>
      )}
    </div>
  )
}

function Form({ task, draft }: { task: TaskSession; draft: Draft }) {
  const { t } = useLang()
  const { data, error, retry } = useQuery<Contract>(
    "actions?action=" + draft.action + (draft.target ? "&target=" + draft.target : ""),
  )
  const source = useQuery<{ values: Facts }>(
    draft.action?.endsWith("partial_update") && draft.target
      ? "semantics/" + draft.action.split(".")[0] + "/" + draft.target
      : null,
  )
  const cash = useQuery<Charge>(
    draft.action === "charges.pay" && draft.target ? "charges/" + draft.target : null,
  )
  if (!data) return <Load error={error} retry={retry} />
  if (draft.action === "charges.pay" && !cash.data) return <Load error={cash.error} retry={cash.retry} />
  const args = draft.arguments || {}
  const expired =
    draft.version != null &&
    (data.current !== draft.version || (!!cash.data && cash.data.version !== draft.version))
  const related = task.thread?.references.find(
    (ref) => ref.kind === (data.kind === "rfqs" ? "inbox" : data.kind) && ref.id === draft.target,
  )
  const identity = related ? identify(related.then, related) : cash.data?.number || "#" + draft.target
  let fields = data.parameters
  if (draft.action === "rfqs.assign") fields = fields.filter((v) => v.key !== "basis")
  const delta: Delta = {}
  const proposal = task.thread?.proposal && !task.changed
  if (draft.action === "shipments.partial_update")
    fields = fields.filter((v) => ["reference", "booking", "hbl", "incoterm", "notes"].includes(v.key))
  if (draft.action === "tasks.create") fields = fields.filter((v) => v.key !== "concept")
  if (draft.action === "tasks.partial_update")
    fields = fields.filter((v) => ["title", "owner", "due_on", "priority", "notes"].includes(v.key))
  if (source.data)
    for (const [key, newValue] of Object.entries(args)) delta[key] = [source.data.values[key], newValue]
  return (
    <>
      <div className="pf-brief">
        <strong>
          {t(...data.title)} {draft.target ? " · " + identity + " v" + draft.version : ""}
        </strong>
        <small>{t(...data.prerequisite)}</small>
        {draft.action === "inbox.create" && (
          <small>
            {t(
              "客户原话在本地处理。确认后在询价工作台认领或按规则分派，尚未向客户发送消息。",
              "The message stays local. Confirmation starts routing or leaves the request for a colleague to claim. No message is sent.",
            )}
          </small>
        )}
        {data.approval === "independent" && (
          <Flag>
            {t("须由另一位有权限的同事审核。", "A different authorized reviewer is required.")}
          </Flag>
        )}
      </div>
      {!proposal && cash.data && (
        <div className="pf-statement" aria-label={t("原费用核对", "Original charge")}>
          <strong>
            {cash.data.direction === "AR" ? t("应收", "Receivable") : t("应付", "Payable")} ·{" "}
            {cash.data.party}
          </strong>
          <span>
            {[cash.data.shipment_number, cash.data.item, cash.data.invoice].filter(Boolean).join(" · ")}
          </span>
          <dl>
            <div>
              <dt>{t("当前未结", "Open amount")}</dt>
              <dd>
                {cash.data.currency} {money(cash.data.outstanding, cash.data.currency)}
              </dd>
            </div>
          </dl>
          <small>
            {t(
              "仅登记已发生的收付款，不会发起银行转账。",
              "Record a completed movement only. No bank transfer will be made.",
            )}
          </small>
        </div>
      )}
      {expired && (
        <Flag danger>
          {t(
            "原记录已改变，请核实后重新准备。",
            "The record has changed. Review it before preparing again.",
          )}
        </Flag>
      )}
      <form
        className="pf-action"
        onSubmit={(e) => {
          e.preventDefault()
          if (!proposal) void task.preview().catch(() => {})
        }}
      >
        {fields.map((f) => (
          <Input
            field={f}
            key={f.key}
            raw={args[f.key]}
            locked={
              !!proposal ||
              task.thread?.state === "done" ||
              (draft.action === "rfqs.assign" && f.key === "owner")
            }
            change={(v) => task.amend({ arguments: { ...args, [f.key]: v } })}
          />
        ))}
        <label>
          {t("业务原因", "Business reason")}
          <input
            value={draft.purpose || ""}
            disabled={!!proposal}
            placeholder={t("说明本次变更的依据", "Reason for this change")}
            maxLength={600}
            onChange={(e) => task.amend({ purpose: e.target.value })}
          />
        </label>
        {Object.keys(delta).length > 0 && !proposal && <DeltaRows items={delta} kind={data.kind} />}
        {!proposal && (
          <div className="actions">
            <button
              className="btn"
              type="button"
              disabled={task.saving}
              onClick={() => task.edit({ draft: { question: draft.question, note: draft.note } })}
            >
              {t("移除草稿", "Discard draft")}
            </button>
            <button className="btn primary" type="submit" disabled={expired || task.saving}>
              {t("预览影响", "Preview impact")}
            </button>
          </div>
        )}
      </form>
      {proposal && task.thread?.proposal && (
        <Preview key={task.thread.proposal} uid={task.thread.proposal} task={task} />
      )}
    </>
  )
}
function Start({ task, record }: { task: TaskSession; record?: Pointer }) {
  const { t } = useLang(),
    { api, workspace, members, user } = useApp()
  const allowed = staff.includes(workspace.role)
  const { data } = useQuery<Contract[]>(allowed ? "actions?kind=" + (record?.kind || "tasks") : null)
  const tasks = useQuery<Contract[]>(
    allowed && record?.kind === "shipments" ? "actions?kind=tasks" : null,
  )
  const choices = [
    ...(data || []),
    ...(tasks.data || []).filter((c) => c.code === "tasks.create"),
  ].filter((c) => offerings.includes(c.code) && (!c.target || record))
  const [busy, set] = useState(false)
  async function begin(code: string) {
    const item = choices.find((v) => v.code === code)
    if (!item) return
    const target = item.target ? record?.id : undefined
    set(true)
    try {
      const form = await api<Contract>("actions?action=" + code + (target ? "&target=" + target : ""))
      const initial =
        code === "tasks.create"
          ? {
              shipment: record?.kind === "shipments" ? record.id : undefined,
              priority: "normal",
              owner: members.find((r) => r.user === user.id)?.id,
              due_on: day(),
            }
          : {}
      await task.save({
        draft: {
          ...task.current.draft,
          action: code,
          target,
          version: form.current,
          arguments: initial,
        },
      })
    } catch (e) {
      task.fail((e as Error).message)
    } finally {
      set(false)
    }
  }
  if (!choices.length) return null
  return (
    <label>
      {t("准备业务操作", "Prepare an action")}
      <select value="" disabled={busy || task.saving} onChange={(e) => void begin(e.target.value)}>
        <option value="">{t("选择操作，先核对影响", "Select an action to preview")}</option>
        {choices.map((c) => (
          <option key={c.code} value={c.code}>
            {t(...c.title)}
          </option>
        ))}
      </select>
    </label>
  )
}
export function Action({ task }: { task: TaskSession }) {
  const { view } = useDesk()
  const draft = task.current.draft
  const selected = view.selected?.length === 1 ? view.selected[0] : undefined
  if (task.thread?.state === "done") return null
  return draft?.action ? <Form task={task} draft={draft} /> : <Start task={task} record={selected} />
}
