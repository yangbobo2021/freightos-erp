// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useRef } from "react"
import { ArrowRight, ArrowLeft, Check, Calculator } from "lucide-react"
import { useApp, useLang } from "../api"
import { money } from "../labels"
import { Modal, Flag, Spinner, useSubmit } from "../ui"
import type { Fields, Source } from "./data"
import {
  bases,
  measurements,
  reasons,
  type Basis,
  type Job,
  type Picked,
  type Allocation,
  type Selection,
  type Scope,
  type Result,
} from "./shares"
import { Evidence, History } from "./sharereview"

type Props = {
  packet: Source
  doc: Fields
  index: number
  initial: string
  previous?: Allocation
  other: number[]
  apply: (a: Allocation) => void
  close: () => void
}
function allocationPath(x: Source) {
  return "payables/" + x.id + "/allocation"
}

function proportional(basis: Basis) {
  return basis === "chargeable" || basis === "wm"
}
function Target({
  job: j,
  current,
  choose,
  manual,
  currency,
  used,
  full,
}: {
  job: Job
  current?: Picked
  choose: (v?: Picked) => void
  manual: boolean
  currency: string
  used: number[]
  full: boolean
}) {
  const { t } = useLang()
  const held = current && used.includes(current.charge)
  return (
    <div className={"sc-job" + (current ? " active" : "")}>
      <div className="sc-name">
        <div className="sc-heading">
          <b>{j.number}</b>
          <span>{j.house}</span>
          <span>{j.customer}</span>
        </div>
        <small>{measurements(t, j.measures)}</small>
      </div>
      <div>
        <label>
          <span>
            {reasons(t)[j.reason]}
            {j.held > 0 && j.reason !== "held" && " · " + t("已占用 ", "Reserved ") + j.held}
          </span>
          <select
            aria-label={t("分摊费用 ", "Charge for ") + j.number}
            disabled={!j.options.length || (!current && full)}
            value={current?.charge || ""}
            onChange={(e) => choose(e.target.value ? { charge: Number(e.target.value) } : undefined)}
          >
            <option value="">{t("不参与本次分摊", "Exclude this job")}</option>
            {j.options.map((c) => (
              <option value={c.id} key={c.id}>
                {c.number} · {c.item} · {money(c.estimate, currency)}
                {c.id === j.suggested ? " ✓" : ""}
              </option>
            ))}
          </select>
        </label>
        {held && <p className="sc-warning">{t("与其他行合并核对", "Also on another line")}</p>}
      </div>
      {manual && current && (
        <div className="sc-manual">
          <label>
            {t("含税金额", "Gross amount")}
            <input
              required
              type="text"
              inputMode="decimal"
              name={"gross-" + j.id}
              value={current.amount || ""}
              onChange={(e) => choose({ ...current, amount: e.target.value })}
            />
          </label>
          <label>
            {t("内含税", "Tax included")}
            <input
              required
              type="text"
              inputMode="decimal"
              name={"tax-" + j.id}
              value={current.tax ?? "0"}
              onChange={(e) => choose({ ...current, tax: e.target.value })}
            />
          </label>
        </div>
      )}
    </div>
  )
}

function choices(s: Scope, previous?: Allocation) {
  const stored = previous?.result.snapshot === s.snapshot ? previous.selection.picks : undefined
  const suggested = s.jobs.filter((j) => j.suggested)
  const auto = s.anchor === "master" && suggested.length <= 100
  return s.jobs.reduce<Record<number, Picked>>((rows, j) => {
    const pick = stored?.find((o) => j.options.some((c) => c.id === o.charge))
    if (pick) rows[j.id] = pick
    else if (!stored && auto && j.suggested) rows[j.id] = { charge: j.suggested }
    return rows
  }, {})
}

