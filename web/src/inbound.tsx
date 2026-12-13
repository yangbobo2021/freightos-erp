// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Paperclip, FileUp, MessageSquarePlus, CornerDownRight } from "lucide-react"
import { Link } from "react-router-dom"
import { useApp, useLang, useQuery } from "./api"
import type { Mail, SourceValue, Attachment } from "./types"
import { timestamp, documents, type T } from "./labels"
import { DownloadButton, Flag, Modal, FormFooter, Load, useSubmit } from "./ui"
import { Card } from "./panels"
import "./inbound.css"

export function sourceLabel(t: T, v: SourceValue) {
  const label =
    v.source === "body"
      ? t("正文", "Body")
      : v.source === "subject"
        ? t("主题", "Subject")
        : v.source === "mail"
          ? t("邮件", "Email")
          : v.source === "previous"
            ? t("补件前", "Prior value")
            : v.source
  return v.edition ? t("补件 ", "Reply ") + v.edition + " · " + label : label
}

export function inputFiles(form: FormData, t: T, required: boolean) {
  const files = form.getAll("file").filter((f): f is File => f instanceof File && !!f.name)
  if (!files.length && required) throw Error(t("请选择至少一份原件。", "Choose at least one file."))
  if (
    files.length > 10 ||
    files.some((f) => !f.size) ||
    files.reduce((n, f) => n + f.size, 0) > 8 * 1024 * 1024
  )
    throw Error(
      t("请选择最多十份非空文件，合计不超过 8 MB。", "Select up to ten non-empty files, 8 MB total."),
    )
  return files
}

export function UploadBatch({
  reply = false,
  change,
}: {
  reply?: boolean
  change?: (files: File[]) => void
}) {
  const { t } = useLang()
  const [items, set] = useState<File[]>([])
  return (
    <div className="incoming-files">
      <label>
        <FileUp size={21} />
        <b>{t("拖入文件或点此选择", "Drop files here or browse")}</b>
        <small>{reply && "EML / "}PDF · XLSX · TXT · CSV · PNG · JPEG</small>
        <small>{t("最多十份，共 8 MB", "Up to 10 files, 8 MB total")}</small>
        <input
          name="file"
          aria-label={reply ? t("补件附件", "Reply files") : t("委托文件", "Enquiry files")}
          type="file"
          multiple
          required={!reply}
          accept={(reply ? ".eml," : "") + ".pdf,.xlsx,.txt,.csv,.png,.jpg,.jpeg"}
          onChange={(e) => {
            const next = Array.from(e.target.files || [])
            set(next)
            change?.(next)
          }}
        />
      </label>
      {items.map((f, i) => (
        <div key={i}>
          <Paperclip size={14} />
          <span>{f.name}</span>
          <small>{Math.ceil(f.size / 1024)} KB</small>
        </div>
      ))}
    </div>
  )
}

export function ReplyButton({
  row,
  disabled,
  update,
}: {
  row: Mail
  disabled: boolean
  update: (value: Mail) => void
}) {
  const { t } = useLang()
  const [opened, open] = useState(false)
  return (
    <>
      <button
        type="button"
        className="btn"
        disabled={disabled}
        title={disabled ? t("请先保存或还原核对内容", "Save or reset your review first") : undefined}
        onClick={() => open(true)}
      >
        <MessageSquarePlus size={16} />
        {t("登记补件", "Add reply")}
      </button>
      {opened && <ReplyForm row={row} update={update} close={() => open(false)} />}
    </>
  )
}

