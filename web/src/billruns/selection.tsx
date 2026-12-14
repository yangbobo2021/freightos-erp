// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ChevronRight, FileCheck2 } from "lucide-react"
import { useLang } from "../api"
import { amount, decimal, thousandths } from "../billing/data"
import { precision, type T } from "../labels"
import { Flag } from "../ui"
import { Fee, Job, Party, Totals } from "./widgets"
import { Preview } from "./preview"
import type { Blocked, Candidates, Selection } from "./data"

export function reason(t: T, why: string) {
  const whyText: Record<string, [string, string]> = {
    ineligible: ["请核实单票进度和费用录入日", "Check the job stage and charge date"],
    source: ["由专门核对单办理", "Handled by the source record"],
    unlisted: ["没有同名往来档案", "No matching party profile"],
    inactive: ["往来档案已停用", "Party profile is inactive"],
    identity: ["往来身份与费用记录不符", "Party identity has changed"],
    unlinked: ["请在费用上指定结算档案", "Link the billing party on the charge"],
    site: ["地址已停用或归属变化", "Address inactive or reassigned"],
    purpose: ["地址未指定账单用途", "This location is not a billing address"],
    length: ["账单地址超过 400 字符", "Billing address exceeds 400 characters"],
    terms: ["登记资料、账期或地址已变化", "Registration, terms or address changed"],
  }
  return whyText[why] ? t(...whyText[why]) : t("请核对费用来源", "Check charge source")
}
export function Excluded({ rows }: { rows: Blocked[] }) {
  const { t } = useLang()
  if (!rows.length) return null
  return (
    <details className="run-excluded card">
      <summary>
        {t("需核实", "Needs attention")} · {rows.length}{" "}
        <span>{t("本页以下项目不能批量制单", "Excluded from this page’s selection")}</span>
      </summary>
      {rows.map((r) => (
        <div key={r.id} className="run-exception">
          <div>
            <strong>{r.party}</strong>
            <small>{amount(r.amount, r.currency)}</small>
          </div>
          <Fee row={r} />
          <Job row={r} />
          <div>
            {reason(t, r.reason)}
            {r.source && (
              <Link to={r.source.link} className="link" target="_blank" rel="noreferrer">
                {r.source.number}
              </Link>
            )}
          </div>
        </div>
      ))}
    </details>
  )
}

function Toggle({
  ids,
  selected,
  change,
  name,
}: {
  ids: number[]
  selected: Set<number>
  change: (ids: number[], on: boolean) => void
  name: string
}) {
  const n = ids.filter((id) => selected.has(id)).length
  return (
    <input
      type="checkbox"
      ref={(node) => {
        if (node) node.indeterminate = n > 0 && n < ids.length
      }}
      aria-label={name}
      checked={n > 0 && n === ids.length}
      onChange={(e) => change(ids, e.currentTarget.checked)}
    />
  )
}

