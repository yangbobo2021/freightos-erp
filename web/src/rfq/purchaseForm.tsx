// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Plus, Trash2 } from "lucide-react"
import { useApp, useLang } from "../api"
import { day, money } from "../labels"
import { bases, nameOf } from "../movement"
import { Picker } from "../directory/picker"
import type { Entry } from "../directory/data"
import { channels } from "../sales/communication"
import { dateInput, Options } from "./common"
import type { Bid, Dossier } from "./data"

export function RequestPrice({ row }: { row: Dossier }) {
  const { t } = useLang()
  const [party, choose] = useState<Entry>()
  const [supplier, set] = useState("")
  return (
    <>
      <div className="full">
        <label>
          {t("供应商", "Supplier")}
          <input
            required
            maxLength={100}
            name="supplier"
            value={supplier}
            onChange={(e) => {
              choose(undefined)
              set(e.target.value)
            }}
          />
        </label>
        <Picker
          slot="carrier"
          title={t("供应商", "supplier")}
          picked={party}
          choose={(p) => {
            choose(p)
            set(p?.name || "")
          }}
        />
        {party && (
          <>
            <input type="hidden" name="party" value={party.ref.id} />
            <input type="hidden" name="party_version" value={party.ref.version} />
          </>
        )}
      </div>
      <label className="full">
        {t("服务范围", "Service scope")}
        <input
          required
          name="service"
          maxLength={200}
          placeholder={t("如机场到机场，含安检费", "E.g. airport to airport, screening included")}
        />
      </label>
      <label>
        {t("已联系渠道", "Contact channel")}
        <select name="channel">
          <Options words={channels} />
        </select>
      </label>
      <label>
        {t("回价截止", "Reply due")}
        <input name="due_at" type="datetime-local" defaultValue={dateInput(row.as_of, 120)} required />
      </label>
      <p className="full hint">
        {t(
          "仅登记已提出的请求。服务范围相同且币种一致的回价将并列比较。",
          "Record an existing request. Comparisons group identical service scopes in the same currency.",
        )}
      </p>
    </>
  )
}

