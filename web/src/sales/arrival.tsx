// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowUpRight } from "lucide-react"

import { useApp, useLang, useQuery } from "../api"
import { timestamp } from "../labels"
import { Flag, FormFooter, Load, Modal, useSubmit } from "../ui"
import "./arrival.css"

type Day = string | null
type Terms = Record<"quote" | "booking" | "dispatch" | "instruction", Day>
type Entry = { id: number; before: Day; after: Day; at: string; actor: string; evidence: string }
type Source = {
  id: number
  version: number
  number: string
  editable: boolean
  ready_on: Day
  terms: Terms
  deadline: Day
  booking: { id: number; number: string; revision: number } | null
  quote: string
  more: boolean
  history: Entry[]
}

function Basis({ data }: { data: Source }) {
  const { t } = useLang()
  const order = data.booking
  return (
    <section className="term-basis">
      <div>
        <strong>
          {data.number} · {t("生效期限", "Effective target")}
        </strong>
        <output>{data.deadline || t("未约定", "No target")}</output>
      </div>
      <dl>
        {data.terms.quote && (
          <div>
            <dt>
              {t("原始报价", "Original quote")} · {data.quote}
            </dt>
            <dd>{data.terms.quote}</dd>
          </div>
        )}
        {data.terms.booking && (
          <div>
            <dt>
              {t("受理委托", "Accepted booking")}{" "}
              {order && (
                <Link className="link" to={"/work/client-bookings/" + order.id}>
                  {order.number} · v{order.revision}
                  <ArrowUpRight size={14} />
                </Link>
              )}
            </dt>
            <dd>{data.terms.booking}</dd>
          </div>
        )}
        {data.terms.dispatch && (
          <div>
            <dt>{t("最早发运交期", "Earliest order deadline")}</dt>
            <dd>{data.terms.dispatch}</dd>
          </div>
        )}
        {data.terms.instruction && (
          <div>
            <dt>{t("补充要求", "Additional instruction")}</dt>
            <dd>{data.terms.instruction}</dd>
          </div>
        )}
      </dl>
      <p>
        {t(
          "以仍生效的最早日期核对时效。更改补充要求会保留原有报价、委托和合同条件。",
          "The earliest active date governs. Changes here preserve existing quotes, bookings and contract terms.",
        )}
      </p>
    </section>
  )
}

function History({ data }: { data: Source }) {
  const { t } = useLang()
  if (!data.history.length) return null
  return (
    <details className="term-history">
      <summary>
        {t("补充要求记录", "Instruction history")} · {data.history.length}
        {data.more ? "+" : ""}
      </summary>
      {data.more && (
        <p>
          {t(
            "此处显示最近 50 条，更多记录请核对审计日志。",
            "Showing the last 50 entries. See the audit log for older changes.",
          )}
        </p>
      )}
      <ol>
        {data.history.map((row) => (
          <li key={row.id}>
            <div>
              <strong>
                {row.before || "—"} → {row.after || t("已撤回", "Withdrawn")}
              </strong>
              <span>
                {row.actor} · {timestamp(row.at)}
              </span>
            </div>
            <p>{row.evidence}</p>
          </li>
        ))}
      </ol>
    </details>
  )
}

function Edit({ data, close, path }: { data: Source; close: () => void; path: string }) {
  const { t } = useLang()
  const { api, notice, refresh } = useApp()
  const [base] = useState(data)
  const current = base.terms.instruction
  const [when, setWhen] = useState(current || "")
  const [remove, setRemove] = useState(false)
  const dates = [base.terms.quote, base.terms.booking, base.terms.dispatch, remove ? null : when]
    .filter(Boolean)
    .sort()
  const effective = dates[0]
  const unchanged = !remove && when === current
  const stale = base.version !== data.version
  const submit = useSubmit(async (form, key) => {
    if (stale)
      throw new Error(
        t("单票已变化，请关闭并重新核对。", "The shipment changed. Reopen to check current terms."),
      )
    if (unchanged)
      throw new Error(t("请更改补充日期或选择撤回。", "Change the date or select withdrawal."))
    const result = await api<Source>(path + "/change", {
      data: { date: remove ? null : when, evidence: String(form.get("evidence") || "").trim() },
      key,
      version: base.version,
    })
    close()
    notice(
      result.deadline
        ? t("到达要求已核对，生效期限为 ", "Arrival target checked · ") + result.deadline
        : t("已撤回补充要求", "Instruction withdrawn"),
    )
    refresh()
  })
  return (
    <Modal title={t("核对到达要求", "Review arrival target")} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack arrival-terms">
          <Basis data={base} />
          {base.editable && (
            <>
              {current && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={remove}
                    onChange={(e) => setRemove(e.target.checked)}
                  />
                  {t("撤回补充要求", "Withdraw additional instruction")}
                </label>
              )}
              {!remove && (
                <label>
                  {t("补充到达日期", "Additional arrival date")}
                  <input
                    type="date"
                    name="date"
                    min={base.ready_on || undefined}
                    value={when}
                    required
                    onChange={(e) => setWhen(e.target.value)}
                  />
                </label>
              )}
              <label>
                {t("客户确认依据", "Customer confirmation reference")}
                <textarea
                  name="evidence"
                  rows={2}
                  maxLength={300}
                  required
                  placeholder={t(
                    "填写邮件、委托或书面确认编号，仅供内部核对",
                    "Email, order or written approval for internal review",
                  )}
                />
              </label>
              <p className="term-preview" aria-live="polite">
                {t("保存后生效期限", "Target after saving")}{" "}
                <strong>{effective || t("未约定", "No target")}</strong>
              </p>
            </>
          )}
          <History data={base} />
          {stale && (
            <Flag danger>
              {t(
                "单票已变化，请关闭并重新核对。",
                "The shipment changed. Reopen to check current terms.",
              )}
            </Flag>
          )}
        </div>
        {base.editable && (
          <FormFooter
            busy={submit.busy}
            close={close}
            error={submit.error}
            danger={remove}
            submit={remove ? t("确认撤回", "Confirm withdrawal") : t("保存要求", "Save instruction")}
          />
        )}
      </form>
    </Modal>
  )
}

export default function Arrival({ id, close }: { id: number; close: () => void }) {
  const { t } = useLang()
  const path = "shipments/" + id + "/arrival-term"
  const { data, error, retry } = useQuery<Source>(path)
  if (!data)
    return (
      <Modal title={t("核对到达要求", "Review arrival target")} close={close}>
        <Load error={error} retry={retry} />
      </Modal>
    )
  return <Edit data={data} close={close} path={path} />
}
