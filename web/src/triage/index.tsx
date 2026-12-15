// SPDX-FileCopyrightText: 2026 yangbobo2021
import { lazy, Suspense, useLayoutEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import {
  ArrowRight,
  FileSearch,
  ClipboardCheck,
  Files,
  FileUp,
  Inbox,
  LoaderCircle,
  Plane,
  ReceiptText,
  Ship,
  WalletCards,
  X,
} from "lucide-react"
import { useApp, useLang } from "../api"
import { day } from "../labels"
import { Flag, Modal, Spinner, useSubmit } from "../ui"
import type { MailReading } from "../receipts/data"
import { routes, warningText, payload, target, sectionName, type Reading, type Route } from "./data"
import Source from "./source"
import "./styles.css"

const Payment = lazy(() => import("../receipts/mail"))
const icons = {
  inbox: Inbox,
  air: Plane,
  ocean: Ship,
  remit: WalletCards,
  payable: ReceiptText,
  pod: ClipboardCheck,
}

type Props = { initial: string; dropped?: File; close: () => void; batch?: () => void }
type Original = { file?: File; text: string }

export default function Triage({ initial, close, batch, dropped }: Props) {
  const { t } = useLang(),
    { api } = useApp()
  const [text, write] = useState(initial),
    [file, select] = useState<File | undefined>(dropped)
  const [plan, review] = useState<Reading>()
  const [error, warn] = useState("")
  const long = Array.from(text).length > 60000
  const change = (items: FileList | null) => {
    if (!items?.length) return
    if (items.length !== 1 || !items[0].size || items[0].size > 8 * 1024 * 1024) {
      warn(t("请选择一份非空原件，最大 8 MB。", "Choose one non-empty file up to 8 MB."))
      return
    }
    select(items[0])
    warn("")
  }
  const read = useSubmit(async () => {
    if (!file && !text.trim()) return
    review(await api<Reading>("studio/triage", { data: payload(file, text) }))
  })
  if (plan)
    return <Review plan={plan} text={text} file={file} back={() => review(undefined)} close={close} />
  return (
    <Modal title={t("导入来件", "Import email")} close={close} locked={read.busy} size="large in-start">
      <form onSubmit={read.run}>
        <div className="modal-body in-block" inert={read.busy}>
          <div className="in-guide">
            <FileSearch size={18} />
            <p>
              {t(
                "在本机构核对用途和出处。读取时不会建立业务记录，也不会发送给外部模型。",
                "Review the purpose and source locally. Reading creates no business records and sends nothing to an external model.",
              )}
            </p>
          </div>
          {file ? (
            <div className="in-file">
              <FileUp size={22} />
              <div>
                <b>{file.name}</b>
                <small>{file.size.toLocaleString()} B</small>
              </div>
              <button
                className="btn"
                type="button"
                onClick={() => {
                  select(undefined)
                  warn("")
                }}
              >
                <X size={15} />
                {t("移除", "Remove")}
              </button>
            </div>
          ) : (
            <>
              <label
                className={"in-drop" + (text.trim() ? " disabled" : "")}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault()
                  if (!text.trim()) change(e.dataTransfer.files)
                }}
              >
                <FileUp size={23} />
                <b>
                  {text.trim()
                    ? t("清空正文后可上传文件", "Clear the text to upload a file")
                    : t("选择或拖入一份原件", "Choose or drop a file")}
                </b>
                <small>EML · PDF · XLSX · CSV · TXT · JPG · PNG / 8 MB</small>
                <input
                  className="in-upload"
                  type="file"
                  disabled={!!text.trim()}
                  accept=".eml,.pdf,.txt,.xlsx,.csv,.jpg,.jpeg,.png"
                  aria-label={t("来件文件", "Inbound file")}
                  onChange={(e) => {
                    change(e.target.files)
                    e.target.value = ""
                  }}
                />
              </label>
              <label className="in-label">
                {t("或粘贴来件原文", "Or paste a message")}
                <textarea
                  rows={6}
                  value={text}
                  onChange={(e) => {
                    write(e.target.value)
                    warn("")
                  }}
                  aria-invalid={long}
                  placeholder={t(
                    "粘贴委托、承运通知、签收回单、客户付款说明或供应商账单。",
                    "Paste the enquiry, carrier notice, delivery receipt, payment advice or supplier invoice.",
                  )}
                />
              </label>
            </>
          )}
          {batch && !file && !text.trim() && (
            <button type="button" className="link plain in-batch" onClick={batch}>
              <Files size={15} />
              {t("同一票有多份委托资料", "Add multiple files for one enquiry")}
            </button>
          )}
          {long && (
            <Flag danger>
              {t("请将原文控制在六万字内。", "Limit the message to 60,000 characters.")}
            </Flag>
          )}
        </div>
        <footer className="form-footer">
          {(error || read.error) && <Flag danger>{error || read.error}</Flag>}
          <div className="actions">
            <button type="button" className="btn" onClick={close} disabled={read.busy}>
              {t("取消", "Cancel")}
            </button>
            <button
              className="btn primary"
              disabled={read.busy || long || !!error || (!file && !text.trim())}
            >
              {read.busy ? <LoaderCircle className="spin" size={15} /> : <ArrowRight size={15} />}
              {t("读取并核对", "Read and review")}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  )
}

