// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Settings2 } from "lucide-react"
import { useApp, useLang } from "../api"
import { timestamp } from "../labels"
import { describe } from "../movement"
import type { HistorySetting, Mail } from "../types"
import { FormFooter, Modal, useSubmit } from "../ui"
import { label } from "./scope"

type Info = { mail: Mail; setting: HistorySetting }
function Change({ mail, setting, close }: Info & { close: () => void }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp()
  const submit = useSubmit(async (form, key) => {
    const disabled = form.getAll("disabled").map(String)
    if (JSON.stringify(disabled) === JSON.stringify(setting.disabled))
      throw Error(t("请更改要暂停或恢复的字段。", "Select at least one field to stop or resume."))
    await api("inbox/" + mail.id + "/history-fields", {
      key,
      version: mail.version,
      data: { disabled, reason: form.get("reason"), revision: setting.revision },
    })
    notice(t("已更新后续委托的历史引用范围。", "Future enquiries will use the updated settings."))
    refresh()
    close()
  })
  return (
    <Modal title={t("设置历史引用", "History settings")} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <p>
            <b>{mail.number}</b> ·{" "}
            {t(
              "勾选要暂停引用的字段。取消勾选可以恢复。原委托、报价和已成交单票的内容不变。",
              "Check fields to exclude from future suggestions. Clear to restore eligibility. The original enquiry, quotes and shipments stay unchanged.",
            )}
          </p>
          <div className="recall-options">
            {setting.keys.map((k) => (
              <label key={k} className="check">
                <input
                  type="checkbox"
                  name="disabled"
                  value={k}
                  defaultChecked={setting.disabled.includes(k)}
                />
                <span>
                  <b>{label(t, k, mail.fields.mode)}</b> · {describe(t, k, mail.fields[k] || "—")}
                  {setting.copied.includes(k) && (
                    <small>
                      {t("沿用值，已排除独立计数", "Inherited. Excluded from independent counts.")}
                    </small>
                  )}
                </span>
              </label>
            ))}
          </div>
          <label>
            {t("变更原因", "Reason for change")}
            <textarea name="reason" rows={2} maxLength={300} required />
          </label>
        </div>
        <FormFooter
          busy={submit.busy}
          error={submit.error}
          close={close}
          submit={t("保存引用设置", "Save settings")}
        />
      </form>
    </Modal>
  )
}

export function ReuseControl({ mail, setting, locked }: Info & { locked: boolean }) {
  const { t } = useLang(),
    [open, show] = useState(false)
  const list = (keys: string[]) => keys.map((k) => label(t, k, mail.fields.mode)).join(" · ")
  return (
    <section className="recall-control">
      <div>
        <h3>{t("供后续委托参考", "Future suggestions")}</h3>
        {setting.editable && (
          <button type="button" className="link" disabled={locked} onClick={() => show(true)}>
            <Settings2 size={14} />
            {t("设置历史引用", "History settings")}
          </button>
        )}
      </div>
      {setting.disabled.length > 0 ? (
        <p>
          <b>{t("已暂停", "Excluded")}</b> · {list(setting.disabled)}
        </p>
      ) : (
        <p>
          {t(
            "同一客户和发件人的相似委托可参考已核实的值。",
            "Similar enquiries from the same sender and customer may refer to these verified values.",
          )}
        </p>
      )}
      {setting.copied.length > 0 && (
        <p>
          {t("已沿用历史，不计入独立依据", "Already inherited and excluded from independent counts")} ·{" "}
          {list(setting.copied)}
        </p>
      )}
      {setting.updated_at && setting.reason && (
        <small>
          {timestamp(setting.updated_at)} · {setting.actor} · {setting.reason}
        </small>
      )}
      {open && <Change mail={mail} setting={setting} close={() => show(false)} />}
    </section>
  )
}
