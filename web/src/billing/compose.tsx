// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ArrowRight, FileCheck2, Plus, Trash2 } from "lucide-react"
import { useApp, useLang } from "../api"
import { day, money, precision } from "../labels"
import { Empty, Flag, Heading, Spinner, useSubmit } from "../ui"
import type { Charge } from "../types"
import { side, amount, decimal, thousandths, type Bill, type Line } from "./data"
import { MoreCharges, SelectGroup, type Picked } from "./select"

type Input = Pick<
  Line,
  "charge" | "number" | "version" | "item" | "amount" | "estimate" | "tax" | "note" | "reason"
> & { job: string }

function source(c: Charge): Input {
  return {
    charge: c.id,
    number: c.number,
    version: c.version,
    item: c.item,
    amount: c.amount,
    estimate: c.amount,
    tax: "0",
    note: "",
    reason: "",
    job: c.shipment_number,
  }
}
function previous(c: Line): Input {
  return { ...c, job: c.shipment.number }
}

function adjust(date: string, days: number) {
  const value = Date.parse(date + "T00:00:00Z")
  return Number.isFinite(value) ? new Date(value + 86400000 * days).toISOString().slice(0, 10) : ""
}

function Build({ seed, pick, back }: { seed?: Bill; pick?: Picked; back: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice, workspace } = useApp(),
    go = useNavigate()
  const group = seed || pick!.group,
    code = group.currency
  const [lines, setLines] = useState<Input[]>(() =>
    seed ? seed.lines.map(previous) : pick!.charges.map(source),
  )
  const [date, setDate] = useState(seed?.issue_on || day())
  const terms = pick?.group.terms
  const [due, setDue] = useState<string | null>(seed?.due_on || null)
  const [open, more] = useState(false)
  const [send, change] = useState(false)
  const ap = group.direction === "AP"
  const estimated = lines.reduce((v, l) => v + thousandths(l.estimate), 0n)
  const gross = lines.reduce((v, l) => v + thousandths(l.amount), 0n)
  const taxes = lines.reduce((v, l) => v + thousandths(l.tax), 0n)
  const jobs = new Set(lines.map((l) => l.job)).size
  const diff = lines.filter((l) => thousandths(l.amount) !== thousandths(l.estimate)).length
  const display = (v: bigint) => money(decimal(v), code)
  const save = useSubmit(async (form, key) => {
    const data = {
      ...Object.fromEntries(form),
      issue_on: date,
      submit: send,
      lines: lines.map(({ charge, version, amount, tax, note, reason }) => ({
        charge,
        version,
        amount,
        tax: tax || "0",
        note,
        reason,
      })),
    }
    const result = await api<Bill>(seed ? "bills/" + seed.id + "/edit" : "bills", {
      data,
      key,
      version: seed?.version,
    })
    refresh()
    notice(send ? t("已送交独立复核", "Sent for review") : t("账单草稿已保存", "Draft saved"))
    go("/bills/" + result.id, { replace: true })
  })
  const step = 10 ** -precision(code)
  const edit = (i: number, data: Partial<Input>) =>
    setLines((rows) => rows.map((l, j) => (i === j ? { ...l, ...data } : l)))
  const selected = lines.map((l) => l.charge)
  const restore = (seed?.lines || [])
    .filter((l) => !selected.includes(l.charge))
    .map((l) => ({
      key: l.charge,
      label: l.number + " · " + l.item,
      onClick: () => {
        if (lines.length < 100) setLines([...lines, previous(l)])
        more(false)
      },
    }))
  return (
    <div className="bill-page">
      <Heading
        title={seed ? t("修订账单", "Revise bill") + " · " + seed.number : t("核对账单", "Prepare bill")}
        subtitle={workspace.name + " · " + side(group.direction, t) + " / " + code}
        actions={
          !seed && (
            <button type="button" className="btn" onClick={back}>
              {t("重新选择", "Choose another")}
            </button>
          )
        }
      />
      <form className="stack" onSubmit={save.run}>
        {seed?.reason && <Flag danger>{seed.reason}</Flag>}
        {pick?.group.multiple_profiles && (
          <Flag danger>
            {t(
              "所选费用有不同的往来资料或地址，请核对编号、账期和开票地址。",
              "Different account details or sites. Verify identifiers, terms and billing address.",
            )}
          </Flag>
        )}
        {pick && pick.group.count > 100 && (
          <Flag>
            {t(
              "已带入最近 100 行，剩余费用请另行组单。",
              "Showing the latest 100 charges. Bill the remainder separately.",
            )}
          </Flag>
        )}
        <section className="card bill-fields">
          <div className="card-header">
            <h2>
              <span className={"bill-side " + group.direction}>{side(group.direction, t)}</span>
              {group.party}
            </h2>
            <small>
              {terms != null
                ? t("客户账期 " + terms + " 天", "Client terms · " + terms + " days")
                : t("按原始凭据填写", "Check against source")}
            </small>
          </div>
          <div className="bill-formgrid">
            <label>
              {ap ? t("供应商账单号", "Supplier reference") : t("对外账单号", "Document no.")}
              <input
                name="reference"
                defaultValue={seed?.reference}
                maxLength={100}
                placeholder={
                  ap ? t("送审前必填", "Required at review") : t("留空自动编号", "Auto if blank")
                }
                required={ap && send}
              />
            </label>
            <label>
              {t("账单日期", "Document date")}
              <input
                name="issue_on"
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                max={send ? day() : undefined}
                required
              />
            </label>
            <label>
              {t("到期日", "Due date")}
              <input
                name="due_on"
                type="date"
                value={due ?? (terms != null ? adjust(date, terms) : "")}
                min={date}
                required
                onChange={(e) => setDue(e.target.value)}
              />
            </label>
            <label>
              {t("对方税号", "Party tax ID")}
              <input name="tax_id" defaultValue={seed?.tax_id} maxLength={90} />
            </label>
            <label className="bill-wide">
              {t("对方地址", "Party address")}
              <input
                name="address"
                defaultValue={seed?.address ?? pick?.group.address}
                maxLength={400}
              />
            </label>
            <label className="bill-wide">
              {t("内部凭据", "Internal evidence")}
              <input
                name="evidence"
                maxLength={300}
                defaultValue={seed?.evidence}
                placeholder={
                  ap
                    ? t("供应商原单出处，送审前必填", "Supplier document, required for review")
                    : t("订单号、确认邮件等", "Order or agreement")
                }
                required={ap && send}
              />
            </label>
          </div>
        </section>
        <section className="card">
          <div className="card-header">
            <h2>
              {t("费用明细", "Charge lines")}{" "}
              <small>
                {jobs} {t("票", "jobs")} · {lines.length} / 100
              </small>
            </h2>
            <button
              type="button"
              className="btn tiny"
              disabled={lines.length >= 100}
              onClick={() => more(true)}
            >
              <Plus size={15} />
              {t("添加同组费用", "Add charges")}
            </button>
          </div>
          <p className="bill-note">
            {t(
              "从原费用带入含税金额。内含税按凭据填写，不再加到合计中。",
              "Gross includes tax. Record only the tax stated on the document.",
            )}
          </p>
          {!lines.length && <Empty>{t("请添加待结算的费用", "Add a charge to continue")}</Empty>}
          {lines.map((l, i) => {
            const delta = thousandths(l.amount) - thousandths(l.estimate)
            return (
              <div className="bill-line" key={l.charge}>
                <div className="bill-index">{i + 1}</div>
                <div className="bill-item">
                  <b>{l.item}</b>
                  <small>
                    {l.job} · {l.number}
                  </small>
                  <Link className="link" to={"/charges/" + l.charge} target="_blank" rel="noreferrer">
                    {t("预估", "Estimate")} {money(l.estimate, code)}
                  </Link>
                </div>
                <label>
                  {t("含税金额", "Gross")}
                  <input
                    name={"gross-" + i}
                    type="number"
                    step={step}
                    min={step}
                    value={l.amount}
                    required
                    onChange={(e) => edit(i, { amount: e.target.value })}
                  />
                </label>
                <label>
                  {t("其中税额", "Tax included")}
                  <input
                    name={"tax-" + i}
                    type="number"
                    step={step}
                    min={0}
                    max={l.amount || undefined}
                    value={l.tax}
                    onChange={(e) => edit(i, { tax: e.target.value })}
                  />
                </label>
                <label className="bill-line-note">
                  {t("对外说明", "Line note")}
                  <input
                    maxLength={300}
                    value={l.note}
                    onChange={(e) => edit(i, { note: e.target.value })}
                  />
                </label>
                <button
                  type="button"
                  className="icon"
                  title={t("移出账单", "Remove") + " · " + l.number}
                  onClick={() => setLines(lines.filter((_, k) => k !== i))}
                >
                  <Trash2 />
                </button>
                {(delta !== 0n || l.reason) && (
                  <div className="bill-variance">
                    <b>
                      {t("差额", "Variance")} {delta > 0n ? "+" : ""}
                      {display(delta)}
                    </b>
                    <input
                      name={"reason-" + i}
                      aria-label={t("调整原因", "Reason for change")}
                      value={l.reason}
                      onChange={(e) => edit(i, { reason: e.target.value })}
                      placeholder={t("内部调整原因，变动时必填", "Internal reason required for changes")}
                      maxLength={300}
                      required={delta !== 0n}
                    />
                  </div>
                )}
              </div>
            )
          })}
          <div className="bill-recap">
            <label>
              {t("账单附注", "Customer-facing notes")}
              <textarea
                rows={3}
                name="memo"
                maxLength={1600}
                defaultValue={seed?.memo}
                placeholder={t(
                  "结算条款、收款说明等，将显示在业务账单上",
                  "Terms and instructions shown on the bill",
                )}
              />
            </label>
            <dl>
              {[
                [t("未税金额", "Net"), display(gross - taxes)],
                [t("其中内含税", "Included tax"), display(taxes)],
                [t("较预估", "Variance") + " · " + diff, display(gross - estimated)],
                [t("价税合计", "Gross"), amount(decimal(gross), code)],
              ].map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
        <div className="bill-commit card">
          {save.error && <Flag danger>{save.error}</Flag>}
          <div className="actions">
            <label>
              <input type="checkbox" checked={send} onChange={(e) => change(e.target.checked)} />
              {t("保存后送交他人复核", "Submit to another reviewer")}
            </label>
            <Link className="btn" to={seed ? "/bills/" + seed.id : "/bills"}>
              {t("取消", "Cancel")}
            </Link>
            <button type="submit" className="btn primary" disabled={save.busy || !lines.length}>
              {save.busy ? <Spinner /> : send ? <ArrowRight size={16} /> : <FileCheck2 size={16} />}
              {send ? t("保存并送审", "Save & submit") : t("保存草稿", "Save draft")}
            </button>
          </div>
        </div>
      </form>
      {open && (
        <MoreCharges
          group={group}
          selected={selected}
          restore={restore}
          close={() => more(false)}
          add={(items) => setLines([...lines, ...items.map(source)])}
        />
      )}
    </div>
  )
}

export function Composer({ seed }: { seed?: Bill }) {
  const [pick, choose] = useState<Picked>()
  if (!seed && !pick) return <SelectGroup choose={choose} />
  return <Build seed={seed} pick={pick} back={() => choose(undefined)} />
}
