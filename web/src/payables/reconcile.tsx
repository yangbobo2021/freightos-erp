// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ArrowRight, Check, ChevronLeft, Plus, Search, Sparkles, Trash2 } from "lucide-react"
import { queryString, useApp, useDebounced, useLang, useQuery } from "../api"
import { day, money } from "../labels"
import { Empty, Flag, Load, Modal, Pager, Spinner, useSubmit } from "../ui"
import type { Charge, Page } from "../types"
import ShareForm from "./shareform"
import { Evidence } from "./sharereview"
import type { Allocation } from "./shares"
import { CreditMatch } from "./credits"
import { decimal, thousandths } from "../billing/data"
import {
  factors,
  names,
  why,
  type Candidate,
  type Fee,
  type Fields,
  type Source,
  type SourceLine,
  type Proposal,
} from "./data"

// Scrolling a focused input beneath a stationary pointer also fires mouse-enter.
// Keep the keyboard's source row until focus leaves the line editor.
export function trackSource(focus: (n?: number | null) => void, n?: number | null) {
  return {
    onFocus: () => focus(n),
    onMouseEnter: () => {
      if (!document.activeElement?.closest(".ap-editline,.ap-pair")) focus(n)
    },
  }
}

const blank = (): SourceLine => ({ ref: "", item: "", amount: "", tax: "" })

function Lookup({
  document: d,
  row,
  choose,
  close,
}: {
  document: Fields
  row: SourceLine
  choose: (r: Fee) => void
  close: () => void
}) {
  const { t } = useLang()
  const [q, set] = useState(""),
    [page, go] = useState(1)
  const fees = useQuery<Page<Charge>>(
    "charges?" +
      queryString({
        party: d.vendor,
        direction: "AP",
        currency: d.currency,
        available: 1,
        page,
        q: useDebounced(q),
        limit: 12,
      }),
  )
  return (
    <Modal title={t("查找应付预估", "Find accrued costs")} close={close}>
      <div className="modal-body stack">
        <strong>
          {d.vendor} · {row.item} · {d.currency} {row.amount}
        </strong>
        <label className="find">
          <Search size={15} />
          <input
            value={q}
            type="search"
            autoFocus
            onChange={(e) => {
              set(e.target.value)
              go(1)
            }}
            placeholder={t("单票号、提单号、项目", "Job, transport ref or item")}
          />
        </label>
        {!fees.data ? (
          <Load {...fees} />
        ) : (
          <>
            {!fees.data.count && (
              <Empty>
                {t(
                  "未找到可用的同供应商、同币种费用。",
                  "No open accruals with this supplier and currency.",
                )}
              </Empty>
            )}
            <div className="ap-choices">
              {fees.data.results.map((f) => (
                <button
                  type="button"
                  key={f.id}
                  onClick={() => {
                    choose({ ...f, job: f.shipment_number, estimate: f.amount })
                    close()
                  }}
                >
                  <span>
                    {f.item}
                    <small>
                      {f.shipment_number} · {f.number}
                    </small>
                  </span>
                  <b>{money(f.amount, d.currency)}</b>
                </button>
              ))}
            </div>
            <Pager total={fees.data.count} page={page} limit={12} onPage={go} />
          </>
        )}
      </div>
    </Modal>
  )
}