function ReplyForm({
  row,
  update,
  close,
}: {
  row: Mail
  update: (value: Mail) => void
  close: () => void
}) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const [files, set] = useState<File[]>([])
  const email = files.some((f) => /\.eml$/i.test(f.name))
  const active = row.attachments.filter((f) => !f.replaced_by)
  const submit = useSubmit(async (form, key) => {
    const selected = inputFiles(form, t, false)
    const data = new FormData()
    if (email && selected.length !== 1)
      throw Error(t("请单独上传 EML 邮件。", "Upload an EML by itself."))
    if (!email) {
      const body = String(form.get("body") || "").trim()
      const sender = String(form.get("sender") || "").trim()
      const subject = String(form.get("subject") || "").trim()
      if (!body && !selected.length)
        throw Error(t("请填写客户回复或上传文件。", "Enter the reply or upload a file."))
      if (body) data.append("body", body)
      if (sender) data.append("sender", sender)
      if (subject || !selected.length) data.append("subject", subject || "Re · " + row.number)
    }
    selected.forEach((f) => data.append("file", f))
    form.getAll("replaces").forEach((id) => data.append("replaces", id))
    data.append("evidence", String(form.get("evidence")))
    const result = await api<Mail>("inbox/" + row.id + "/reply", { version: row.version, key, data })
    update(result)
    close()
    notice(t("已收到补件，请核对更新后的委托。", "Reply recorded. Review the new evidence."))
    refresh()
  })
  return (
    <Modal title={t("登记补件", "Add reply")} locked={submit.busy} close={close}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack reply-body">
          <Flag>
            {t(
              "补件将触发重新复核，现有报价会暂停使用。旧件和原始核对记录都会保留。",
              "New evidence requires a fresh review and puts existing quotes on hold. Prior records are retained.",
            )}
          </Flag>
          <label>
            {t("补件依据", "Source reference")}
            <input
              name="evidence"
              placeholder={t(
                "客户来信编号、沟通记录或授权依据",
                "Mail reference or verified conversation",
              )}
              maxLength={300}
              required
            />
          </label>
          {!email && (
            <>
              <div className="form-grid">
                <label>
                  {t("主题", "Subject")}
                  <input name="subject" maxLength={250} placeholder={"Re · " + row.number} />
                </label>
                <label>
                  {t("回复邮箱", "Sender")}
                  <input name="sender" type="email" placeholder={row.sender} />
                </label>
              </div>
              <label>
                {t("客户回复", "Customer reply")}
                <textarea
                  name="body"
                  rows={3}
                  maxLength={60000}
                  placeholder={t(
                    "粘贴原文，或在下方附上邮件或文件。",
                    "Paste the original response or attach evidence below.",
                  )}
                />
              </label>
            </>
          )}
          <UploadBatch reply change={set} />
          {active.length > 0 && files.length > 0 && (
            <fieldset className="reply-replaces">
              <legend>{t("勾选被本次补件替换的旧附件", "Select files replaced by this reply")}</legend>
              <small>{t("未选中的附件仍然有效。", "Unselected files stay active.")}</small>
              {active.map((f, i) => (
                <label key={f.id}>
                  <input name="replaces" type="checkbox" value={f.id} />
                  {i + 1} · {f.filename} · {f.checksum.slice(0, 8)}
                </label>
              ))}
            </fieldset>
          )}
        </div>
        <FormFooter
          close={close}
          busy={submit.busy}
          error={submit.error}
          submit={t("保存补件", "Record reply")}
        />
      </form>
    </Modal>
  )
}

export function Thread({ row }: { row: Mail }) {
  const { t } = useLang(),
    { members } = useApp()
  const person = (id: number | null) => members.find((m) => m.id === id)?.name || "—"
  if (!row.replies.length && !row.requests.length && !row.client) return null
  return (
    <Card
      title={
        <>
          <CornerDownRight size={17} />
          {t("委托往来", "Correspondence")}
        </>
      }
    >
      <div className="enquiry-thread">
        {row.client && (
          <div className="client-reference">
            <strong>
              {t("客户门户", "Client portal")} · {row.client.customer}
            </strong>
            <p>
              {row.client.contact} · {row.client.number} {row.client.price && " · " + row.client.price}
            </p>
          </div>
        )}
        {row.client?.questions.map((q, k) => (
          <details key={k}>
            <summary>
              {t("向客户提问", "Question")} ·{" "}
              {q.answered_id ? t("已答复", "Answered") : t("待答复", "Open")}
            </summary>
            <small>{timestamp(q.created_at)}</small>
            <p className="raw-text">{q.message}</p>
          </details>
        ))}
        {row.requests.map((item) => (
          <Link key={item.id} to={"/tasks/" + item.id}>
            <span>{item.title}</span>
            <small>
              {person(item.owner_id)} · {item.number} ·{" "}
              {item.completed_at ? t("已处理", "Done") : item.due_on}
            </small>
          </Link>
        ))}
        {row.replies.map((reply, index) => (
          <details key={reply.id} open={!index}>
            <summary>
              {t("补件 ", "Reply ")}
              {reply.edition} · {reply.subject}
            </summary>
            <small>
              {timestamp(reply.created_at)} ·{" "}
              {reply.portal ? row.client?.contact : person(reply.received_by)}{" "}
              {reply.sender && " · " + reply.sender}
            </small>
            <p className="raw-text">{reply.body}</p>
            <div className="thread-reason">{reply.evidence}</div>
            {reply.source_name && (
              <DownloadButton
                name={reply.source_name}
                path={"inbox/" + row.id + "/reply_file?id=" + reply.id}
              />
            )}
            <div className="file-hash">SHA-256 · {reply.source_hash}</div>
          </details>
        ))}
      </div>
    </Card>
  )
}