function Split({
  scope: s,
  props,
  back,
  top,
}: {
  scope: Scope
  props: Props
  back: () => void
  top: () => void
}) {
  const { packet: x, doc, index, other, apply } = props
  const { api } = useApp(),
    { t } = useLang()
  const prev = props.previous?.result.snapshot === s.snapshot ? props.previous : undefined
  const [basis, setBasis] = useState<Basis>(prev?.selection.basis || s.history.basis || "estimate")
  const [picks, setPicks] = useState<Record<number, Picked>>(() => choices(s, prev))
  const [divisor, setDivisor] = useState(prev?.selection.divisor || "")
  const [increment, setIncrement] = useState(prev?.selection.increment || "")
  const [review, display] = useState<{ result: Result; selection: Selection }>()
  const [reason, explain] = useState(prev?.reason || "")
  const count = Object.keys(picks).length
  const preview = useSubmit(async (_, key) => {
    const selection: Selection = {
      basis,
      consol: s.group.number,
      snapshot: s.snapshot,
      ...(basis === "chargeable" ? { divisor } : {}),
      ...(proportional(basis) ? { increment } : {}),
      picks: Object.values(picks).map((r) =>
        basis === "manual"
          ? { charge: r.charge, amount: r.amount, tax: r.tax ?? "0" }
          : { charge: r.charge },
      ),
    }
    const result = await api<Result>(allocationPath(x), {
      key,
      version: x.version,
      data: { document: doc, line: index + 1, selection },
    })
    display({ selection, result })
    top()
  })
  if (review)
    return (
      <form
        className="sc-fields"
        onSubmit={(e) => {
          e.preventDefault()
          if (reason.trim()) apply({ ...review, reason: reason.trim() })
        }}
      >
        <Evidence result={review.result} other={other} />
        <p className="sc-description">
          {basis === "manual"
            ? t(
                "逐票金额与内含税分别合计至原件行。",
                "Gross and included tax each sum to the source line.",
              )
            : t(
                "按权重分含税额，再按各票已分含税金额分内含税。尾差优先分给余数较大的票，同余按单票登记顺序。",
                "Allocate gross by weightings and included tax by allocated gross. Remaining minor units go to the largest remainders, then the earliest job records.",
              )}
        </p>
        <label>
          {t("分摊依据", "Allocation evidence")}
          <textarea
            name="allocationReason"
            rows={2}
            value={reason}
            onChange={(e) => explain(e.target.value)}
            required
            maxLength={300}
            placeholder={t(
              "说明合同计费依据、未参与的单票及调整原因",
              "Explain the agreement, any exclusions and changes",
            )}
          />
        </label>
        <label className="check">
          <input type="checkbox" name="allocationChecked" required />
          {t(
            "已核对原件行、分摊范围及逐票金额",
            "I verified the source line, selection and individual amounts",
          )}
        </label>
        <div className="sc-actions">
          <button
            type="button"
            className="btn"
            onClick={() => {
              display(undefined)
              top()
            }}
          >
            <ArrowLeft size={15} />
            {t("修改分摊", "Edit allocation")}
          </button>
          <button className="btn primary" disabled={!reason.trim()}>
            <Check size={15} />
            {t("采用分摊", "Use allocation")}
          </button>
        </div>
      </form>
    )
  return (
    <form onSubmit={preview.run}>
      <fieldset className="sc-fields" disabled={preview.busy}>
        <div className="sc-heading">
          <b>{s.group.number}</b>
          <span>
            {s.group.master} · {s.group.origin} → {s.group.destination}
          </span>
          <button type="button" className="link" onClick={back}>
            {t("更换集运", "Change consolidation")}
          </button>
        </div>
        {s.anchor !== "master" && (
          <Flag>
            {t(
              "原件行没有直接对应这张主单。请核实全部单票及费用，不会默认选入。",
              "The source line does not identify this master. Review and select individual charges.",
            )}
          </Flag>
        )}
        {props.previous && !prev && (
          <Flag danger>
            {t(
              "原件或业务已变化，旧分摊不能再用。",
              "The previous allocation is stale. Check the updated source and jobs.",
            )}
          </Flag>
        )}
        <History scope={s} />
        <div className="sc-form">
          <label>
            {t("分摊方法", "Allocation basis")}
            <select name="basis" value={basis} onChange={(e) => setBasis(e.target.value as Basis)}>
              {Object.entries(bases(t))
                .filter(([key]) =>
                  key === "chargeable"
                    ? s.group.mode === "air"
                    : key === "wm"
                      ? s.group.mode === "ocean"
                      : true,
                )
                .map(([key, caption]) => (
                  <option key={key} value={key}>
                    {caption}
                  </option>
                ))}
            </select>
          </label>
          {basis === "chargeable" && (
            <label>
              {t("折重除数 cm³/kg", "Divisor cm³/kg")}
              <input
                name="divisor"
                type="number"
                min="1"
                max="1000000"
                step="1"
                required
                value={divisor}
                onChange={(e) => setDivisor(e.target.value)}
              />
            </label>
          )}
          {proportional(basis) && (
            <label>
              {t("逐票进位", "Rounding step")}
              <input
                name="increment"
                type="number"
                min="0.001"
                step="0.001"
                max="9999.999"
                required
                value={increment}
                onChange={(e) => setIncrement(e.target.value)}
              />
            </label>
          )}
        </div>
        {basis === "chargeable" && (
          <p className="sc-description">
            {t(
              "毛重与体积折重取大后进位。按本次供应商合同填写，未沿用销售报价。",
              "Use the greater of gross and volumetric kg, rounded up. Enter the supplier’s terms here.",
            )}
          </p>
        )}
        {basis === "wm" && (
          <p className="sc-description">
            {t(
              "毛重吨与立方米取大后按约定单位进位。",
              "Use the greater of tonnes and cubic metres, rounded up to the agreed step.",
            )}
          </p>
        )}
        <div className="sc-heading">
          <b>
            {t("已选单票", "Selected jobs")} · {count}/{s.jobs.length}
          </b>
          <span>
            {t("每票一笔可用预估，最多 100 票", "One available estimate per job, up to 100 jobs")}
          </span>
          {count > 0 ? (
            <button type="button" className="link" onClick={() => setPicks({})}>
              {t("清空选择", "Clear all")}
            </button>
          ) : (
            s.anchor === "master" && (
              <button type="button" className="link" onClick={() => setPicks(choices(s))}>
                {t("恢复建议", "Reset to suggestions")}
              </button>
            )
          )}
        </div>
        <div className="sc-list">
          {s.jobs.map((j) => (
            <Target
              key={j.id}
              job={j}
              current={picks[j.id]}
              used={other}
              full={count >= 100}
              currency={doc.currency}
              manual={basis === "manual"}
              choose={(c) => {
                const updated = { ...picks }
                if (c) updated[j.id] = c
                else delete updated[j.id]
                setPicks(updated)
              }}
            />
          ))}
        </div>
        {count < 2 && (
          <p className="sc-warning">
            {t(
              "至少需要两票同供应商、同币种且未被占用的应付预估。缺项先补录，再重新匹配。",
              "Select two or more free AP estimates for the same supplier and currency. Add missing charges before matching again.",
            )}
          </p>
        )}
        {preview.error && <Flag danger>{preview.error}</Flag>}
        <div className="sc-actions">
          <button type="button" className="btn" onClick={back}>
            {t("返回查找", "Back to lookup")}
          </button>
          <button className="btn primary" disabled={count < 2 || preview.busy}>
            {preview.busy ? <Spinner /> : <Calculator size={15} />}
            {t("核算分摊", "Calculate shares")} · {count}
          </button>
        </div>
      </fieldset>
    </form>
  )
}

