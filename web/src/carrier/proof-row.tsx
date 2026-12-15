// SPDX-FileCopyrightText: 2026 yangbobo2021
import { providerTitle } from "../companion/model"
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowUpRight, Sparkles, ScanLine } from "lucide-react"
import { useLang, useApp } from "../api"
import { type T } from "../labels"
import { Flag, Modal, Spinner, useSubmit } from "../ui"
import { path, type Detail } from "./types"
import { Citation } from "./source"
import { clock, issue } from "./text"
import type { Row, Picked, Fact, Editable, Marks, Values, Handover, Suggestion } from "./proof-types"

export const fields = (t: T): Record<Fact, string> => ({
  order: t("承运委托号", "Carrier order"),
  tracking: t("跟踪号", "Tracking"),
  shipment: t("单票号", "Job no."),
  receipt: t("凭单号", "Receipt no."),
  pieces: t("实收件数", "Received pieces"),
  person: t("签收人", "Signed by"),
  at: t("签收时间", "Signed at"),
})

const reason = (t: T, code: string) => {
  const [key, field] = code.split(":")
  const messages: Record<string, string> = {
    invalid: t("格式不完整", "Invalid format"),
    conflict: t("同一凭单的原文相互冲突", "Conflicting values on this receipt"),
    inactive: t("委托当前无法签收，请核实在途状态。", "Check that the order is in transit."),
    unknown: t("未找到委托，请核实编号及当前机构。", "Order not found. Check the reference and office."),
    mismatch: t("各项编号未指向同一份委托。", "The references do not match the same order."),
    reference: t("需要承运委托号或跟踪号。", "An order or tracking number is required."),
    ambiguous: t(
      "跟踪号对应多份委托，请补充唯一编号。",
      "Several orders have this reference. Obtain the order number.",
    ),
    columns: t("表格列数与标题不符。", "Columns differ from the header."),
    caution: t(
      "来件里有异常、否定或暂未确认的表述。请单独核实。",
      "Check the exception, negation or provisional wording separately.",
    ),
    model_conflict: t(
      "建议与原文存在冲突，无法采用。",
      "The reading conflicts with the document and cannot be used.",
    ),
    unsupported: t("未找到可采用的逐字依据。", "No supported values were found."),
    long: t("原文过长，请分成独立凭单核实。", "Split this long record into individual receipts."),
  }
  return [field ? fields(t)[field as Fact] : "", messages[key] || issue(t, key)]
    .filter(Boolean)
    .join(" · ")
}

export function Related({ order }: { order: Handover }) {
  const { t } = useLang()
  const names: Record<string, string> = {
    first: t("取货", "Pickup"),
    leg: t("分段", "Transfer"),
    main: t("干线", "Main haul"),
    last: t("末端派送", "Final delivery"),
  }
  return (
    <div className="pod-related">
      <span>
        {names[order.purpose]} · {order.carrier}
      </span>
      <Link className="link" to={order.path}>
        {order.number}
        <ArrowUpRight size={13} aria-hidden />
      </Link>
      <Link className="link" to={order.shipment.path}>
        {order.shipment.number}
        <ArrowUpRight size={13} aria-hidden />
      </Link>
    </div>
  )
}

export function Origin({ marks, values }: { marks: Marks; values: Values }) {
  const { t } = useLang()
  return (
    <div className="pod-quotes">
      {(Object.keys(marks) as Fact[]).map((k) => {
        const m = marks[k]!
        return (
          <div key={k}>
            <small>{fields(t)[k]}</small>
            <b>{values[k]}</b>
            <Citation part={m.section} line={m.line} />
            <q dir="auto">{m.quote}</q>
          </div>
        )
      })}
    </div>
  )
}

export function changes(row: Row, p: Picked) {
  return Object.fromEntries(
    Object.entries(p.edits).filter(
      ([key, v]) => !!v.trim() && v.trim() !== String(row.values[key as Editable]),
    ),
  ) as Picked["edits"]
}

