// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Check, ChevronLeft, Sparkles } from "lucide-react"
import { useApp, useLang } from "../api"
import { finance, money, timestamp } from "../labels"
import { Flag, FormFooter, Modal, Spinner, useSubmit } from "../ui"
import { decimal, thousandths } from "../billing/data"
import { factors, why, names, type Source, type CreditFee, type Proposal, type Correction } from "./data"

type Vote = "approve" | "reject" | "withdraw"

export function CreditMatch({
  packet,
  plan,
  back,
  focus,
}: {
  packet: Source
  plan: Proposal
  back: () => void
  focus: (n?: number | null) => void
}) {
  const { t } = useLang()
  const { api, notice, refresh } = useApp()
  const [choices, set] = useState(plan.rows.map((row) => String(row.proposed || "")))
  const [notes, write] = useState<Record<number, string>>({})
  const bills = plan.originals!
  const doc = plan.document
  const unit = doc.currency
  const fees = new Map(bills.flatMap((b) => b.charges.map((c) => [String(c.id), c] as const)))
  const chosen = choices.map((k) => fees.get(k))
  const touched = new Map<number, { charge: CreditFee; amount: bigint; tax: bigint; count: number }>()
  chosen.forEach((c, i) => {
    if (!c) return
    const group = touched.get(c.id) || { charge: c, amount: 0n, tax: 0n, count: 0 }
    group.amount += thousandths(doc.lines[i].amount)
    group.tax += thousandths(doc.lines[i].tax)
    group.count += 1
    touched.set(c.id, group)
  })
  const valid = (r: { charge: CreditFee; amount: bigint; tax: bigint }) =>
    r.amount <= thousandths(r.charge.available) &&
    r.tax <= thousandths(r.charge.included_tax) &&
    thousandths(r.charge.estimate) - r.amount >= thousandths(r.charge.included_tax) - r.tax
  const ready = chosen.every(Boolean) && [...touched.values()].every(valid)
  const save = useSubmit(async (form, key) => {
    if (!ready) throw Error(t("请核对每行余额与税额", "Check open balances and tax on all lines"))
    await api("payables/" + packet.id + "/submit", {
      version: packet.version,
      key,
      data: {
        document: doc,
        snapshot: plan.snapshot,
        evidence: form.get("evidence"),
        choices: chosen.map((c, i) => ({ charge: c!.id, version: c!.version, reason: notes[i] || "" })),
      },
    })
    notice(t("已提交整份贷项，等待独立复核", "Submitted for separate review"))
    refresh()
  })
  const value = (v: bigint) => money(decimal(v), unit)
  return (
    <section className="card ap-match">
      <div className="card-header">
        <h2>
          <Sparkles size={16} />
          {t("核对贷项匹配", "Check credit matches")}
        </h2>
        <button className="link" onClick={back}>
          <ChevronLeft size={15} />
          {t("返回原单", "Edit source")}
        </button>
      </div>
      <div className="ap-match-summary">
        <b>{doc.vendor}</b>
        <span>{doc.reference}</span>
        <strong>
          −{unit} {money(doc.total, unit)}
        </strong>
      </div>
      <div className="ap-explain">
        {doc.issue_on} · {bills.length} {t("张原账单", "original bills")} · {t("内含税", "Included tax")}{" "}
        {money(doc.tax_total, unit)}
        {!!plan.amended.length && (
          <p>
            {t("原件修订", "Edited")} · {plan.amended.map((k) => names(t)[k]).join(" / ")}
          </p>
        )}
      </div>
      <form onSubmit={save.run}>
        {plan.rows.map((row, i) => {
          const source = doc.lines[i],
            fee = chosen[i]
          const proof = row.options.find((x) => x.id === fee?.id)
          const b = bills.find((b) => b.id === row.bill)!
          const group = fee ? touched.get(fee.id) : null
          const amount = thousandths(source.amount)
          const reason = fee && (fee.id !== row.proposed || group!.count > 1)
          return (
            <section
              className="ap-pair ap-credit-line"
              key={i}
              onFocus={() => focus(packet.extracted.lines[i]?.source)}
            >
              <div className="ap-title">
                <b>
                  {i + 1}. {source.item}
                </b>
                <span className={"ap-chip " + (row.proposed ? "matched" : "")}>
                  {row.proposed ? t("建议匹配", "Suggested") : why(t)[row.reason]}
                </span>
              </div>
              <div className="ap-note">
                <Link className="link" target="_blank" to={"/bills/" + b.id}>
                  {t("原单", "Bill")} {b.reference} ↗
                </Link>{" "}
                · {b.issue_on} · {source.ref}
              </div>
              <div className="ap-compare">
                <div>
                  <small>{t("本行冲减", "Credit")}</small>
                  <b>{money(source.amount, unit)}</b>
                </div>
                <div>
                  <small>{t("未结", "Open")}</small>
                  <b>{fee ? money(fee.available, unit) : "—"}</b>
                </div>
                <div>
                  <small>{t("合并冲减后未结", "Open after all credits")}</small>
                  <b className={group && !valid(group) ? "ap-risk" : ""}>
                    {group ? value(thousandths(group.charge.available) - group.amount) : "—"}
                  </b>
                </div>
              </div>
              <label>
                {t("对应费用", "Original charge")}
                <select
                  name={"note-" + i}
                  required
                  value={choices[i]}
                  onChange={(e) => {
                    set(choices.map((x, j) => (i === j ? e.target.value : x)))
                    write({ ...notes, [i]: "" })
                  }}
                >
                  <option value="">{t("选择原账单中的费用", "Choose a billed charge")}</option>
                  {b.charges.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.job} · {c.number} · {c.item} · {money(c.available, unit)}
                    </option>
                  ))}
                </select>
              </label>
              {fee && (
                <p className="ap-note">
                  <Link className="link" to={"/charges/" + fee.id} target="_blank">
                    {fee.number} ↗
                  </Link>
                  {" · "}
                  {t("费用金额", "Charge")} {money(fee.estimate, unit)} · {t("已核销", "Settled")}{" "}
                  {money(fee.paid, unit)} · {t("冲减税额", "Tax credit")} {money(source.tax, unit)} /{" "}
                  {money(fee.included_tax, unit)}
                </p>
              )}
              {proof && (
                <p className="ap-note">
                  {t("匹配依据", "Matched by")} · {proof.factors.map((k) => factors(t)[k]).join(" / ")}
                </p>
              )}
              {group && !valid(group) && (
                <Flag danger>
                  {t(
                    "合并后的冲减超出未结、税额或未税余额。",
                    "Combined credits exceed the open, tax or net balance.",
                  )}
                </Flag>
              )}
              {reason && (
                <label>
                  {t("手选或合并依据", "Reason for manual or combined allocation")}
                  <input
                    required
                    maxLength={300}
                    name={"reason-" + i}
                    value={notes[i] || ""}
                    onChange={(e) => write({ ...notes, [i]: e.target.value })}
                  />
                </label>
              )}
              {amount === 0n && <Flag danger>{t("请复核金额", "Verify the amount")}</Flag>}
            </section>
          )
        })}
        <div className="card-body stack">
          <label>
            {t("冲减原因与原始依据", "Credit reason and evidence")}
            <textarea name="evidence" rows={2} required maxLength={300} />
          </label>
          <small>
            {t(
              "送审后暂停所有涉及账单的核销，另一人整批批准后才冲减余额。",
              "Pending review holds settlement on all affected bills. A different reviewer approves the entire credit.",
            )}
          </small>
          {save.error && <Flag danger>{save.error}</Flag>}
          <div className="actions">
            <button type="button" className="btn" onClick={back}>
              {t("返回修改", "Edit fields")}
            </button>
            <button className="btn primary" type="submit" disabled={!ready || save.busy}>
              {save.busy ? <Spinner /> : <Check size={15} />}
              {t("提交整份贷项复核", "Submit full credit")}
            </button>
          </div>
        </div>
      </form>
    </section>
  )
}

