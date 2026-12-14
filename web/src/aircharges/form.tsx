// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Plus, Trash2 } from "lucide-react"
import { useApp, useLang } from "../api"
import { precision } from "../labels"
import { Card } from "../panels"
import type { Terms } from "./data"

const zero = (n: number) => (n ? "0." + "0".repeat(n) : "0")

function Numeric({
  name,
  value,
  update,
  title,
  places,
  required = false,
}: {
  name: string
  value: string
  update: (x: string) => void
  title: string
  places: number
  required?: boolean
}) {
  return (
    <label>
      {title}
      <input
        type="number"
        inputMode="decimal"
        required={required}
        placeholder={zero(places)}
        step={10 ** -places}
        name={name}
        min={required ? 10 ** -places : 0}
        value={value}
        onChange={(e) => update(e.target.value)}
      />
    </label>
  )
}
function Payment({
  title,
  name,
  value,
  change,
}: {
  title: string
  name: string
  value: string
  change: (x: string) => void
}) {
  const { t } = useLang()
  return (
    <label>
      {title}
      <select name={name} value={value} required onChange={(e) => change(e.target.value)}>
        <option value="">{t("按原件选择", "Check source")}</option>
        <option value="prepaid">{t("预付", "Prepaid")}</option>
        <option value="collect">{t("到付", "Collect")}</option>
      </select>
    </label>
  )
}

export function Ratings({ terms: d, update }: { terms: Terms; update: (d: Terms) => void }) {
  const { geography } = useApp()
  const { t } = useLang()
  const code = d.currency
  const places = precision(code)
  const [reset, notify] = useState(false)
  const codes = new Set([
    code,
    ...Object.keys(geography?.currencies || {}),
    "USD",
    "EUR",
    "CNY",
    "HKD",
    "JPY",
    "GBP",
    "KWD",
  ])
  function set(key: keyof Terms, value: string) {
    update({ ...d, [key]: value })
  }
  function change(i: number, key: string, value: string) {
    update({ ...d, others: d.others.map((r, k) => (k === i ? { ...r, [key]: value } : r)) })
  }
  function currency(next: string) {
    const entered =
      [d.rate, d.flat, d.minimum, d.valuation, d.tax, ...d.others.map((r) => r.amount)].some(
        (x) => Number(x) > 0,
      ) || !!d.charges.length
    notify(entered)
    update({
      ...d,
      currency: next,
      charges: [],
      rate: "",
      minimum: "",
      flat: "",
      valuation: "",
      tax: "",
      others: d.others.map((r) => ({ ...r, amount: "" })),
    })
  }
  return (
    <Card title={t("运单计费", "Waybill rating")}>
      <div className="ac-line">
        <label>
          {t("币种", "Currency")}
          <select name="currency" value={code} onChange={(e) => currency(e.target.value)}>
            {[...codes].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <Numeric
          name="kg"
          title={t("计费重量 kg", "Chargeable kg")}
          value={d.kg}
          update={(v) => set("kg", v)}
          places={3}
          required
        />
        <label>
          {t("核算依据", "Basis")}
          <select name="method" value={d.method} onChange={(e) => set("method", e.target.value)}>
            <option value="weight">{t("按公斤", "Per kg")}</option>
            <option value="flat">{t("约定总额", "Flat freight")}</option>
          </select>
        </label>
      </div>
      {reset && (
        <p role="status" className="ac-warn">
          {t(
            "已清空原币金额及费用选择，请核对新币种。",
            "Amounts and selections cleared. Review the new currency.",
          )}
        </p>
      )}
      <div className="ac-line">
        {d.method === "weight" ? (
          <>
            <Numeric
              name="rate"
              value={d.rate}
              title={t("单价 / kg", "Rate / kg")}
              update={(v) => set("rate", v)}
              places={3}
              required
            />
            <Numeric
              name="minimum"
              value={d.minimum}
              title={t("最低收费", "Minimum")}
              update={(v) => set("minimum", v)}
              places={places}
            />
          </>
        ) : (
          <Numeric
            name="flat"
            value={d.flat}
            title={t("约定运费总额", "Flat freight")}
            update={(v) => set("flat", v)}
            places={places}
            required
          />
        )}
        <Payment
          name="payment"
          value={d.payment}
          title={t("运费与声明价值附加费", "Weight & valuation")}
          change={(v) => set("payment", v)}
        />
      </div>
      <div className="ac-line">
        <Numeric
          name="valuation"
          title={t("声明价值附加费", "Valuation charge")}
          value={d.valuation}
          update={(v) => set("valuation", v)}
          places={places}
        />
        <Numeric
          name="tax"
          title={t("税额", "Tax")}
          value={d.tax}
          update={(v) => set("tax", v)}
          places={places}
        />
        {Number(d.tax) > 0 && (
          <Payment
            name="tax_payment"
            value={d.tax_payment}
            title={t("税额付款方式", "Tax payment")}
            change={(v) => set("tax_payment", v)}
          />
        )}
      </div>
      <div className="ac-other">
        {d.others.length > 0 && (
          <Payment
            name="others_payment"
            value={d.others_payment}
            title={t("其他费用付款方式", "Other charges payment")}
            change={(v) => set("others_payment", v)}
          />
        )}
        <button
          type="button"
          className="btn tiny"
          disabled={d.others.length >= 40}
          onClick={() => update({ ...d, others: [...d.others, { item: "", payee: "", amount: "" }] })}
        >
          <Plus size={14} />
          {t("添加其他费用", "Add other charge")}
        </button>
      </div>
      {d.others.map((row, i) => (
        <div key={i} className="ac-line ac-extra">
          <label>
            {t("项目", "Item")}
            <input
              required
              maxLength={100}
              name={"item-" + i}
              value={row.item}
              onChange={(e) => change(i, "item", e.target.value)}
            />
          </label>
          <label>
            {t("归属", "Due to")}
            <select
              value={row.payee}
              required
              name={"payee-" + i}
              onChange={(e) => change(i, "payee", e.target.value)}
            >
              <option value="">{t("选择", "Select")}</option>
              <option value="carrier">{t("承运人", "Carrier")}</option>
              <option value="agent">{t("代理", "Agent")}</option>
            </select>
          </label>
          <Numeric
            name={"amount-" + i}
            title={t("金额", "Amount")}
            value={row.amount}
            places={places}
            update={(v) => change(i, "amount", v)}
            required
          />
          <button
            type="button"
            className="icon"
            aria-label={t("删除其他费用 ", "Remove charge ") + (i + 1)}
            onClick={() => update({ ...d, others: d.others.filter((_, n) => n !== i) })}
          >
            <Trash2 size={15} />
          </button>
        </div>
      ))}
    </Card>
  )
}