export function Pick({ page: d }: { page: Candidates }) {
  const { t } = useLang()
  const [selected, pick] = useState(() => new Set<number>())
  const [tax, apply] = useState<Record<number, string>>({})
  const [plan, preview] = useState<Selection>()
  const change = (ids: number[], on: boolean) => {
    const next = new Set(selected)
    for (const id of ids)
      if (on) next.add(id)
      else next.delete(id)
    pick(next)
  }
  const totals: Record<string, bigint> = {}
  const issues = new Set<number>()
  const all: number[] = []
  let bills = 0
  for (const group of d.documents) {
    let included = false
    for (const row of group.rows) {
      all.push(row.id)
      if (!selected.has(row.id)) continue
      const v = tax[row.id]?.trim() || "0",
        c = group.currency
      const cents = thousandths(row.amount)
      if (
        !/^\d+(?:\.\d{1,3})?$/.test(v) ||
        thousandths(v) > cents ||
        thousandths(v) % 10n ** BigInt(3 - precision(c)) !== 0n
      )
        issues.add(row.id)
      totals[c] = (totals[c] || 0n) + cents
      included = true
    }
    if (included) bills++
  }
  const values = Object.entries(totals)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([currency, v]) => ({ currency, amount: decimal(v, precision(currency)) }))
  const disabled = !selected.size || issues.size > 0 || bills > 30
  const propose = (submit: boolean) =>
    preview({
      scope: d.scope,
      token: d.token,
      submit,
      items: all.filter((id) => selected.has(id)).map((id) => ({ id, tax: tax[id]?.trim() || "0" })),
    })
  return (
    <div className="run-picked stack">
      <div className="run-selection card">
        <div className="run-choose">
          <label className="check">
            <Toggle
              ids={all}
              selected={selected}
              change={change}
              name={t("全选本页可用费用", "Select all available charges on this page")}
            />
            {t("全选本页", "Select page")}
          </label>
          <span>
            {t("已选", "Selected")} <strong>{selected.size}</strong> / {all.length} {t("笔", "lines")} ·{" "}
            <strong>{bills}</strong> {t("张账单", "bills")}
          </span>
          {selected.size > 0 && <Totals values={values} />}
        </div>
        <div className="actions">
          <button className="btn" onClick={() => propose(false)} disabled={disabled}>
            {t("预览草稿", "Preview drafts")}
          </button>
          <button className="btn primary" onClick={() => propose(true)} disabled={disabled}>
            <FileCheck2 size={16} />
            {t("预览并送审", "Preview for review")}
          </button>
        </div>
        {issues.size > 0 && (
          <Flag danger>
            {t(
              "请检查标记的内含税，金额须符合币种小数位且不能超过应收。",
              "Check highlighted taxes. Use currency precision and stay within the gross charge.",
            )}
          </Flag>
        )}
        {bills > 30 && (
          <Flag danger>
            {t(
              "一次最多准备 30 张账单，请减少所选费用。",
              "Select charges for up to 30 bills at a time.",
            )}
          </Flag>
        )}
      </div>
      <p className="run-tip">
        {t(
          "按预估含税金额制单。内含税留空按零计算，请按凭据核对。需调整金额时，先生成草稿再逐张修改。",
          "Bills use the estimated gross. Blank included tax counts as zero. Verify it against supporting documents. For adjustments, prepare drafts and edit each bill.",
        )}
      </p>
      {d.documents.map((g, i) => (
        <section key={g.key} className="run-group card">
          <div className="card-header">
            <label className="check">
              <Toggle
                ids={g.rows.map((r) => r.id)}
                selected={selected}
                change={change}
                name={t("选择整张", "Select bill") + " " + (i + 1) + " · " + g.party + " " + g.currency}
              />
              <Party row={g} />
            </label>
            <div className="run-value">
              <strong>{amount(g.amount, g.currency)}</strong>
              <small>
                {t("全组", "Group")} · {g.rows.length} {t("笔", "lines")}
              </small>
            </div>
          </div>
          {g.rows.map((r) => {
            const on = selected.has(r.id)
            return (
              <div key={r.id} className={"run-line" + (on ? " picked" : "")}>
                <input
                  type="checkbox"
                  checked={on}
                  aria-label={t("选择费用", "Select charge") + " " + r.number}
                  onChange={(e) => change([r.id], e.currentTarget.checked)}
                />
                <Job row={r} />
                <Fee row={r} />
                <div className="run-value">
                  <strong>{amount(r.amount, g.currency)}</strong>
                  <label>
                    {t("内含税", "Tax incl.")}
                    <input
                      aria-label={t("内含税额", "Included tax") + " " + r.number}
                      value={tax[r.id] || ""}
                      inputMode="decimal"
                      aria-invalid={issues.has(r.id)}
                      maxLength={18}
                      placeholder="0"
                      onChange={(e) => apply({ ...tax, [r.id]: e.currentTarget.value })}
                      disabled={!on}
                    />
                  </label>
                </div>
              </div>
            )
          })}
        </section>
      ))}
      {plan && <Preview input={plan} close={() => preview(undefined)} />}
      {selected.size > 0 && (
        <div className="actions run-end">
          <button className="btn" onClick={() => propose(false)} disabled={disabled}>
            {t("检查所选草稿", "Check draft selection")}
          </button>
          <button className="btn primary" onClick={() => propose(true)} disabled={disabled}>
            {t("核对所选并送审", "Check selection for review")} <ChevronRight size={16} />
          </button>
        </div>
      )}
    </div>
  )
}
