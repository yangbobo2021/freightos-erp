// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, type ReactNode } from "react"
import { Download } from "lucide-react"
import { useLang, saveBlob } from "../api"
import { useSubmit, FormFooter, Modal } from "../ui"
import { usePortal } from "./runtime"

type Payload = Record<string, unknown>
type ActionProps = {
  title: string
  path: string
  version?: number
  values: Payload
  submit?: string
  help?: ReactNode
  children?: ReactNode
  danger?: boolean
  label?: string
  optional?: boolean
  max?: number
  style?: string
  done?: () => void
}

function Reply({
  close,
  title,
  path,
  version,
  values,
  children,
  help,
  submit,
  danger,
  label,
  optional,
  max = 300,
  done,
}: ActionProps & { close: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = usePortal()
  const { busy, run, error } = useSubmit(async (form, key) => {
    const data = { ...values, ...Object.fromEntries(form) }
    await api("client/" + path, { data, key, version })
    refresh()
    notice(t("已提交", "Submitted"))
    close()
    done?.()
  })
  return (
    <Modal title={title} close={close} locked={busy}>
      <form onSubmit={run}>
        <div className="modal-body stack">
          {help && <div className="client-help">{help}</div>}
          {children}
          <label>
            {label || t("回复内容", "Your reply")}
            <textarea name="note" rows={4} maxLength={max} required={!optional} />
          </label>
        </div>
        <FormFooter
          busy={busy}
          close={close}
          submit={submit || t("提交", "Submit")}
          error={error}
          danger={danger}
        />
      </form>
    </Modal>
  )
}
export function Action(props: ActionProps) {
  const [open, set] = useState(false)
  return (
    <>
      <button type="button" className={props.style || "btn"} onClick={() => set(true)}>
        {props.title}
      </button>
      {open && <Reply {...props} close={() => set(false)} />}
    </>
  )
}

export function ClientFile({
  path,
  name,
  checksum,
  title,
}: {
  path: string
  name: string
  checksum?: string
  title?: string
}) {
  const { t } = useLang(),
    { api, notice } = usePortal()
  const [busy, set] = useState(false)
  async function download() {
    set(true)
    try {
      const blob = await api<Blob>("client/" + path, { download: true })
      if (checksum) {
        const value = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer())
        const actual = [...new Uint8Array(value)].map((v) => v.toString(16).padStart(2, "0")).join("")
        if (actual !== checksum)
          throw Error(
            t("文件校验失败，请联系货代。", "File verification failed. Please contact your forwarder."),
          )
      }
      saveBlob(blob, name)
    } catch (e) {
      notice((e as Error).message)
    } finally {
      set(false)
    }
  }
  return (
    <button className="btn" onClick={download} disabled={busy}>
      <Download size={15} />
      {title || t("下载", "Download")}
    </button>
  )
}
