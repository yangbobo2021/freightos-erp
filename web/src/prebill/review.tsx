// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, CalendarClock, FileStack, NotebookPen } from "lucide-react"
import { useLang } from "../api"
import type { Brief } from "../decisions"
import { amount, decimal, states, thousandths } from "../billing/data"
import { precision, type T } from "../labels"
import { reason } from "../billruns/selection"
import { Totals } from "../billruns/widgets"
import { Preview, type FromAdvice } from "../billruns/preview"
import { Card } from "../panels"
import { Flag } from "../ui"
import type { Analysis, Entry } from "./data"

export const methodName = (t: T, k: string) =>
  k === "observed"
    ? t("按各户建议", "Per account guidance")
    : k === "job"
      ? t("每票单开", "Separate jobs")
      : t("同户合开", "Combine by payer")

function Source({ r }: { r: Entry }) {
  const { t } = useLang(),
    j = r.shipment
  return (
    <div className="ar-ref">
      <Link target="_blank" rel="noreferrer" className="link" to={"/charges/" + r.id}>
        {r.number} · {r.item}
      </Link>
      <div>
        <Link
          target="_blank"
          rel="noreferrer"
          className="link"
          to={"/shipments/" + j.id + "?tab=charges"}
        >
          {j.number}
        </Link>
        {j.origin && (
          <span>
            {" "}
            · {j.origin} → {j.destination}
          </span>
        )}
      </div>
      {(j.house || j.master || j.reference) && (
        <small>
          {Array.from(new Set([j.house, j.master, j.reference].filter(Boolean))).join(" · ")}
        </small>
      )}
      <small>
        {t("签收", "Delivered")} {r.delivered} · {r.days} {t("天", "days")}
      </small>
      {r.delta != null && r.delta > 0 && (
        <small className="ar-slower">
          <CalendarClock size={13} />
          {t("已超过同户历史中位数", "Above account median by")} {r.delta} {t("天", "days")}
        </small>
      )}
    </div>
  )
}

export function Exceptions({ data: d }: { data: Analysis }) {
  const { t } = useLang()
  const rows = d.items.filter((r) => r.account === undefined)
  if (!rows.length) return null
  return (
    <Card
      title={
        <>
          <NotebookPen size={16} />
          {t("回原记录办理", "Follow existing records")} · {rows.length}
        </>
      }
      flush
    >
      <p className="ar-help">
        {t(
          "以下费用已有关联账单或资料待核，不纳入本次制单。",
          "These charges are already reserved or need verification. They are excluded from new drafts.",
        )}
      </p>
      {rows.map((r) => (
        <div className="ar-prior" key={r.id}>
          <Source r={r} />
          <div>
            <b>{r.party}</b>
            <small>{amount(r.amount, r.currency)}</small>
          </div>
          <div>
            {r.bill ? (
              <>
                <Link className="link" to={"/bills/" + r.bill.id}>
                  {r.bill.number} · V{r.bill.edition} <ArrowRight size={13} />
                </Link>
                <small>
                  {states(t)[r.phase]} · {r.bill.preparer}
                </small>
                {r.amount !== r.bill.proposed && (
                  <small>
                    {t("拟开", "Proposed")} {amount(r.bill.proposed, r.currency)}
                  </small>
                )}
              </>
            ) : (
              <>
                <span>{reason(t, r.blocked || "")}</span>
                {r.source?.link ? (
                  <Link className="link" to={r.source.link}>
                    {r.source.number}
                  </Link>
                ) : (
                  <Link className="link" to={"/charges/" + r.id}>
                    {t("核对费用", "Check charge")}
                  </Link>
                )}
              </>
            )}
          </div>
        </div>
      ))}
    </Card>
  )
}