export function canPick(row: Row) {
  return !row.problem && !row.issues.length && !row.missing.length && !!row.match && !row.recorded
}

function ReadOne({
  item,
  row,
  take,
  close,
}: {
  item: Detail
  row: Row
  take: (s: Suggestion) => void
  close: () => void
}) {
  const { t } = useLang(),
    { api, workspace } = useApp()
  const [result, show] = useState<Suggestion>()
  const [accept, authorize] = useState(false)
  const save = useSubmit(async (_, key) => {
    if (!accept) return
    const reply = await api<Suggestion>(path(item.id) + "/read-pod", {
      key,
      version: item.version,
      data: { row: row.key, consent: true },
    })
    show(reply)
  })
  const statuses: Record<string, string> = {
    unsupported: t("未定位，已排除", "Unverified, excluded"),
    uncertain: t("不确定，已排除", "Uncertain, excluded"),
    agrees: t("与原文读数相符", "Matches the local reading"),
    located: t("有原文依据", "Found in the text"),
    different: t("与本地读数冲突", "Conflicts with the local reading"),
  }
  return (
    <Modal title={t("辅助核对这份回单", "Review one receipt with AI")} close={close} locked={save.busy}>
      <div className="modal-body pod-review">
        {result ? (
          <>
            <strong>{result.engine}</strong>
            <div className="pod-model-check">
              {(Object.keys(result.checks) as Fact[]).map((k) => (
                <div key={k}>
                  <span>{fields(t)[k]}</span>
                  <b>{statuses[result.checks[k]!.status]}</b>
                </div>
              ))}
            </div>
            <Origin values={result.candidate.values} marks={result.candidate.marks} />
            {result.candidate.match && <Related order={result.candidate.match} />}
            <Problems row={result.candidate} />
            <div className="pod-foot">
              <button type="button" className="btn" onClick={close}>
                {t("保留原读数", "Keep local values")}
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={!canPick(result.candidate)}
                onClick={() => take(result)}
              >
                {t("采用并继续核对", "Use for review")}
              </button>
            </div>
          </>
        ) : (
          <>
            <p>
              {t(
                "只将下方回单文字提供给已启用的模型。请先确认可以分享其中的签收信息。",
                "Only the text below will go to the configured model. Check that you may share the signature details.",
              )}
            </p>
            <pre dir="auto">{row.lines.map((l) => l.quote).join("\n")}</pre>
            <form onSubmit={save.run} className="chg-stack">
              <label className="check">
                <input type="checkbox" checked={accept} onChange={(e) => authorize(e.target.checked)} />
                {t("允许本次读取", "Allow this reading")} · {providerTitle(workspace.ai_provider, t)} ·{" "}
                {workspace.model}
              </label>
              {save.error && <Flag danger>{save.error}</Flag>}
              <div className="pod-foot">
                <button type="button" className="btn" disabled={save.busy} onClick={close}>
                  {t("取消", "Cancel")}
                </button>
                <button type="submit" className="btn primary" disabled={!accept || save.busy}>
                  {save.busy ? <Spinner /> : <ScanLine size={16} aria-hidden />}
                  {t("读取选中原文", "Read selected text")}
                </button>
              </div>
            </form>
          </>
        )}
      </div>
    </Modal>
  )
}

function Problems({ row }: { row: Row }) {
  const { t } = useLang()
  if (canPick(row)) return null
  const issues = [...row.issues, row.problem].filter(Boolean).map((s) => reason(t, s))
  if (row.missing.length)
    issues.push(t("缺少", "Missing") + " · " + row.missing.map((k) => fields(t)[k]).join(" / "))
  return (
    <div className="pod-problems">
      {issues.map((msg, i) => (
        <div key={i}>{msg}</div>
      ))}
    </div>
  )
}

