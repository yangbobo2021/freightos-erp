// SPDX-FileCopyrightText: 2026 yangbobo2021
import { AlertTriangle, CheckCircle2 } from "lucide-react"
import { useLang } from "../api"
import { money } from "../labels"
import { Card } from "../panels"
import { Block } from "../work/blocks"
import type { Phrase } from "../work/types"
import type { Facts } from "./data"

const details: Record<string, Phrase> = {
  price: ["运费与成交主运费不同", "Freight differs from quoted freight"],
  weight: ["计费重量与报价不同", "Chargeable weight differs from the quote"],
  light: ["计费重量低于毛重", "Chargeable weight is below gross weight"],
  recorded: ["运单总额和所选费用合计不同", "Total differs from selected charges"],
  draft: ["采用待审账单金额时仍有差额", "Total differs from the pending bill amounts"],
  missing: ["尚未勾选对应费用", "Jobs with no charges selected"],
  held: ["有账单暂停或正在更正", "A bill is on hold or being adjusted"],
  schedule: ["有航班变动需要复核", "A schedule change requires review"],
  unquoted: [
    "部分或全部单票缺少同币种报价，未合计成交运费。",
    "The quoted freight total requires a quote in this currency for every job.",
  ],
  consolidated: [
    "主单计费重量请以承运人原件为准。",
    "Check the master’s rated weight against the carrier’s record.",
  ],
  estimated: ["所选费用含未入账的预估金额。", "Selected charges include unposted estimates."],
}

export function Comparison({ facts: f }: { facts: Facts }) {
  const { t } = useLang()
  const { terms: d, result: r } = f
  const code = d.currency
  const rows: [string, string, string | null, string | null][] = [
    [t("成交主运费", "Quoted freight"), r.freight, r.quoted, r.quoted_difference],
    [t("勾选费用合计", "Selected charges"), r.total, r.recorded, r.recorded_difference],
  ]
  if (r.draft !== null)
    rows.push([t("采用待审账单金额", "With pending bills"), r.total, r.draft, r.draft_difference])
  return (
    <>
      <Card title={t("金额核对", "Compare amounts")} flush actions={<strong>{code}</strong>}>
        <div className="ac-split">
          <div>
            {t("运单总额", "Waybill total")}
            <b>{money(r.total, code)}</b>
          </div>
          <div>
            {t("预付", "Prepaid")}
            <b>{money(r.split.prepaid.total, code)}</b>
          </div>
          <div>
            {t("到付", "Collect")}
            <b>{money(r.split.collect.total, code)}</b>
          </div>
        </div>
        <div className="ac-line-metric">
          <span>
            {t("计费重量", "Rated weight")} <b>{d.kg} kg</b>
          </span>
          {r.quoted_kg && (
            <span>
              {t("报价计费重量", "Quoted weight")} {Number(r.quoted_kg)} kg
            </span>
          )}
          {r.floor && <strong>{t("适用最低收费", "Minimum applied")}</strong>}
        </div>
        <div className="ac-compare ac-compare-header">
          <span>{t("对照依据", "Reference")}</span>
          <span>{t("运单", "Waybill")}</span>
          <span>{t("对照金额", "Reference amount")}</span>
          <span>{t("差额", "Difference")}</span>
        </div>
        {rows.map(([label, raw, ref, delta]) => (
          <div key={label} className="ac-compare">
            <b>{label}</b>
            <span>
              <small>{t("运单", "Waybill")}</small>
              {money(raw, code)}
            </span>
            <span>
              <small>{t("对照金额", "Reference")}</small>
              {ref === null ? "—" : money(ref, code)}
            </span>
            <strong className={delta && Number(delta) !== 0 ? "ac-delta" : ""}>
              <small>{t("差额", "Difference")}</small>
              {delta === null ? "—" : (Number(delta) > 0 ? "+" : "") + money(delta, code)}
            </strong>
          </div>
        ))}
        <div className="ac-signals">
          {r.flags.length > 0 ? (
            r.flags.map((k) => (
              <p key={k} className="ac-delta">
                <AlertTriangle size={15} />
                {t(...(details[k] || [k, k]))}
                {k === "missing" && " · " + r.unlinked.join(", ")}
              </p>
            ))
          ) : (
            <p className="ac-ok">
              <CheckCircle2 size={15} />
              {t("已选金额相符，仍需核实原件", "Amounts agree. Check the original before saving.")}
            </p>
          )}
          {r.notes.map((k) => (
            <p key={k}>{t(...(details[k] || [k, k]))}</p>
          ))}
        </div>
      </Card>
      <Card title={t("预付与到付明细", "Charge details")} flush>
        {f.paper.sections.slice(f.terms.others.length ? -3 : -2).map((s, i) => (
          <Block key={i} embedded section={s} />
        ))}
      </Card>
    </>
  )
}
