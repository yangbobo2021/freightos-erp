// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, type ReactNode } from "react"
import { Send } from "lucide-react"
import { useLang, useQuery, useApp } from "../api"
import { timestamp } from "../labels"
import { Modal, FormFooter, Load, Flag, useSubmit } from "../ui"

type Entry = {
  id: number
  number: string
  version: number
  contact: string
  actor: string
  at: string
  received: string | null
  digest: string
  hidden: string | null
  reason: string
  hidden_by: string
}
type Selection<T> = {
  version: number
  digest: string
  original: T | null
  history: Entry[]
  contacts: { id: number; label: string; version: number }[]
}
type Options<T> = {
  path: string
  title: string
  published: string
  paper: (body: T) => ReactNode
  children?: ReactNode
}

function Handover<T>({
  path,
  title,
  published,
  paper,
  children,
  close,
}: Options<T> & { close: () => void }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp()
  const { data, error, retry } = useQuery<Selection<T>>(path)
  const [hide, target] = useState<Entry>()
  const send = useSubmit(async (form, key) => {
    if (!data) return
    const chosen = data.contacts.find((x) => x.id === Number(form.get("contact")))
    await api(path, {
      version: data.version,
      key,
      data: hide
        ? {
            action: "hide",
            delivery: hide.id,
            delivery_version: hide.version,
            reason: form.get("reason"),
          }
        : {
            action: "publish",
            ...Object.fromEntries(form),
            contact_version: chosen?.version,
            digest: data.digest,
          },
    })
    refresh()
    notice(hide ? t("已停止展示", "Access removed") : published)
    close()
  })
  const ready = !!data?.contacts.length && !!data.original
  return (
    <Modal title={title} size="wide" close={close} locked={send.busy}>
      {!data ? (
        <Load error={error} retry={retry} />
      ) : (
        <form onSubmit={send.run}>
          <div className="modal-body stack">
            {!hide && data.history.length > 0 && (
              <div className="stack">
                <h3>{t("发布记录", "Publication history")}</h3>
                {data.history.map((x) => (
                  <div key={x.id} className="bill-cart">
                    <div>
                      <b>{x.contact}</b>
                      <p>
                        {x.number} · {timestamp(x.at)} · {x.actor}
                      </p>
                      <small>
                        {x.received
                          ? t("已签收", "Received") + " · " + timestamp(x.received)
                          : t("未签收", "Unconfirmed")}
                        {x.hidden &&
                          " · " +
                            t("停止展示", "Access removed") +
                            " " +
                            timestamp(x.hidden) +
                            " · " +
                            x.hidden_by +
                            " · " +
                            x.reason}
                      </small>
                    </div>
                    {!x.hidden && (
                      <button className="btn" type="button" onClick={() => target(x)}>
                        {t("停止展示", "Remove access")}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
            {hide ? (
              <>
                <Flag danger>
                  {hide.contact}
                  <p>
                    {t(
                      "停止展示后对方无法再查阅。已保存的副本无法收回。",
                      "This stops further access. Downloaded copies remain with the recipient.",
                    )}
                  </p>
                </Flag>
                <label>
                  {t("停止展示的原因", "Reason for removal")}
                  <textarea name="reason" rows={3} required maxLength={300} />
                </label>
              </>
            ) : ready && data.original ? (
              <>
                <Flag>
                  {t(
                    "请逐项核对以下对客内容。仅在指定联系人的门户发布，等待对方自行签收。",
                    "Check the customer copy. Only the selected contact can view this release and confirm receipt.",
                  )}
                </Flag>
                {paper(data.original)}
                <label>
                  {t("接收人", "Recipient")}
                  <select name="contact" required defaultValue="">
                    <option value="" disabled>
                      {t("选择已核实的整户财务联系人", "Select a verified billing contact")}
                    </option>
                    {data.contacts.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </label>
                {children}
              </>
            ) : (
              <Flag>
                {data.original
                  ? t(
                      "没有其他可用接收人。请核对整户账单授权和有效期。",
                      "No other recipients. Check account-wide billing permissions and expiry.",
                    )
                  : t(
                      "本单不符合门户发布条件，请核对往来单位、业务归属和状态。",
                      "Check account name, job ownership and status before releasing.",
                    )}
              </Flag>
            )}
          </div>
          {(ready || hide) && (
            <FormFooter
              close={close}
              busy={send.busy}
              error={send.error}
              danger={!!hide}
              submit={hide ? t("确认停止展示", "Confirm removal") : t("确认发布", "Confirm release")}
            />
          )}
        </form>
      )}
    </Modal>
  )
}

export function FinancialDelivery<T>(options: Options<T>) {
  const [open, set] = useState(false)
  return (
    <>
      <button type="button" className="btn" onClick={() => set(true)}>
        <Send size={15} />
        {options.title}
      </button>
      {open && <Handover {...options} close={() => set(false)} />}
    </>
  )
}
