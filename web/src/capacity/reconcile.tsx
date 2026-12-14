// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { Check, Unlink2 } from "lucide-react"
import { useApp, useLang } from "../api"
import { precision, states } from "../labels"
import { amount, decimal, states as billStates, thousandths } from "../billing/data"
import { Flag, Spinner, useSubmit } from "../ui"
import type { Payable, Purchase } from "./purchase"

export function FeeCard({
  fee: c,
  selected,
  toggle,
}: {
  fee: Payable
  selected?: boolean
  toggle?: () => void
}) {
  const { t } = useLang()
  const b = c.bill
  return (
    <div className={"pc-fee" + (selected ? " pc-selected" : "")}>
      <div className="cp-top">
        {toggle ? (
          <label className="check">
            <input type="checkbox" checked={selected} onChange={toggle} />
            {c.item}
          </label>
        ) : (
          <b>{c.item}</b>
        )}
        <strong>{amount(c.amount, c.currency)}</strong>
      </div>
      <div className="cp-wrap">
        <Link to={"/charges/" + c.id} className="link">
          {c.number}
        </Link>
        <span>
          {c.party} · {t(...states[c.state])}
        </span>
        {c.claim && (
          <span>
            {t("已关联 ", "Linked to ")}
            {c.claim}
          </span>
        )}
        {c.exact ? (
          <b className="pc-match">{t("项目与金额一致", "Item and amount match")}</b>
        ) : c.total_match ? (
          <span>{t("与采购合计同额", "Matches total")}</span>
        ) : c.item_match ? (
          <span>{t("同项目，金额有差异", "Same item, different amount")}</span>
        ) : null}
      </div>
      {b ? (
        <div className="cp-wrap">
          <Link to={"/bills/" + b.id} className="link">
            {b.number} R{b.edition}
          </Link>
          <span>
            {billStates(t)[b.state]} {b.reference} · {amount(b.amount, c.currency)}
          </span>
          {Number(b.tax) !== 0 && (
            <span>
              {t("税额 ", "Tax ")}
              {amount(b.tax, c.currency)}
            </span>
          )}
        </div>
      ) : c.invoice ? (
        <small>
          {t("账单号 ", "Invoice ")}
          {c.invoice}
        </small>
      ) : null}
      {["invoiced", "paid"].includes(c.state) && (
        <small>
          {t("已付 ", "Paid ")}
          {amount(c.paid, c.currency)} · {t("未付 ", "Due ")}
          {amount(c.outstanding, c.currency)}
        </small>
      )}
    </div>
  )
}