function Match({
  packet: x,
  plan,
  back,
  focus,
}: {
  packet: Source
  plan: Proposal
  back: () => void
  focus: (n?: number | null) => void
}) {
  const { api, refresh, notice, open } = useApp(),
    { t } = useLang(),
    navigate = useNavigate()
  const [choices, select] = useState<(Fee | undefined)[]>(() =>
    plan.rows.map((r) => r.options.find((v) => v.id === r.proposed)),
  )
  const [looking, find] = useState<number>()
  const [active, start] = useState<number>()
  const [allocations, assign] = useState<Record<number, Allocation>>({})
  const clear = (i: number) => {
    const next = { ...allocations }
    delete next[i]
    assign(next)
    explain({ ...reasons, [i]: "" })
  }
  const [reasons, explain] = useState<Record<number, string>>({})
  const doc = plan.document,
    code = doc.currency
  const put = (i: number, c: Fee) => {
    select(choices.map((v, j) => (i === j ? c : v)))
    explain({ ...reasons, [i]: "" })
  }
  const charges = choices.map((c, i) =>
    allocations[i]
      ? allocations[i].result.parts.map((p) => ({ id: p.charge, estimate: p.estimate }))
      : c
        ? [{ id: c.id, estimate: c.estimate }]
        : [],
  )
  const count = charges.filter((group) => group.length).length
  const other = (idx: number) => charges.flatMap((items, i) => (i !== idx ? items.map((v) => v.id) : []))
  const chosen = Array.from(new Map(charges.flat().map((r) => [r.id, r])).values())
  const accrued = chosen.reduce((sum, c) => sum + thousandths(c.estimate), 0n)
  const save = useSubmit(async (form, key) => {
    if (count !== doc.lines.length)
      throw Error(t("请为每行选择预估费用", "Select an accrual for each line"))
    if (chosen.length > 100)
      throw Error(
        t("一张应付账单最多关联 100 笔不同费用", "An AP bill may cover up to 100 distinct charges"),
      )
    const result = await api<{ link: string }>("payables/" + x.id + "/submit", {
      key,
      version: x.version,
      data: {
        snapshot: plan.snapshot,
        document: doc,
        evidence: form.get("evidence"),
        choices: choices.map((c, i) => {
          const a = allocations[i]
          return a
            ? { reason: a.reason, allocation: { ...a.selection, proof: a.result.proof, checked: true } }
            : { charge: c!.id, version: c!.version, reason: reasons[i] || "" }
        }),
      },
    })
    refresh()
    notice(t("已交另一人复核", "Submitted for separate review"))
    navigate(result.link)
  })
  function newFee(i: number) {
    const r = doc.lines[i]
    open({
      kind: "charges",
      stay: true,
      initial: { party: doc.vendor, item: r.item, direction: "AP", currency: code, amount: r.amount },
      onSave: () => {
        notice(t("已新增费用，请重新匹配", "Accrual added. Match again."))
        back()
      },
    })
  }
  return (
    <section className="card ap-match">
      <div className="card-header">
        <h2>
          <Sparkles size={16} />
          {t("核对匹配", "Check matches")}
        </h2>
        <button className="link" onClick={back}>
          <ChevronLeft size={14} />
          {t("返回原单", "Edit source")}
        </button>
      </div>
      <div className="ap-match-summary">
        <b>{doc.vendor}</b>
        <span>{doc.reference}</span>
        <strong>
          {code} {money(doc.total, code)}
        </strong>
      </div>
      <div className="ap-explain">
        {doc.issue_on} → {doc.due_on} · {t("已选", "Selected")} {count}/{doc.lines.length}
        {plan.amended.length > 0 && (
          <div>
            {t("原件修订", "Edited")} · {plan.amended.map((k) => names(t)[k]).join(" / ")}
          </div>
        )}
      </div>
      {plan.limited && (
        <Flag danger>
          {t("候选超过范围，请人工核对。", "Candidate set truncated. Review manually.")}
        </Flag>
      )}
      <form onSubmit={save.run}>
        {plan.rows.map((r, i) => {
          const line = doc.lines[i],
            a = allocations[i],
            c = choices[i],
            combined = c && other(i).includes(c.id)
          if (a)
            return (
              <section className="ap-pair" key={i} {...trackSource(focus, x.extracted.lines[i]?.source)}>
                <div className="ap-title">
                  <b>
                    {i + 1}. {line.item} · {line.ref}
                  </b>
                  <span className="ap-chip matched">{t("已核对分摊", "Allocation checked")}</span>
                </div>
                <Evidence result={a.result} other={other(i)} reason={a.reason} compact />
                <div className="actions">
                  <button className="btn tiny" type="button" onClick={() => start(i)}>
                    {t("重算分摊", "Recalculate")}
                  </button>
                  <button className="btn tiny" type="button" onClick={() => clear(i)}>
                    {t("撤回分摊", "Remove allocation")}
                  </button>
                </div>
              </section>
            )
          const diff = c ? thousandths(line.amount) - thousandths(c.estimate) : 0n
          const reason = !!c && (combined || diff !== 0n || c.id !== r.proposed)
          const info = r.options.find((y) => y.id === c?.id)
          const valid = (o: Candidate) => o.currency === code && o.party === doc.vendor
          return (
            <section key={i} className="ap-pair" {...trackSource(focus, x.extracted.lines[i]?.source)}>
              <div className="ap-title">
                <b>
                  {i + 1}. {line.item}
                </b>
                <span className={"ap-chip " + r.reason}>{why(t)[r.reason]}</span>
              </div>
              {r.share && (
                <p className="sc-warning">
                  {r.share.consol} · {r.share.jobs}{" "}
                  {t(
                    "票。请先核对分摊范围，再决定是否全部归到一票。",
                    "jobs. Review the scope before assigning the entire line to one job.",
                  )}
                </p>
              )}
              <div className="ap-compare">
                <div>
                  <small>
                    {t("原单", "Source")} · {line.ref || "—"}
                  </small>
                  <b>{money(line.amount, code)}</b>
                </div>
                <div>
                  <small>{t("预估", "Accrued")}</small>
                  <b>{c ? money(c.estimate, code) : "—"}</b>
                </div>
                <div>
                  <small>{t("差额", "Variance")}</small>
                  <b className={reason ? "ap-risk" : ""}>
                    {combined ? t("合并核对", "Combined") : c ? money(decimal(diff), code) : "—"}
                  </b>
                </div>
              </div>
              {c && (
                <div className="ap-winner">
                  <Check size={15} />
                  <Link className="link" target="_blank" to={"/charges/" + c.id}>
                    {c.job} · {c.number}
                  </Link>
                  <span>{c.item}</span>
                </div>
              )}
              {info && (
                <p className="ap-note">
                  {t("依据", "Evidence")} · {info.factors.map((k) => factors(t)[k]).join(" / ")}
                  {info.history > 0 &&
                    " · " + t("历史 " + info.history + " 次", info.history + " prior")}
                </p>
              )}
              <div className="ap-methods">
                {r.options.length > 0 && (
                  <label>
                    <select
                      aria-label={t("候选费用", "Candidates") + " " + (i + 1)}
                      value={info?.id || ""}
                      onChange={(e) => {
                        const a = r.options.find((o) => o.id === Number(e.target.value))
                        if (a) put(i, a)
                      }}
                    >
                      <option disabled value="">
                        {c ? t("已手动选择", "Manual choice") : t("请选择对应费用", "Choose a charge")}
                      </option>
                      {r.options.map((o) => (
                        <option value={o.id} disabled={!valid(o)} key={o.id}>
                          {o.job} · {o.item} · {o.number} · {money(o.estimate, code)}
                          {!valid(o) ? " · " + o.party : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <button type="button" className="btn tiny" onClick={() => find(i)}>
                  <Search size={14} />
                  {t("查找", "Lookup")}
                </button>
                <button type="button" className="btn tiny" onClick={() => newFee(i)}>
                  <Plus size={13} />
                  {t("补录预估", "New accrual")}
                </button>
              </div>
              <div className="sc-open">
                <button
                  type="button"
                  className={"btn tiny" + (r.share ? " primary" : "")}
                  onClick={() => start(i)}
                >
                  {t("分摊至多票", "Allocate across jobs")}
                </button>
              </div>
              {combined && (
                <p className="ap-note">
                  {t(
                    "多行将合并至同一笔预估，请逐行核实。",
                    "Multiple lines will use this charge. Verify each line.",
                  )}
                </p>
              )}
              {reason && (
                <label className="ap-reason">
                  {t("差异或手选依据", "Variance or override reason")}
                  <input
                    name={"reason-" + i}
                    maxLength={300}
                    required
                    value={reasons[i] || ""}
                    onChange={(e) => explain({ ...reasons, [i]: e.target.value })}
                  />
                </label>
              )}
            </section>
          )
        })}
        <div className="card-body stack">
          {count === doc.lines.length && (
            <div className="ap-match-summary">
              <span>
                {t("原预估", "Accrued")} {money(decimal(accrued), code)}
              </span>
              <b>
                {t("合计差额", "Net variance")} {money(decimal(thousandths(doc.total) - accrued), code)}
              </b>
            </div>
          )}
          <label>
            {t("核对依据", "Verification evidence")}
            <textarea
              required
              name="evidence"
              rows={2}
              maxLength={300}
              placeholder={t("原件、合同、异常处置说明", "Original, agreement and exceptions")}
            />
          </label>
          {save.error && <Flag danger>{save.error}</Flag>}
          <div className="actions">
            <button type="button" className="btn" onClick={back}>
              {t("返回修改", "Edit fields")}
            </button>
            <button
              type="submit"
              className="btn primary"
              disabled={save.busy || count !== doc.lines.length}
            >
              {save.busy ? <Spinner /> : <ArrowRight size={15} />}
              {t("生成应付账单并送审", "Submit AP bill")}
            </button>
          </div>
        </div>
      </form>
      {active !== undefined && (
        <ShareForm
          key={active}
          packet={x}
          doc={doc}
          index={active}
          initial={plan.rows[active].share?.consol || ""}
          previous={allocations[active]}
          other={other(active)}
          close={() => start(undefined)}
          apply={(a) => {
            assign({ ...allocations, [active]: a })
            select(choices.map((c, i) => (i === active ? undefined : c)))
            start(undefined)
          }}
        />
      )}
      {looking !== undefined && (
        <Lookup
          document={doc}
          row={doc.lines[looking]}
          close={() => find(undefined)}
          choose={(f) => put(looking, f)}
        />
      )}
    </section>
  )
}

export function Reconcile({ packet: x, focus }: { packet: Source; focus: (n?: number | null) => void }) {
  const { api, geography } = useApp(),
    { t } = useLang()
  const [values, set] = useState<Fields>({
    ...x.extracted,
    lines: x.extracted.lines.length ? x.extracted.lines : [blank()],
  })
  const [plan, show] = useState<Proposal>()
  const top = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (plan) top.current?.scrollIntoView({ block: "start" })
  }, [plan])
  const read = useSubmit(async (_, key) => {
    const data = await api<Proposal>("payables/" + x.id + "/match", {
      data: { document: values },
      version: x.version,
      key,
    })
    show(data)
  })
  const credit = x.kind === "credit"
  const fields = names(t),
    keys = (
      ["vendor", "reference", "issue_on", "due_on", "currency", "total", "tax_total"] as const
    ).filter((k) => !credit || k !== "due_on")
  if (credit) {
    fields.reference = t("贷项编号", "Credit note no.")
    fields.issue_on = t("贷项日期", "Credit date")
    fields.total = t("冲减合计", "Credit total")
  }
  const calc = values.lines.reduce((sum, r) => sum + thousandths(r.amount), 0n)
  const update = (i: number, k: string, v: string) =>
    set({ ...values, lines: values.lines.map((r, j) => (i === j ? { ...r, [k]: v } : r)) })
  if (plan)
    return (
      <div ref={top} className="ap-anchor">
        {credit ? (
          <CreditMatch packet={x} plan={plan} back={() => show(undefined)} focus={focus} />
        ) : (
          <Match packet={x} plan={plan} back={() => show(undefined)} focus={focus} />
        )}
      </div>
    )
  return (
    <form className="card ap-edit" onSubmit={read.run}>
      <div className="card-header">
        <h2>{t("核对识别结果", "Check extracted fields")}</h2>
        <small>
          {credit
            ? t("按原账单核对冲减金额", "Check credits against original bills")
            : t("核对后再匹配预估", "Check before matching")}
        </small>
      </div>
      <div className="ap-inputs">
        {keys.map((k) => (
          <label key={k}>
            {fields[k]}
            {k === "currency" ? (
              <select
                required
                name={k}
                value={values[k]}
                onChange={(e) => set({ ...values, [k]: e.target.value })}
              >
                <option value="">{t("请选择", "Select")}</option>
                {!geography?.currencies && values.currency && (
                  <option value={values.currency}>{values.currency}</option>
                )}
                {Object.keys(geography?.currencies || {}).map((c) => (
                  <option value={c} key={c}>
                    {c}
                  </option>
                ))}
              </select>
            ) : (
              <input
                value={values[k]}
                type={k.endsWith("_on") ? "date" : "text"}
                inputMode={["total", "tax_total"].includes(k) ? "decimal" : undefined}
                name={k}
                required={k !== "tax_total"}
                max={k === "issue_on" ? day() : undefined}
                min={k === "due_on" ? values.issue_on : undefined}
                maxLength={k === "vendor" ? 160 : 100}
                placeholder={k === "tax_total" ? t("按明细合计", "From lines") : ""}
                onChange={(e) => set({ ...values, [k]: e.target.value })}
              />
            )}
          </label>
        ))}
      </div>
      {values.lines.map((r, i) => (
        <div key={i} className="ap-editline" {...trackSource(focus, r.source)}>
          <div className="ap-title">
            <b>
              {t("费用", "Charge")} {i + 1}
            </b>
            <small>{r.source ? t("原文第 " + r.source + " 行", "Source line " + r.source) : ""}</small>
            <button
              type="button"
              className="icon"
              disabled={values.lines.length === 1}
              onClick={() => set({ ...values, lines: values.lines.filter((_, j) => i !== j) })}
              title={t("移除明细", "Remove line")}
            >
              <Trash2 />
            </button>
          </div>
          <div className="ap-inputs">
            {credit && (
              <label>
                {fields.original}
                <input
                  required
                  value={r.original || ""}
                  name={"original-" + i}
                  maxLength={100}
                  onChange={(e) => update(i, "original", e.target.value)}
                />
              </label>
            )}
            {(["ref", "item", "amount", "tax"] as const).map((k) => (
              <label key={k}>
                {fields[k]}
                <input
                  name={k + "-" + i}
                  value={r[k]}
                  onChange={(e) => update(i, k, e.target.value)}
                  required={k === "item" || k === "amount"}
                  inputMode={["tax", "amount"].includes(k) ? "decimal" : undefined}
                  maxLength={k === "ref" ? 160 : 100}
                />
              </label>
            ))}
          </div>
        </div>
      ))}
      <div className="card-body stack">
        <div className="ap-title">
          <button
            type="button"
            className="btn tiny"
            disabled={values.lines.length >= 100}
            onClick={() => set({ ...values, lines: [...values.lines, blank()] })}
          >
            <Plus size={13} />
            {t("增加一行", "Add line")}
          </button>
          <span>
            {t("明细合计", "Line total")} ·{" "}
            <b className={calc !== thousandths(values.total) ? "ap-risk" : ""}>
              {values.currency} {money(decimal(calc), values.currency || undefined)}
            </b>
          </span>
        </div>
        {calc !== thousandths(values.total) && (
          <Flag danger>
            {t("价税合计与明细仍有差额", "Gross and lines differ")} ·{" "}
            {money(decimal(thousandths(values.total) - calc), values.currency || undefined)}
          </Flag>
        )}
        {read.error && <Flag danger>{read.error}</Flag>}
        <button type="submit" className="btn primary" disabled={read.busy}>
          {read.busy ? <Spinner /> : <Sparkles size={16} />}
          {credit
            ? t("匹配原应付账单", "Match original bills")
            : t("匹配应付预估", "Match accrued costs")}
        </button>
      </div>
    </form>
  )
}