function Decision({ packet: x, note: n }: { packet: Source; note: Correction }) {
  const { t } = useLang()
  const { workspace, user, api, refresh, notice } = useApp()
  const [decision, set] = useState<Vote>()
  const labels = {
    approve: t("批准整份贷项", "Approve full credit"),
    reject: t("退回贷项", "Return credit"),
    withdraw: t("撤回贷项", "Withdraw credit"),
  }
  const save = useSubmit(async (form, key) => {
    await api("payables/" + x.id + "/decide", {
      version: x.version,
      key,
      data: { decision, reason: form.get("reason") },
    })
    set(undefined)
    refresh()
    notice(t("贷项处理结果已记录", "Credit decision recorded"))
  })
  if (n.state !== "pending" || !finance.includes(workspace.role)) return null
  return (
    <div className="card-body">
      <div className="actions">
        {n.actor === user.username ? (
          <button className="btn" onClick={() => set("withdraw")}>
            {labels.withdraw}
          </button>
        ) : (
          <>
            <button className="btn" onClick={() => set("reject")}>
              {labels.reject}
            </button>
            <button className="btn primary" onClick={() => set("approve")}>
              {labels.approve}
            </button>
          </>
        )}
      </div>
      {decision && (
        <Modal title={labels[decision]} locked={save.busy} close={() => set(undefined)}>
          <form onSubmit={save.run}>
            <div className="modal-body stack">
              <b>
                {n.checked.vendor} · {n.checked.reference}
              </b>
              <p>
                {n.parts.length} {t("张原账单", "bills")} · {t("冲减合计", "Total credit")}{" "}
                {n.checked.currency} {money(n.checked.total, n.checked.currency)}
              </p>
              <label>
                {t("处理依据", "Decision evidence")}
                <textarea name="reason" required maxLength={300} />
              </label>
            </div>
            <FormFooter
              close={() => set(undefined)}
              busy={save.busy}
              error={save.error}
              submit={t("确认处理", "Confirm decision")}
            />
          </form>
        </Modal>
      )}
    </div>
  )
}

