// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useApp, useLang } from "../api"
import { Modal, FormFooter, useSubmit, Flag } from "../ui"
import { Exchange, type Message } from "../client/statementcopy"
import type { Edition } from "./data"

export type Thread = {
  id: number
  version: number
  contact: string
  status: string
  closed: boolean
  messages: Message[]
}
function Reply({ st, item, close }: { st: Edition; item: Thread; close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const answer = useSubmit(async (form, key) => {
    await api("statements/" + st.id + "/portal", {
      key,
      version: st.version,
      data: {
        action: "answer",
        delivery: item.id,
        delivery_version: item.version,
        ...Object.fromEntries(form),
      },
    })
    notice(t("已记录答复", "Response saved"))
    refresh()
    close()
  })
  return (
    <Modal title={t("答复对账差异", "Respond to discrepancy")} close={close} locked={answer.busy}>
      <form onSubmit={answer.run}>
        <div className="modal-body stack">
          <b>
            {item.contact} · {st.number}
          </b>
          <p>{item.messages.at(-1)?.note}</p>
          {item.closed && (
            <Flag>
              {t(
                "此交付已更新或停止展示，另行核对最新交付及联系结果。",
                "Superseded or hidden. Check the latest release and follow up separately.",
              )}
            </Flag>
          )}
          <label>
            {t("核对依据（内部）", "Internal evidence")}
            <textarea rows={2} required maxLength={300} name="evidence" />
          </label>
          <label>
            {t("答复客户", "Response for the customer")}
            <textarea rows={4} required maxLength={600} name="note" />
          </label>
        </div>
        <FormFooter
          close={close}
          error={answer.error}
          busy={answer.busy}
          submit={t("确认答复", "Confirm reply")}
        />
      </form>
    </Modal>
  )
}
export function Threads({ st }: { st: Edition }) {
  const { t } = useLang()
  const [item, set] = useState<Thread>()
  return (
    <div className="stack sc-account noprint">
      {st.threads?.map((x) => (
        <section className="sc-answer" key={x.id}>
          <div className="if-ends">
            <b>{x.contact}</b>
            {x.status === "issue" && (
              <button className="btn primary" onClick={() => set(x)}>
                {t("答复对账差异", "Respond to discrepancy")}
              </button>
            )}
          </div>
          <Exchange list={x.messages} />
        </section>
      ))}
      {item && <Reply st={st} item={item} close={() => set(undefined)} />}
    </div>
  )
}
