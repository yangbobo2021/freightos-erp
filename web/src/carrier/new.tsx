// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang } from "../api"
import { day } from "../labels"
import { Modal, FormFooter, useSubmit, Flag } from "../ui"
import { carrierMode } from "./detect"
import { root, path, type Mode } from "./types"

export default function NewNotice({ initial = "", close }: { initial?: string; close: () => void }) {
  const { api, workspace, notice, refresh } = useApp(),
    { t } = useLang(),
    navigate = useNavigate()
  const dispatch = workspace.role === "dispatch"
  const detected = carrierMode(initial.normalize("NFKC"))
  const [mode, setMode] = useState<Mode | "">(
    detected === "pod" ? "pod" : dispatch ? "air" : detected || "",
  )
  const [file, setFile] = useState<File>()
  const [body, setBody] = useState(initial)
  const eml = file?.name.toLowerCase().endsWith(".eml")
  const save = useSubmit(async (form, key) => {
    if (!file) form.delete("file")
    if (!file && !body.trim()) throw Error(t("请提供正文或原件", "Add a message or a file"))
    if (file && file.size > 8 * 1024 * 1024) throw Error(t("原件超过 8 MB", "The file exceeds 8 MB"))
    if (eml && body.trim())
      throw Error(
        t("请移除独立正文，或选择其他附件", "Clear the pasted text or use a different attachment"),
      )
    const result = await api<{ id: number; duplicate: boolean }>(root, { data: form, key })
    if (result.duplicate)
      notice(
        t("来件已登记，已打开原记录", "This notice is already on file. Opened the existing record."),
      )
    else notice(t("已登记原件，等待核对", "Original saved for review."))
    close()
    refresh()
    navigate("/" + path(result.id))
  })
  return (
    <Modal title={t("登记承运通知", "Add carrier notice")} close={close} locked={save.busy} size="large">
      <form onSubmit={save.run}>
        <div className="modal-body form-grid">
          <label>
            {t("来件用途", "Workflow")}
            <select name="mode" required value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
              {!dispatch && <option value="">{t("请选择用途", "Choose a workflow")}</option>}
              <option value="air">{t("空运 · 航班", "Air · flight")}</option>
              {!dispatch && <option value="ocean">{t("海运 · 船期", "Ocean · sailing")}</option>}
              <option value="pod">{t("承运签收回单", "Proof of delivery")}</option>
            </select>
          </label>
          <label>
            {t("核对截止日", "Review by")}
            <input type="date" name="due_on" required defaultValue={day()} />
          </label>
          <label className="full">
            {t("承运人原件", "Carrier file")}
            <input
              type="file"
              name="file"
              accept=".eml,.pdf,.xlsx,.txt,.csv,.png,.jpg,.jpeg"
              onChange={(e) => setFile(e.target.files?.[0])}
            />
            <small>
              {t(
                "一份 EML 邮件，或 PDF、表格、文本、PNG、JPEG。上限 8 MB。",
                "One EML email, PDF, spreadsheet, text file, PNG or JPEG. Up to 8 MB.",
              )}
            </small>
          </label>
          {mode === "pod" && (
            <small className="full">
              {t(
                "保留凭单号、承运委托号或跟踪号、签收人、实收件数与带时区的签收时间。表格每行一份凭单。",
                "Include the receipt, order or tracking reference, signer, pieces received and signed time with UTC offset. Use one receipt per table row.",
              )}
            </small>
          )}
          {mode === "ocean" && (
            <small className="full">
              {t(
                "核对实船回执时请保留主提单号或订舱号。实际开航（ATD）和实际到港（ATA）应各自独占一行，写明时区。",
                "For actual vessel events, keep the master B/L or booking reference. Include ATD and ATA on separate lines with their UTC offsets.",
              )}
            </small>
          )}
          {(!eml || body.length > 0) && (
            <label className="full">
              {t("通知原文", "Original message")}
              <textarea
                name="body"
                required={!file}
                rows={7}
                value={body}
                onChange={(e) => setBody(e.target.value)}
                placeholder={
                  mode === "pod"
                    ? t(
                        "凭单号、签收人等每项一行。不同回单用独立附件或 --- 分隔。",
                        "One labelled value per line. Separate receipts with attachments or a line containing ---.",
                      )
                    : t(
                        "粘贴包含主单号、航班号或船名航次的完整通知，保留日期和时区。",
                        "Paste the full notice with the master reference, flight or voyage. Keep the original dates and time zones.",
                      )
                }
              />
              {eml && (
                <small>
                  {t(
                    "EML 已含正文，请先清空另附文字或移除邮件。",
                    "The email contains its own text. Clear this field or remove the email.",
                  )}
                </small>
              )}
            </label>
          )}
          {!eml && (
            <>
              <label>
                {t("主题（可选）", "Subject (optional)")}
                <input name="subject" maxLength={250} />
              </label>
              <label>
                {t("发件邮箱（可选）", "Sender (optional)")}
                <input name="sender" type="email" maxLength={254} />
              </label>
            </>
          )}
          <Flag>
            {t(
              "保留原件并在本机构查找班次。选定业务、预览影响并确认后才会更新内部计划。",
              "Save the original and look for matching services in this office. A schedule update requires a service, an impact review and confirmation.",
            )}
          </Flag>
        </div>
        <FormFooter
          busy={save.busy}
          close={close}
          error={save.error}
          submit={t("登记并查找班次", "Save and find services")}
        />
      </form>
    </Modal>
  )
}