export function SupplierReply({ row }: { row: Dossier }) {
  const { t } = useLang()
  const { workspace, geography } = useApp()
  const [state, choose] = useState("priced")
  const [basis, setBasis] = useState(
    row.mode === "air" ? "chargeable" : row.fields.equipment === "LCL" ? "wm" : "unit",
  )
  const [lines, set] = useState<number[]>([])
  const [currency, setCurrency] = useState(workspace.base_currency || "USD")
  return (
    <>
      <label className="full">
        {t("答复结果", "Supplier response")}
        <select name="status" value={state} onChange={(e) => choose(e.target.value)}>
          <option value="priced">{t("收到回价", "Price received")}</option>
          <option value="declined">{t("拒绝报价", "Declined")}</option>
        </select>
      </label>
      {state === "priced" && (
        <>
          <label>
            {t("实际承运人", "Actual carrier")}
            <input name="carrier" maxLength={100} required />
          </label>
          <label>
            {t("回价币种", "Supplier currency")}
            <select name="currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
              {Array.from(
                new Set([currency, "USD", "CNY", "EUR", ...Object.keys(geography?.currencies || {})]),
              ).map((code) => (
                <option key={code}>{code}</option>
              ))}
            </select>
          </label>
          <label>
            {t("计费依据", "Rate basis")}
            <select name="rate_basis" value={basis} onChange={(e) => setBasis(e.target.value)}>
              <Options words={bases} />
            </select>
          </label>
          <label>
            {t("采购单价", "Buy rate")} · {currency}
            <input name="buy" type="number" min="0.001" step="0.001" required />
          </label>
          <label>
            {t("最低采购额", "Minimum cost")}
            <input name="minimum_buy" type="number" min="0" step="0.001" defaultValue="0" />
          </label>
          {!["unit", "job"].includes(basis) && (
            <label>
              {t("计费进位", "Rounding increment")}
              <input name="increment" type="number" defaultValue="1" min="0.001" step="0.001" required />
            </label>
          )}
          {basis === "chargeable" && (
            <label>
              {t("体积折算系数", "Volume divisor")} · cm³/kg
              <input name="divisor" type="number" min="1" max="1000000" defaultValue="6000" required />
            </label>
          )}
          <label>
            {t("运输天数", "Transit days")}
            <input name="transit_days" type="number" min="1" max="365" required />
          </label>
          <label>
            {t("回价有效至", "Price valid through")}
            <input name="valid_until" type="date" required />
          </label>
          {lines.map((id, i) => (
            <div key={id} className="full rq-extra">
              <label>
                {t("附加费项目", "Surcharge")} {i + 1}
                <input name="extra_item" maxLength={100} required />
              </label>
              <label>
                {t("计费方式", "Basis")}
                <select name="extra_basis">
                  <option value="job">{t("按票", "Per job")}</option>
                  <option value="unit">{t("按单元", "Per unit")}</option>
                  <option value="freight">{t("运费百分比", "Freight %")}</option>
                </select>
              </label>
              <label>
                {t("费用或比例", "Rate or percent")}
                <input type="number" min="0.001" step="0.001" name="extra_buy" required />
              </label>
              <button
                type="button"
                className="icon"
                onClick={() => set(lines.filter((k) => k !== id))}
                aria-label={t("删除附加费", "Remove surcharge")}
              >
                <Trash2 size={15} />
              </button>
            </div>
          ))}
          <div className="full actions">
            <button
              type="button"
              className="btn"
              onClick={() => set([...lines, (lines.at(-1) || 0) + 1])}
              disabled={lines.length >= 30}
            >
              <Plus size={15} />
              {t("添加采购附加费", "Add cost surcharge")}
            </button>
            <small>
              {[
                row.fields.weight && row.fields.weight + " kg",
                row.fields.volume && row.fields.volume + " m³",
                row.fields.quantity && row.fields.quantity + " × " + row.fields.equipment,
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
          </div>
          <label className="full">
            {t("内部条件与除外条款", "Internal conditions and exclusions")}
            <textarea name="conditions" maxLength={600} rows={2} />
          </label>
        </>
      )}
    </>
  )
}
export function UseOffer({ bid, row }: { bid: Bid; row: Dossier }) {
  const { t } = useLang()
  const terms = bid.terms
  const revisions = row.offers?.filter((q) => q.revision_needed) || []
  return (
    <>
      <p className="full">
        <b>
          {terms.carrier} · {terms.currency} {money(terms.total || "0", terms.currency)}
        </b>{" "}
        · {nameOf(t, bases, terms.rate_basis || "")} × {terms.units} ·{" "}
        {t("预计到达", "Expected arrival")} {bid.arrival}
      </p>
      {revisions.length > 0 && (
        <label className="full">
          {t("本次改报对应的原报价", "Previous offer to revise")}
          <select required name="revision_of">
            <option value="">{t("选择原报价", "Select an offer")}</option>
            {revisions.map((q) => (
              <option key={q.id} value={q.id}>
                {q.number} · {q.carrier}
              </option>
            ))}
          </select>
        </label>
      )}
      <label>
        {t("对客单价", "Sell rate")} · {terms.currency}
        <input name="sell" type="number" min="0.001" step="0.001" required />
      </label>
      <label>
        {t("最低售价", "Minimum sell")}
        <input name="minimum_sell" type="number" min="0" step="0.001" defaultValue="0" />
      </label>
      <label>
        {t("对客报价有效至", "Quote valid through")}
        <input
          name="valid_until"
          type="date"
          required
          min={day()}
          max={terms.valid_until}
          defaultValue={terms.valid_until}
        />
      </label>
      <label className="full">
        {t("对客服务范围与条款", "Customer-facing scope and terms")}
        <textarea name="customer_terms" maxLength={1500} required rows={3} />
      </label>
      <p className="hint full">
        {t(
          "采购附加费只计入成本。请将需要转收的金额纳入售价，核对预览中的毛利，再提交审批。",
          "Purchase surcharges are costs. Include any recovery in the selling price and check margin before approval.",
        )}
      </p>
    </>
  )
}