export function Reconcile({ row: r, path, may }: { row: Purchase; path: string; may: boolean }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const [ids, choose] = useState(r.suggested)
  const [removing, remove] = useState(false)
  const mode = r.linked ? "unlink" : r.allow_estimate ? "estimate" : "link"
  const sum = r.candidates.reduce((a, c) => a + (ids.includes(c.id) ? thousandths(c.amount) : 0n), 0n)
  const diff = sum - thousandths(r.expected)
  const show = (v: bigint) => amount(decimal(v, precision(r.currency)), r.currency)
  const mismatch =
    mode === "estimate"
      ? !!r.other.length
      : mode === "link" &&
        (r.changed || ids.length !== r.suggested.length || ids.some((id) => !r.suggested.includes(id)))
  const permitted = may && (r.linked ? removing : r.available && (r.allow_estimate || !!ids.length))
  const action = useSubmit(async (form, key) => {
    await api(path, {
      key,
      data: {
        ticket: r.ticket,
        action: mode,
        charges: mode === "link" ? ids : [],
        evidence: form.get("evidence"),
        checked: form.has("checked"),
        exception: form.has("exception"),
      },
    })
    refresh()
    notice(
      mode === "unlink"
        ? t("已解除关联，原费用保留", "Link removed, charges retained")
        : mode === "estimate"
          ? t("已登记预估应付，待另行开账", "Estimates posted. Billing remains separate.")
          : t("已关联供应商应付", "Payables linked"),
    )
  })
  return (
    <form className="pc-reconcile" onSubmit={action.run}>
      {r.checked.map((c) => (
        <FeeCard key={c.id} fee={c} />
      ))}
      {r.available && (
        <>
          <p className="hint">
            {r.suggestion === "exact"
              ? t(
                  "同票、同供应商及同币种，每项均有唯一同额记录。请核实后关联。",
                  "Unique matches by item and amount for this job, supplier and currency. Verify before linking.",
                )
              : r.suggestion === "ambiguous"
                ? t(
                    "存在多种匹配，请逐项核对是否并账或拆账。",
                    "Multiple possible matches. Check for split or combined billing.",
                  )
                : r.candidates.length
                  ? t(
                      "请选择覆盖本组采购的应付，核对差异后再关联。",
                      "Select the payables for the whole purchase and confirm any differences.",
                    )
                  : r.allow_estimate
                    ? t(
                        "暂无同供应商应付。可按采购明细补记预估，账单仍需另行复核。",
                        "No payable found for this supplier. Create estimates from the agreed items. Bills still require separate review.",
                      )
                    : r.stage === "draft"
                      ? t(
                          "暂无可关联应付。订舱后才可补记预估。",
                          "No available payable. Book the shipment before creating estimates.",
                        )
                      : t(
                          "暂无可关联应付。请核对货量、结案状态、供应商与已有应付。",
                          "No available payable. Check cargo, closeout, supplier and existing charges.",
                        )}
          </p>
          {r.candidates.map((c) => (
            <FeeCard
              fee={c}
              key={c.id}
              selected={ids.includes(c.id)}
              toggle={
                may
                  ? () => choose(ids.includes(c.id) ? ids.filter((x) => x !== c.id) : [...ids, c.id])
                  : undefined
              }
            />
          ))}
          {may && r.candidates.length > 0 && (
            <div className="cp-top pc-selection" aria-live="polite">
              <span>
                {t("已选 ", "Selected ")}
                {ids.length} · {show(sum)}
              </span>
              {ids.length > 0 && (
                <b className={diff !== 0n ? "cp-warn" : ""}>
                  {t("与合同相差 ", "Difference ")}
                  {show(diff)}
                </b>
              )}
            </div>
          )}
          {r.other.length > 0 && (
            <details className="pc-more">
              <summary>
                {t("本票其他应付", "Other payables on file")} · {r.other.length}
              </summary>
              {r.other.map((c) => (
                <FeeCard key={c.id} fee={c} />
              ))}
            </details>
          )}
        </>
      )}
      {!r.available && !r.linked && (
        <p className="hint">
          {t("占用已结束，保留原采购依据。", "Allocation ended. Original terms retained.")}
        </p>
      )}
      {may && !!r.linked && (
        <button type="button" className="plain cp-wrap" onClick={() => remove(!removing)}>
          <Unlink2 size={14} />
          {removing ? t("取消操作", "Cancel") : t("解除关联", "Unlink payables")}
        </button>
      )}
      {permitted && (
        <div className="pc-fields" key={mode + ids.join(",")}>
          {mode === "unlink" && (
            <p className="hint">
              {t(
                "只解除本次关联，原费用、账单和已收付款均会保留。如需冲销，请回到原凭据办理。",
                "This keeps all charges, invoices and payments. Apply any reversal on the original record.",
              )}
            </p>
          )}
          <label>
            {mode === "unlink"
              ? t("解除理由", "Reason to unlink")
              : t("采购核对依据", "Purchase evidence")}
            <input
              name="evidence"
              autoComplete="off"
              required
              maxLength={300}
              pattern={".*\\S.*"}
              placeholder={t("凭据编号和核对说明", "Reference and verification notes")}
            />
          </label>
          {mismatch && (
            <label className="check">
              <input type="checkbox" required name="exception" />
              {mode === "estimate"
                ? t(
                    "已核实其他应付没有包含本次采购。",
                    "I verified that other payables exclude this purchase.",
                  )
                : t(
                    "已核实货量、项目和金额差异。",
                    "I verified quantities, items and amount differences.",
                  )}
            </label>
          )}
          <label className="check">
            <input type="checkbox" required name="checked" />
            {mode === "unlink"
              ? t("已核实须解除此关联。", "I verified that this link should be removed.")
              : t("已核对本组采购及凭据。", "I verified this purchase and evidence.")}
          </label>
          {action.error && <Flag danger>{action.error}</Flag>}
          <div className="cp-end">
            <button className={mode === "unlink" ? "btn" : "btn primary"} disabled={action.busy}>
              {action.busy ? <Spinner /> : <Check size={15} />}
              {mode === "unlink"
                ? t("确认解除关联", "Confirm unlink")
                : mode === "estimate"
                  ? t("补记预估应付", "Post payable estimates")
                  : t("关联应付", "Link payables")}
            </button>
          </div>
        </div>
      )}
    </form>
  )
}
