// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLang } from "../api"
import type { Proposal } from "./types"
import { DeltaRows, term } from "./facts"
import { choice, useDisplay } from "./statement"

type Targets = { reply_minutes?: number; price_minutes?: number; assigned?: number }
export function EnquirySummary({ rows }: { rows: Proposal["impact"] }) {
  const { t } = useLang()
  const describe = useDisplay()
  const mail = rows.find((r) => r.kind === "inbox")?.changes
  const desk = rows.find((r) => r.kind === "rfq-files")?.changes
  const rule = desk?.rule?.[1] as Targets | undefined
  const facts = (mail?.fields?.[1] || {}) as Record<string, string>
  const fields = [
    "mode",
    "direction",
    "category",
    "equipment",
    "quantity",
    "goods",
    "weight",
    "volume",
    "ready_on",
    "deliver_by",
    "incoterm",
  ]
  const minutes = t(" 分钟", " min")
  const owner = rule?.assigned
  return (
    <>
      <div className="pf-statement">
        <strong>{String(mail?.subject?.[1] || t("登记客户询价", "Register enquiry"))}</strong>
        {!!mail?.sender?.[1] && <span>{String(mail.sender[1])}</span>}
        <span>{t("以下为待核对的识别结果", "Suggested values for review")}</span>
        <dl>
          <div>
            <dt>{t("路线", "Route")}</dt>
            <dd>
              {facts.origin || "—"} → {facts.destination || "—"}
            </dd>
          </div>
          {fields
            .filter((k) => facts[k])
            .map((k) => (
              <div key={k}>
                <dt>{k === "direction" ? t("业务方向", "Direction") : t(...term(k))}</dt>
                <dd>{choice(t, k, String(facts[k]))}</dd>
              </div>
            ))}
        </dl>
        {rule && (
          <dl>
            <div>
              <dt>{t("分派给", "Assign to")}</dt>
              <dd>{owner ? describe("owner", owner, "rfq-files") : t("待认领", "Unassigned")}</dd>
            </div>
            {rule.reply_minutes && (
              <div>
                <dt>{t("登记后首响", "Reply after intake")}</dt>
                <dd>
                  {rule.reply_minutes}
                  {minutes}
                </dd>
              </div>
            )}
            {rule.price_minutes && (
              <div>
                <dt>{t("登记后首次报价", "Quote after intake")}</dt>
                <dd>
                  {rule.price_minutes}
                  {minutes}
                </dd>
              </div>
            )}
          </dl>
        )}
      </div>
      <details>
        <summary>
          {t("核对原文、指纹和登记明细", "Check message, fingerprint and intake details")}
        </summary>
        {rows.map((r, i) => (
          <div key={i} className="pf-impact">
            <b>{r.resource === "rfqfile" ? t("询价跟进", "Enquiry tracking") : t(...term(r.kind))}</b>
            <DeltaRows items={r.changes} kind={r.kind} />
          </div>
        ))}
      </details>
    </>
  )
}