function Review({
  plan,
  close,
  back,
  text,
  file,
}: Original & { plan: Reading; close: () => void; back: () => void }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp(),
    navigate = useNavigate()
  const [route, pick] = useState<Route | null>(plan.suggested),
    [reason, explain] = useState(""),
    [part, select] = useState("")
  const [confirmed, confirm] = useState(false),
    [payment, resume] = useState<MailReading>()
  const [subject, title] = useState(""),
    [due, setDue] = useState(day()),
    [kind, assign] = useState("invoice")
  const labels = routes(t),
    warnings = warningText(t),
    choice = plan.choices.find((v) => v.route === route)
  const override = route !== null && route !== plan.suggested
  const routing = {
    route_checked: "true",
    route_stamp: plan.stamp,
    route_choice: route ?? "",
    route_reason: reason.trim(),
  }
  const needsPart = plan.eml && route === "payable"
  const timetable = route === "air" || route === "ocean" || route === "pod"
  const requiresTitle = route === "inbox" && !file
  const ready =
    !!route &&
    confirmed &&
    (!override || !!reason.trim()) &&
    (!needsPart || part !== "") &&
    (!requiresTitle || !!subject.trim()) &&
    (!timetable || !!due)
  const start = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (!payment) {
      start.current?.focus({ preventScroll: true })
      start.current?.closest("dialog")?.scrollTo(0, 0)
    }
  }, [payment])
  const save = useSubmit(async (_, key) => {
    if (!route || !ready) return
    if (route === "remit") {
      const found = await api<MailReading>("receipts/extract", { data: payload(file, text) })
      if (found.checksum !== plan.checksum)
        throw Error(t("原件已变化，请返回重新读取。", "The source changed. Go back and read it again."))
      resume(found)
      return
    }
    const data: Record<string, string> = { ...routing }
    if (timetable) {
      data.mode = route
      data.due_on = due
    }
    if (requiresTitle) data.subject = subject.trim()
    if (route === "payable") {
      data.kind = kind
      if (needsPart) data.source_part = part
    }
    const path = target(route)
    const result = await api<{ id: number; duplicate?: boolean }>(path, {
      data: payload(file, text, data, route === "payable"),
      key,
    })
    notice(
      result.duplicate
        ? t("已打开现有承运通知。", "Opened the existing carrier notice.")
        : t("已保存原件，请继续核对。", "Original saved for review."),
    )
    close()
    refresh()
    navigate("/" + path + "/" + result.id)
  })
  if (payment)
    return (
      <Suspense fallback={<Spinner />}>
        <Payment
          initial={text}
          routed={{ file, source: payment, routing, back: () => resume(undefined) }}
          close={close}
        />
      </Suspense>
    )
  return (
    <Modal
      title={t("核对来件用途", "Review inbound document")}
      size="large in-modal"
      close={close}
      locked={save.busy}
    >
      <form onSubmit={save.run}>
        <div className="modal-body in-block" inert={save.busy} aria-busy={save.busy}>
          <div className="in-summary" tabIndex={-1} ref={start}>
            <FileSearch size={20} />
            <strong>
              {plan.suggested
                ? t("建议办理", "Suggested workflow") + " · " + labels[plan.suggested][0]
                : t("请人工确认用途", "Manual selection needed")}
            </strong>
            <span>{t("本地识别", "Local reading")}</span>
          </div>
          {plan.warnings.length > 0 && (
            <ul className="in-warnings">
              {plan.warnings.map((k) => (
                <li key={k}>{warnings[k] || k}</li>
              ))}
            </ul>
          )}
          <div className="in-grid">
            <Source key={(route ?? "") + part} plan={plan} choice={choice} part={part} />
            <div className="in-fields">
              <fieldset className="in-list">
                <legend>{t("选择办理方式", "Choose a workflow")}</legend>
                {plan.choices.map((v) => {
                  const Icon = icons[v.route]
                  return (
                    <label className={"in-choice" + (route === v.route ? " current" : "")} key={v.route}>
                      <input
                        type="radio"
                        name="route"
                        value={v.route}
                        checked={route === v.route}
                        onChange={() => {
                          pick(v.route)
                          confirm(false)
                          explain("")
                          select("")
                        }}
                      />
                      <Icon size={17} />
                      <b>{labels[v.route][0]}</b>
                      {(v.explicit || v.similar) && (
                        <small>{v.explicit ? t("有线索", "Evidence") : t("用语相近", "Similar")}</small>
                      )}
                    </label>
                  )
                })}
              </fieldset>
              {route && <p className="in-comment">{labels[route][1]}</p>}
              {timetable && (
                <label className="in-label">
                  {t("核对截止日", "Review by")}
                  <input type="date" value={due} onChange={(e) => setDue(e.target.value)} required />
                </label>
              )}
              {requiresTitle && (
                <label className="in-label">
                  {t("委托主题", "Enquiry subject")}
                  <input
                    required
                    maxLength={250}
                    value={subject}
                    onChange={(e) => title(e.target.value)}
                  />
                </label>
              )}
              {needsPart && (
                <label className="in-label">
                  {t("本次核对的原件", "Document to match")}
                  <select
                    value={part}
                    onChange={(e) => {
                      select(e.target.value)
                      confirm(false)
                    }}
                    required
                  >
                    <option value="">{t("选择正文或一份附件", "Select body or one attachment")}</option>
                    {plan.sections
                      .filter((s) => s.part != null)
                      .map((s) => (
                        <option key={s.part} value={s.part!}>
                          {sectionName(t, s)}
                        </option>
                      ))}
                  </select>
                  <small>
                    {t(
                      "保留整封邮件，只匹配所选原件。",
                      "Keep the whole email. Match only the selected part.",
                    )}
                  </small>
                </label>
              )}
              {route === "payable" && (
                <label className="in-label">
                  {t("凭据类型", "Document type")}
                  <select
                    value={kind}
                    onChange={(e) => {
                      assign(e.target.value)
                      confirm(false)
                    }}
                  >
                    <option value="invoice">
                      {t("应付账单或按原文识别", "Invoice or detect from source")}
                    </option>
                    <option value="credit">{t("贷项通知", "Credit note")}</option>
                  </select>
                </label>
              )}
              {override && (
                <label className="in-label">
                  {t("选择依据", "Reason for selection")}
                  <textarea
                    maxLength={300}
                    required
                    rows={2}
                    value={reason}
                    onChange={(e) => explain(e.target.value)}
                  />
                </label>
              )}
            </div>
          </div>
          <label className="check in-confirm">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={!route || (needsPart && !part)}
              onChange={(e) => confirm(e.target.checked)}
            />
            {t("已核对原件、本次用途和办理范围。", "I checked the original, purpose and scope.")}
          </label>
        </div>
        <footer className="form-footer">
          {save.error && <Flag danger>{save.error}</Flag>}
          <div className="actions">
            <button type="button" className="btn" disabled={save.busy} onClick={back}>
              {t("上一步", "Back")}
            </button>
            <button type="submit" disabled={!ready || save.busy} className="btn primary">
              {save.busy ? <LoaderCircle size={15} className="spin" /> : <ArrowRight size={15} />}
              {route === "remit"
                ? t("核对付款明细", "Check payment details")
                : t("登记并继续", "Save and continue")}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  )
}
