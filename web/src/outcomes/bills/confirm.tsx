// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowRight, CheckCircle2 } from "lucide-react"
import { useApp, useLang } from "../../api"
import { finance, day, money } from "../../labels"
import type { Brief } from "../../decisions"
import { FormFooter, Modal, useSubmit } from "../../ui"
import { Card } from "../../panels"
import { channels } from "../../collections/data"
import type { LedgerView } from "./data"

type Option = LedgerView["actions"][number]
type Props = { data: LedgerView; row: Brief }

function Confirm({ data, row, choice, close }: Props & { choice: Option; close: () => void }) {
  const { t } = useLang()
  const { api, refresh, notice, user, members } = useApp()
  const { account: a, bill: b, allocation } = data
  const kind = choice.key
  const payment = kind === "payment"
  const contact = kind === "contact" || kind === "promise"
  const owner =
    members.find((v) => v.id === a?.owner && v.active && finance.includes(v.role)) ||
    members.find((v) => v.user === user.id)
  const submit = useSubmit(async (form, key) => {
    await api("briefs/" + row.id + "/execute", {
      key,
      version: row.version,
      data: {
        ...Object.fromEntries(form.entries()),
        choice: kind,
        contacted: form.has("contacted"),
        verified: form.has("verified"),
      },
    })
    close()
    refresh()
    notice(
      payment
        ? t("付款申请已送交独立复核", "Payment request submitted for independent review")
        : t("已登记应收跟进", "Collection action recorded"),
    )
  })
  return (
    <Modal title={t(...choice.title)} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <strong>
            {b.number} · {b.party} · {b.currency}
          </strong>
          {payment && allocation ? (
            <>
              <div className="ledger-allocation">
                {allocation.items.map((v) => (
                  <div key={v.charge}>
                    <span>
                      {v.shipment} · {v.number} · {v.item}
                    </span>
                    <strong>{money(v.amount, b.currency)}</strong>
                  </div>
                ))}
                <div>
                  <span>
                    {t("申请合计", "Request total")} · {choice.due_on}
                  </span>
                  <strong>
                    {b.currency} {money(allocation.amount, b.currency)}
                  </strong>
                </div>
              </div>
              <label className="effect-confirm">
                <input type="checkbox" name="verified" required />
                {t(
                  "已核原单、差额、未付余额和分摊。本次仅提交申请。",
                  "I checked the bill, differences, balances and allocations. Submit for review only.",
                )}
              </label>
            </>
          ) : (
            a && (
              <>
                <p>
                  {t(
                    "登记范围为该往来单位的全部同币种应收。",
                    "This records an action for all receivables of this party in the selected currency.",
                  )}{" "}
                  {t("可催金额", "Collectible")} {b.currency} {money(a.collectible, b.currency)}
                </p>
                <label>
                  {t("责任人", "Owner")}
                  <select name="owner" required defaultValue={owner?.id || ""}>
                    <option value="">{t("选择财务同事", "Select a finance colleague")}</option>
                    {members
                      .filter((m) => finance.includes(m.role) && m.active)
                      .map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.username}
                        </option>
                      ))}
                  </select>
                </label>
                {kind !== "close" && (
                  <label>
                    {t("下次跟进", "Next check")}
                    <input
                      name="next_on"
                      type="date"
                      required
                      min={day()}
                      defaultValue={choice.due_on}
                    />
                  </label>
                )}
                {contact && (
                  <>
                    <label>
                      {t("实际联系渠道", "Contact channel")}
                      <select name="channel" required defaultValue="">
                        <option value="">{t("选择渠道", "Select channel")}</option>
                        {Object.entries(channels(t)).map(([key, value]) => (
                          <option key={key} value={key}>
                            {value}
                          </option>
                        ))}
                      </select>
                    </label>
                    {kind === "promise" && (
                      <>
                        <label>
                          {t("客户承诺金额", "Promised amount")} · {b.currency}
                          <input inputMode="decimal" name="promised" required />
                        </label>
                        <label>
                          {t("承诺付款日", "Promised date")}
                          <input name="pay_by" type="date" min={day()} required />
                        </label>
                      </>
                    )}
                    <label className="effect-confirm">
                      <input type="checkbox" name="contacted" required />
                      {t("已与对方实际沟通并核实记录", "I verified the actual exchange with this party")}
                    </label>
                  </>
                )}
              </>
            )
          )}
          <label>
            {t("办理依据", "Evidence")}
            <textarea name="evidence" required maxLength={300} rows={2} />
          </label>
          <label>
            {payment ? t("付款申请原因", "Reason for payment") : t("处理原因", "Decision reason")}
            <textarea
              name="reason"
              required={payment || !choice.recommended || kind !== a?.advice.action}
              maxLength={300}
              rows={2}
            />
          </label>
          <p className="hint">
            {t("不自动发送消息，不登记银行收付。", "No message or bank transaction will be issued.")}
          </p>
        </div>
        <FormFooter
          close={close}
          busy={submit.busy}
          error={submit.error}
          submit={
            payment ? t("提交付款申请", "Submit payment request") : t("确认登记", "Confirm record")
          }
        />
      </form>
    </Modal>
  )
}

export function Choices({ row, data, can }: { can: boolean } & Props) {
  const { t } = useLang()
  const [selected, pick] = useState(row.action || data.actions[0]?.key)
  const [show, set] = useState(false)
  const current = data.actions.find((v) => v.key === selected)
  if (!data.actions.length) return null
  return (
    <Card title={t("处理选项", "Available actions")}>
      <div className="ledger-choices">
        {data.actions.map((choice) => (
          <label key={choice.key} className={choice === current ? "picked" : ""}>
            <input
              type="radio"
              name="fin-choice"
              checked={choice === current}
              onChange={() => pick(choice.key)}
              disabled={!can}
            />
            <span>{t(...choice.title)}</span>
            {choice.recommended && (
              <small>
                <CheckCircle2 size={13} />
                {t("建议", "Suggested")}
              </small>
            )}
          </label>
        ))}
        {current && can && (
          <div className="ledger-confirm">
            <span>
              {current.key === "payment"
                ? t("送交复核，尚不付款", "Independent review, no payment")
                : t("登记整户跟进，不发送消息", "Record an account action without sending")}
            </span>
            <button className="btn primary" onClick={() => set(true)}>
              {t(...current.title)}
              <ArrowRight size={15} />
            </button>
          </div>
        )}
        {current && can && show && (
          <Confirm data={data} row={row} choice={current} close={() => set(false)} />
        )}
      </div>
    </Card>
  )
}