export default function ShareForm(props: Props) {
  const { packet: x, doc, index, initial, close } = props
  const { api } = useApp(),
    { t } = useLang()
  const ref = useRef<HTMLDivElement>(null)
  const top = () => ref.current?.closest("dialog")?.scrollTo(0, 0)
  const line = doc.lines[index]
  const [term, setTerm] = useState(props.previous?.selection.consol || initial || line.ref)
  const [scope, show] = useState<Scope>()
  const lookup = useSubmit(async (_, key) => {
    const data = await api<Scope>(allocationPath(x), {
      key,
      version: x.version,
      data: { document: doc, line: index + 1, consol: term },
    })
    show(data)
    top()
  })
  return (
    <Modal
      title={t("分摊至多票", "Allocate across jobs")}
      size="sc-dialog"
      close={close}
      locked={lookup.busy}
    >
      <div className="modal-body sc-fields" ref={ref}>
        <div className="sc-source">
          <div>
            <b>
              {index + 1}. {line.item}
            </b>{" "}
            · {line.ref}
            <p>
              {doc.vendor} · {doc.reference}
            </p>
          </div>
          <div>
            <strong>
              {doc.currency} {money(line.amount, doc.currency)}
            </strong>
            <p>
              {t("内含税", "Tax included")} · {money(line.tax, doc.currency)}
            </p>
          </div>
        </div>
        {scope ? (
          <Split
            scope={scope}
            props={props}
            top={top}
            back={() => {
              show(undefined)
              top()
            }}
          />
        ) : (
          <form className="sc-fields" onSubmit={lookup.run}>
            <label>
              {t("集运编号或完整主单号", "Consolidation number or full master")}
              <input
                required
                maxLength={48}
                autoFocus
                name="consol"
                onChange={(e) => setTerm(e.target.value)}
                value={term}
              />
            </label>
            <p className="sc-description">
              {t(
                "保留原件这一行，将费用分到同一集运的多笔应付预估。采用分摊后仍须送交另一人复核。",
                "Keep the source line intact and split it among AP estimates in this consolidation. A second person must review the bill before posting.",
              )}
            </p>
            {lookup.error && <Flag danger>{lookup.error}</Flag>}
            <div className="sc-actions">
              <button type="button" className="btn" onClick={close} disabled={lookup.busy}>
                {t("取消", "Cancel")}
              </button>
              <button className="btn primary" disabled={lookup.busy || !term.trim()}>
                {lookup.busy ? <Spinner /> : <ArrowRight size={15} />}
                {t("核对分单与预估", "Review jobs and estimates")}
              </button>
            </div>
          </form>
        )}
      </div>
    </Modal>
  )
}