export function Preparation({ row, data: d, active }: { row: Brief; data: Analysis; active: boolean }) {
  const { t } = useLang()
  const [method, choose] = useState(row.action || d.actions[0].key)
  const [deferred, hold] = useState<Set<number>>(() => new Set())
  const [tax, input] = useState<Record<number, string>>({})
  const [show, preview] = useState<FromAdvice>()
  const action = d.actions.find((a) => a.key === method) || d.actions[0]
  const items = d.items.filter((r) => r.account !== undefined)
  const ready = items.filter((r) => !deferred.has(r.id))
  const invalid = new Set<number>(),
    totals: Record<string, bigint> = {}
  const selected = ready.map((r) => {
    const v = tax[r.id]?.trim() || "0",
      c = r.currency,
      gross = thousandths(r.amount)
    if (
      !/^\d+(?:\.\d{1,3})?$/.test(v) ||
      thousandths(v) > gross ||
      thousandths(v) % 10n ** BigInt(3 - precision(c)) !== 0n
    )
      invalid.add(r.id)
    totals[c] = (totals[c] || 0n) + gross
    return { id: r.id, tax: v }
  })
  const amounts = Object.entries(totals)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([currency, x]) => ({ currency, amount: decimal(x, precision(currency)) }))
  const labels = new Map<number, number>()
  let count = 0
  for (const group of action.groups) {
    if (!group.every((id) => deferred.has(id))) count++
    for (const id of group) if (!deferred.has(id)) labels.set(id, count)
  }
  const editing = active && row.state === "review"
  const toggle = (id: number) => {
    const state = new Set(deferred)
    if (state.has(id)) state.delete(id)
    else state.add(id)
    hold(state)
  }
  return (
    <Card
      title={
        <>
          <FileStack size={17} />
          {row.state === "done"
            ? t("原建议费用", "Original proposal")
            : t("可制单费用", "Eligible charges")}{" "}
          · {items.length}
        </>
      }
      actions={
        editing && (
          <button
            className="link"
            onClick={() => hold(deferred.size ? new Set() : new Set(items.map((x) => x.id)))}
          >
            {deferred.size ? t("全部选中", "Select all") : t("全部暂留", "Defer all")}
          </button>
        )
      }
      flush
    >
      {editing && (
        <div className="ar-method">
          <div role="group" aria-label={t("组单方式", "Grouping method")}>
            {d.actions.map((a) => (
              <button
                className="btn tiny"
                key={a.key}
                aria-pressed={method === a.key}
                onClick={() => choose(a.key)}
              >
                {methodName(t, a.key)} · {a.groups.length} {t("张", "bills")}
              </button>
            ))}
          </div>
          <p>
            {t(
              "取消勾选可暂留费用。内含税由你核定，留空按零预览。",
              "Uncheck charges to defer them. Enter verified tax. Blank amounts preview as zero.",
            )}
          </p>
        </div>
      )}
      <div className="ar-lines">
        {items.map((r) => {
          const acct = d.accounts[r.account!],
            included = !deferred.has(r.id)
          return (
            <div className={"ar-row" + (included ? "" : " ar-deferred")} key={r.id}>
              {editing && (
                <input
                  type="checkbox"
                  aria-label={t("办理 ", "Prepare ") + r.number}
                  checked={included}
                  onChange={() => toggle(r.id)}
                />
              )}
              <Source r={r} />
              <div className="ar-account">
                <strong>{r.party}</strong>
                {acct.site_label && <small>{acct.site_label}</small>}
                <small>
                  {t("到期", "Due")} {acct.due_on}
                </small>
                {editing && (
                  <small>
                    {included ? t("预览单号 ", "Draft #") + labels.get(r.id) : t("本次暂留", "Deferred")}
                  </small>
                )}
              </div>
              <div className="ar-gross">
                <b>{amount(r.amount, r.currency)}</b>
                {editing && (
                  <label>
                    {t("内含税", "Tax")}
                    <input
                      inputMode="decimal"
                      maxLength={18}
                      disabled={!included}
                      placeholder="0"
                      aria-label={t("内含税 ", "Tax ") + r.number}
                      aria-invalid={invalid.has(r.id)}
                      value={tax[r.id] || ""}
                      onChange={(e) => input({ ...tax, [r.id]: e.target.value })}
                    />
                  </label>
                )}
              </div>
            </div>
          )
        })}
      </div>
      {editing && (
        <div className="ar-prepare">
          {invalid.size > 0 && (
            <Flag danger>
              {t("请核对税额的小数位和上限。", "Check tax precision and the gross amount.")}
            </Flag>
          )}
          {count > 30 && (
            <Flag danger>
              {t(
                "每次最多制 30 张账单，可暂留部分费用。",
                "Defer charges to prepare up to 30 bills at once.",
              )}
            </Flag>
          )}
          <div>
            <b>
              {count} {t("张草稿", "drafts")} · {selected.length} {t("笔", "lines")}
            </b>
            　{deferred.size} {t("笔暂留", "deferred")}
            <Totals values={amounts} />
          </div>
          <button
            className="btn primary"
            disabled={!ready.length || invalid.size > 0 || count > 30}
            onClick={() =>
              preview({
                choice: method,
                plan: { id: row.id, version: row.version },
                deferred: [...deferred],
                items: selected,
              })
            }
          >
            {t("核对草稿", "Check drafts")} <ArrowRight size={15} />
          </button>
        </div>
      )}
      {show && editing && <Preview input={show} close={() => preview(undefined)} />}
    </Card>
  )
}