export function NoteHistory({ packet: x }: { packet: Source }) {
  const { t } = useLang()
  const status = {
    pending: t("等待独立复核", "Awaiting review"),
    approved: t("已冲减", "Posted"),
    rejected: t("已退回", "Returned"),
    withdrawn: t("已撤回", "Withdrawn"),
  }
  return (
    <>
      {x.corrections.map((n) => {
        const d = n.checked,
          c = d.currency
        return (
          <section key={n.id} className="card ap-credit">
            <div className="card-header">
              <h2>
                {d.reference} · {status[n.state]}
              </h2>
              <small>
                {n.actor} · {timestamp(n.created_at)}
              </small>
            </div>
            <div className="ap-match-summary">
              <b>{d.vendor}</b>
              <span>{d.issue_on}</span>
              <strong>
                −{c} {money(d.total, c)}
              </strong>
            </div>
            <div className="ap-explain">
              {t("内含税", "Included tax")} {money(d.tax_total, c)} · {n.evidence}
              {n.amended.length > 0 && (
                <p>
                  {t("人工修订", "Revised")} · {n.amended.map((k) => names(t)[k]).join(" / ")}
                </p>
              )}
            </div>
            {n.items.map((a, i) => (
              <div className="ap-review" key={i}>
                <div>
                  <b>
                    {a.invoice} · {d.lines[i].item}
                  </b>
                  <small>
                    {d.lines[i].ref} · −{money(d.lines[i].amount, c)}
                  </small>
                </div>
                <div>
                  <Link to={"/charges/" + a.charge} className="link">
                    {a.number} · {a.job}
                  </Link>
                  <small>
                    {a.accepted ? t("采纳建议", "Accepted") : t("手工匹配", "Manual")} · {a.item}
                  </small>
                </div>
                {a.reason && <p>{a.reason}</p>}
              </div>
            ))}
            {n.parts.map((part) => (
              <div className="ap-part" key={part.bill}>
                <Link to={"/bills/" + part.bill} className="link">
                  {part.number} · {n.items.find((a) => a.bill === part.bill)?.invoice} ↗
                </Link>{" "}
                · {part.kind === "reverse" ? t("整单冲销", "Reverse bill") : t("部分折让", "Reduction")}
                {part.changes.map((l) => (
                  <div key={l.charge}>
                    <b>
                      {l.number} · {money(l.before, c)} − {money(l.amount, c)} → {money(l.after, c)}
                    </b>
                    <small>
                      {t("税额冲减", "Tax credit")} {money(l.tax, c)} · {t("已核销", "Settled")}{" "}
                      {money(l.paid, c)} · {t("冲减后未结", "New open")}{" "}
                      {money(decimal(thousandths(l.after) - thousandths(l.paid)), c)}
                    </small>
                  </div>
                ))}
              </div>
            ))}
            {n.reason && (
              <p className="ap-explain">
                {n.reviewer} · {n.reason}
              </p>
            )}
            <Decision packet={x} note={n} />
          </section>
        )
      })}
    </>
  )
}
