// SPDX-FileCopyrightText: 2026 yangbobo2021
import { paperText, type PaperLanguage } from "../paper-language"
import { useState } from "react"
import { Link } from "react-router-dom"
import { Printer, ArrowRight } from "lucide-react"
import { useApp, useLang } from "../api"
import { day, finance, money, precision, type T } from "../labels"
import { Flag, FormFooter, Modal, useSubmit } from "../ui"
import { amount, decimal, thousandths, type Bill, type Credit } from "./data"

const types = (t: T) => ({
  reduce: t("部分折让", "Partial credit"),
  reverse: t("整单冲销", "Reverse bill"),
  replace: t("冲销并重新制单", "Reverse & rebill"),
})
const statuses = (t: T) => ({
  pending: t("更正待审", "Pending approval"),
  approved: t("已批准", "Approved"),
  rejected: t("已驳回", "Rejected"),
  withdrawn: t("已撤回", "Withdrawn"),
})

export function Correct({ bill: b, close }: { bill: Bill; close: () => void }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp()
  const [type, choose] = useState<Credit["kind"]>("reduce")
  const [gross, change] = useState<Record<number, string>>({})
  const [tax, adjust] = useState<Record<number, string>>({})
  const entries = b.lines.filter((x) => Number(x.balance) > 0)
  const total =
    type === "reduce"
      ? decimal(entries.reduce((sum, x) => sum + thousandths(gross[x.charge] || "0"), 0n))
      : b.balance
  const scale = 10 ** -precision(b.currency)
  const save = useSubmit(async (d, key) => {
    const items =
      type === "reduce"
        ? entries
            .filter((v) => thousandths(gross[v.charge] || "0") || thousandths(tax[v.charge] || "0"))
            .map((v) => ({
              charge: v.charge,
              amount: gross[v.charge] || "0",
              tax: tax[v.charge] || "0",
            }))
        : []
    await api("bills/" + b.id + "/credit", {
      data: { ...Object.fromEntries(d), items, kind: type },
      key,
      version: b.version,
    })
    notice(t("已送审，核销暂停", "Submitted. Payment on hold."))
    refresh()
    close()
  })
  return (
    <Modal title={t("申请更正", "Request credit")} size="large" close={close} locked={save.busy}>
      <form onSubmit={save.run}>
        <div className="modal-body stack">
          <Flag>
            {b.reference} · {b.party} · {t("更正金额", "Credit")} {amount(total, b.currency)}
          </Flag>
          <div className="form-grid">
            <label>
              {t("更正方式", "Action")}
              <select value={type} onChange={(e) => choose(e.target.value as Credit["kind"])}>
                {Object.entries(types(t)).map(([k, v]) => (
                  <option key={k} value={k} disabled={!!Number(b.paid) && k !== "reduce"}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("更正日期", "Credit date")}
              <input
                type="date"
                name="issued_on"
                required
                min={b.issue_on}
                max={day()}
                defaultValue={day()}
              />
            </label>
          </div>
          {type === "reduce" ? (
            <>
              <div className="bill-reductions">
                {entries.map((l) => {
                  const left =
                    thousandths(l.tax) -
                    b.credits
                      .filter((c) => c.state === "approved")
                      .flatMap((c) => c.items)
                      .filter((i) => i.charge === l.charge)
                      .reduce((v, i) => v + thousandths(i.tax), 0n)
                  return (
                    <div key={l.charge}>
                      <div>
                        <b>{l.item}</b>
                        <small>
                          {l.number} · {t("未结", "Due")} {money(l.balance, b.currency)} ·{" "}
                          {t("余税", "Tax left")} {money(decimal(left), b.currency)}
                        </small>
                      </div>
                      <label>
                        {t("折让金额", "Credit")}
                        <input
                          name={"credit-" + l.sequence}
                          type="number"
                          min={0}
                          max={l.balance}
                          step={scale}
                          value={gross[l.charge] || ""}
                          onChange={(e) => change({ ...gross, [l.charge]: e.target.value })}
                        />
                      </label>
                      <label>
                        {t("折让中税额", "Included tax")}
                        <input
                          name={"tax-" + l.sequence}
                          type="number"
                          min={0}
                          max={decimal(left)}
                          step={scale}
                          value={tax[l.charge] || ""}
                          onChange={(e) => adjust({ ...tax, [l.charge]: e.target.value })}
                        />
                      </label>
                    </div>
                  )
                })}
              </div>
              {Number(b.paid) > 0 && (
                <small>
                  {t("整单冲销前需先冲回有效核销。", "Reverse payments before a full reversal.")}
                </small>
              )}
            </>
          ) : (
            <Flag danger>
              {type === "replace"
                ? t(
                    "批准后冲销全部有效费用，并将原行重新带回待组单费用。",
                    "Reverse all remaining charges and return them to the unbilled queue.",
                  )
                : t(
                    "批准后冲销全部有效费用，保留原始账单和核销记录。",
                    "Reverse all remaining charges and retain the original bill.",
                  )}
            </Flag>
          )}
          <div className="form-grid">
            <label>
              {t("更正单号", "Credit reference")}
              <input name="reference" required maxLength={100} />
            </label>
            <label>
              {t("内部凭据", "Internal evidence")}
              <input name="evidence" required maxLength={300} />
            </label>
          </div>
          <label>
            {t("更正原因", "Reason")}
            <textarea name="reason" rows={2} maxLength={300} required />
          </label>
        </div>
        <FormFooter
          busy={save.busy}
          error={save.error}
          close={close}
          submit={t("提交更正", "Submit credit")}
        />
      </form>
    </Modal>
  )
}

export function Credits({ bill: b }: { bill: Bill }) {
  const { t } = useLang(),
    { user, workspace, api, notice, refresh } = useApp()
  const decisions = {
    approve: t("批准更正", "Approve credit"),
    reject: t("驳回更正", "Reject credit"),
    withdraw: t("撤回申请", "Withdraw"),
  }
  const [vote, set] = useState<keyof typeof decisions>()
  const save = useSubmit(async (d, key) => {
    await api("bills/" + b.id + "/decide", {
      data: { decision: vote, reason: d.get("reason") },
      key,
      version: b.version,
    })
    notice(t("更正记录已更新", "Credit decision recorded"))
    refresh()
    set(undefined)
  })
  if (!b.credits.length) return null
  const can = finance.includes(workspace.role)
  return (
    <section className="card">
      <div className="card-header">
        <h2>{t("更正记录", "Credits")}</h2>
      </div>
      {b.credits.map((x) => (
        <div className="bill-credit" key={x.id}>
          <div className="bill-event">
            <div>
              <b>{x.reference}</b>
              <small>
                {x.number} · {x.issued_on}
              </small>
            </div>
            <div>
              <b>
                {types(t)[x.kind]} · {statuses(t)[x.state]}
              </b>
              <p>{x.reason}</p>
              <small>
                {x.prepared} · {x.evidence}
              </small>
              {x.decision && (
                <small>
                  {x.reviewed} · {x.decision}
                </small>
              )}
            </div>
            <div className="numeric">
              <b>−{amount(x.amount, b.currency)}</b>
              <small>
                {t("内含税", "Tax")} {money(x.tax, b.currency)}
              </small>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("单票和费用", "Job and charge")}</th>
                  <th className="numeric">{t("调整前", "Before")}</th>
                  <th className="numeric">{t("冲减", "Credit")}</th>
                  <th className="numeric">{t("调整后", "After")}</th>
                </tr>
              </thead>
              <tbody>
                {x.items.map((l) => (
                  <tr key={l.charge}>
                    <td>
                      {l.job} · {l.item}
                      <small>{l.number}</small>
                      {l.replacement && (
                        <Link className="link" to={"/charges/" + l.replacement}>
                          → {l.replacement_number}
                        </Link>
                      )}
                    </td>
                    {[l.before, l.amount, l.after].map((v, i) => (
                      <td key={i} className="numeric">
                        {money(v, b.currency)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {x.source && (can || workspace.role === "auditor") && (
            <div className="card-body">
              <Link className="btn" to={"/payables/" + x.source}>
                {x.state === "pending"
                  ? t("核对并处理整份贷项", "Review full supplier credit")
                  : t("查看贷项原件", "Open supplier credit")}{" "}
                <ArrowRight aria-hidden="true" size={14} />
              </Link>
            </div>
          )}
          {(x.state === "approved" || (x.state === "pending" && !x.source && !b.gateway && can)) && (
            <div className="card-header">
              {x.state === "approved" ? (
                <Link className="btn" to={"?credit=" + x.id}>
                  <Printer size={15} />
                  {t("查看更正单", "View credit")}
                </Link>
              ) : x.prepared === user.username ? (
                <button className="btn" onClick={() => set("withdraw")}>
                  {decisions.withdraw}
                </button>
              ) : (
                <>
                  <button className="btn" onClick={() => set("reject")}>
                    {decisions.reject}
                  </button>
                  <button className="btn primary" onClick={() => set("approve")}>
                    {decisions.approve}
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      ))}
      {vote && (
        <Modal title={decisions[vote]} close={() => set(undefined)} locked={save.busy}>
          <form onSubmit={save.run}>
            <div className="modal-body stack">
              <b>
                {b.reference} · {b.party}
              </b>
              <label>
                {t("复核意见或依据", "Decision and evidence")}
                <textarea name="reason" maxLength={300} required rows={3} />
              </label>
            </div>
            <FormFooter
              busy={save.busy}
              error={save.error}
              close={() => set(undefined)}
              submit={decisions[vote]}
            />
          </form>
        </Modal>
      )}
    </section>
  )
}

export function CreditPaper({ b, x, language }: { b: Bill; x: Credit; language: PaperLanguage }) {
  const text = paperText(language)
  return (
    <article className="credit-paper sheet bill-paper" lang={language === "dual" ? undefined : language}>
      <header>
        <div>
          <b>{b.office.name}</b>
          <h1>{language === "en" ? "Freight credit note" : "运费更正单"}</h1>
          {language === "dual" && <p>Freight credit note</p>}
        </div>
        <b>{x.reference}</b>
      </header>
      <div className="bill-paper-date">
        <span>{b.party}</span>
        <span>
          {text("原单", "Bill")} {b.reference}
        </span>
        <span>{x.issued_on}</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>{text("单票", "Job")}</th>
            <th>{text("费用", "Item")}</th>
            <th>{text("折让", "Credit")}</th>
            <th>{text("税额", "Tax")}</th>
            <th>{text("剩余", "Revised")}</th>
          </tr>
        </thead>
        <tbody>
          {x.items.map((l) => (
            <tr key={l.charge}>
              <td>{l.job}</td>
              <td>{l.item}</td>
              {[l.amount, l.tax, l.after].map((v, i) => (
                <td key={i}>{money(v, b.currency)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="bill-paper-sum">
        <strong>
          {text("原账单冲减", "Credit")} {amount(x.amount, b.currency)}
        </strong>
      </div>
      <footer>
        {text(
          "本单用于更正业务结算记录。法定税务凭证另行出具。",
          "For freight reconciliation. Any required tax document is issued separately.",
          true,
        )}
      </footer>
    </article>
  )
}