export function AttachmentEvidence({
  row,
  file,
  scan,
  working,
}: {
  row: Mail
  file: Attachment
  scan?: () => void
  working: boolean
}) {
  const { t } = useLang()
  const [show, toggle] = useState(false)
  const path = "inbox/" + row.id
  const url = path + "/attachment?id=" + file.id
  const photo = file.mime.startsWith("image/")
  const data = useQuery<{ text: string }>(show && !photo ? path + "/preview?id=" + file.id : null)
  const reply = row.replies.find((r) => r.id === file.reply)
  return (
    <div className="attachment-evidence">
      <div className="attachment">
        <div>
          <strong>{file.filename}</strong>
          <small>
            {t(...documents[file.kind])} ·{" "}
            {reply ? t("补件 ", "Reply ") + reply.edition : t("首次来件", "Original")}{" "}
            {file.replaced_by && " · " + t("已被替换", "Replaced")}
          </small>
        </div>
        <div className="actions">
          <button className="btn tiny" onClick={() => toggle((v) => !v)} aria-expanded={show}>
            {show ? t("收起", "Hide") : t("查看", "View")}
          </button>
          {scan && !file.replaced_by && (photo || file.mime === "application/pdf") && (
            <button className="btn tiny" type="button" onClick={scan} disabled={working}>
              {t("本机识别", "Local OCR")}
            </button>
          )}
          <DownloadButton name={file.filename} path={url} />
        </div>
      </div>
      {show && (
        <div className="file-text">
          {photo ? (
            <OriginalImage name={file.filename} path={url} mime={file.mime} />
          ) : data.data ? (
            <p className="raw-text">
              {data.data.text ||
                t("未读取到文字，请查看原件。", "No text detected. Check the original.")}
            </p>
          ) : (
            <Load error={data.error} />
          )}
          <div className="file-hash">SHA-256 · {file.checksum}</div>
        </div>
      )}
    </div>
  )
}

export function OriginalImage({ path, name, mime }: { path: string; name: string; mime: string }) {
  const { api } = useApp()
  const [url, set] = useState("")
  const [error, fail] = useState("")
  useEffect(() => {
    const ctrl = new AbortController()
    let source = ""
    api<Blob>(path, { signal: ctrl.signal, download: true })
      .then((blob) => {
        if (!ctrl.signal.aborted) {
          source = URL.createObjectURL(blob.slice(0, blob.size, mime))
          set(source)
        }
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) fail(e.message)
      })
    return () => {
      ctrl.abort()
      if (source) URL.revokeObjectURL(source)
    }
  }, [api, path, mime])
  return url ? <img className="doc-image" src={url} alt={name} /> : <Load error={error} />
}

export function AskClient({
  row,
  disabled,
  update,
}: {
  row: Mail
  disabled: boolean
  update: (r: Mail) => void
}) {
  const { t, lang } = useLang(),
    { api, refresh, notice } = useApp()
  const [opened, show] = useState(false),
    [message, set] = useState("")
  function close() {
    show(false)
  }
  const { busy, error, run } = useSubmit(async (form, key) => {
    const result = await api<Mail>("inbox/" + row.id + "/ask", {
      data: { message: form.get("message") },
      version: row.version,
      key,
    })
    update(result)
    refresh()
    notice(t("已发布到客户门户", "Delivered to client portal"))
    close()
  })
  const info = row.client
  if (!info) return null
  return (
    <>
      <button
        type="button"
        className="btn"
        disabled={disabled}
        onClick={() => {
          set(info.suggestion[lang] || "")
          show(true)
        }}
      >
        <MessageSquarePlus size={16} />
        {t("向客户提问", "Ask client")}
      </button>
      {opened && (
        <Modal title={t("向客户提问", "Ask client")} close={close} locked={busy}>
          <form onSubmit={run}>
            <div className="modal-body stack">
              <p>
                {info.customer} · {info.contact} · {info.number}
              </p>
              <p className="hint">
                {t(
                  "请核对待补项。提交后该联系人可在门户看到下方问题。",
                  "Verify the missing information. The recipient will see this message in the portal.",
                )}
              </p>
              {info.suggestion.zh && (
                <div className="actions">
                  <button type="button" className="link" onClick={() => set(info.suggestion.zh || "")}>
                    {t("中文建议", "Chinese draft")}
                  </button>
                  <button type="button" className="link" onClick={() => set(info.suggestion.en || "")}>
                    {t("英文建议", "English draft")}
                  </button>
                </div>
              )}
              <label>
                {t("对客问题", "Question")}
                <textarea
                  name="message"
                  value={message}
                  onChange={(e) => set(e.target.value)}
                  rows={6}
                  required
                  maxLength={1500}
                />
              </label>
            </div>
            <FormFooter
              submit={t("发布问题", "Publish question")}
              close={close}
              busy={busy}
              error={error}
            />
          </form>
        </Modal>
      )}
    </>
  )
}