type Props = {
  item: Detail
  source: Row
  picked: Picked
  allowRead: boolean
  full: boolean
  update: (p: Picked) => void
}
export default function ProofRow({ item, source, picked: p, update, allowRead, full }: Props) {
  const { t } = useLang()
  const row = p.reading?.candidate || source
  const [read, show] = useState(false)
  const ref = String(row.values.receipt || t("凭单待核对", "Check receipt"))
  const disabled = !canPick(row)
  const fix = (key: Editable, value: string) => {
    const edits = { ...p.edits }
    if (value === "") delete edits[key]
    else edits[key] = value
    update({ ...p, edits, reason: Object.keys(edits).length ? p.reason : "" })
  }
  const adjusted = Object.keys(changes(row, p)).length > 0
  return (
    <article className={"pod-row" + (p.selected ? " chosen" : "")}>
      <div className="pod-heading">
        <label className="check">
          <input
            type="checkbox"
            checked={p.selected}
            onChange={(e) => update({ ...p, selected: e.target.checked })}
            disabled={disabled || (!p.selected && full)}
          />
          <strong>{ref}</strong>
        </label>
        <Citation part={row.section} line={row.line} />
      </div>
      <div className="pod-values">
        <div>
          <small>{t("本次实收", "Received now")}</small>
          <b>{p.edits.pieces || row.values.pieces || "—"}</b>
        </div>
        <div>
          <small>{t("签收人", "Signed by")}</small>
          <b>{p.edits.person || row.values.person || "—"}</b>
        </div>
        <div>
          <small>{t("原件时区", "Receipt time zone")}</small>
          <b>{clock(String(p.edits.at || row.values.at || ""))}</b>
        </div>
      </div>
      {row.match && <Related order={row.match} />}
      {row.match && (
        <small>
          {t("此前实收", "Previously received")} {row.match.received} / {row.match.expected}{" "}
          {t("件", "pieces")} {row.match.tracking && " · " + row.match.tracking}
        </small>
      )}
      <Problems row={row} />
      <div className="pod-tools">
        <details className="pod-evidence">
          <summary>{t("字段依据", "Source fields")}</summary>
          <Origin marks={row.marks} values={row.values} />
        </details>
        {p.reading ? (
          <button
            type="button"
            className="plain link"
            onClick={() => update({ edits: {}, reason: "", selected: false })}
          >
            {t("撤回模型读数", "Remove AI reading")}
          </button>
        ) : (
          allowRead &&
          !row.table &&
          !row.issues.length && (
            <button type="button" className="plain link" onClick={() => show(true)}>
              <Sparkles size={14} aria-hidden />
              {t("辅助读取", "AI reading")}
            </button>
          )
        )}
      </div>
      {p.selected && (
        <details className="pod-edit">
          <summary>{adjusted ? t("已更正", "Corrected") : t("更正签收资料", "Correct values")}</summary>
          <div className="form-grid">
            {(["pieces", "person", "at"] as Editable[]).map((key) => (
              <label key={key} className={key === "at" ? "full" : ""}>
                {fields(t)[key]}
                <input
                  type={key === "pieces" ? "number" : "text"}
                  min={key === "pieces" ? 1 : undefined}
                  step={key === "pieces" ? 1 : undefined}
                  maxLength={200}
                  value={p.edits[key] ?? ""}
                  placeholder={String(row.values[key])}
                  onChange={(e) => fix(key, e.target.value)}
                />
              </label>
            ))}
            {adjusted && (
              <label className="full">
                {t("更正依据", "Reason for correction")}
                <input
                  value={p.reason}
                  maxLength={300}
                  onChange={(e) => update({ ...p, reason: e.target.value })}
                />
              </label>
            )}
          </div>
          {adjusted && (
            <button
              type="button"
              className="plain link"
              onClick={() => update({ ...p, edits: {}, reason: "" })}
            >
              {t("还原原文读数", "Reset corrections")}
            </button>
          )}
        </details>
      )}
      {read && (
        <ReadOne
          item={item}
          row={source}
          close={() => show(false)}
          take={(suggestion) => {
            update({ reading: suggestion, edits: {}, selected: false, reason: "" })
            show(false)
          }}
        />
      )}
    </article>
  )
}
