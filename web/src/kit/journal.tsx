// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { CheckCheck, CloudUpload, LockKeyhole, MapPin, Trash2 } from "lucide-react"
import { useLang } from "../api"
import { Flag, FormFooter, Modal, useSubmit } from "../ui"
import { timestamp } from "../labels"
import { defaults, Fields } from "../work/inputs"
import type { Values } from "../work/types"
import { erase, write, type Vault } from "./vault"
import { progress, edit, transfer, type Action, type RecordBook } from "./book"

type Request = { action: Action; index?: number }
type Lock = (removed?: boolean) => void

function Editor({
  book,
  request,
  close,
  save,
}: {
  book: RecordBook
  request: Request
  close: () => void
  save: (next: RecordBook) => Promise<void>
}) {
  const { t } = useLang()
  const { action, index } = request
  const form = book.forms[action]
  const original = index === undefined ? undefined : book.items[index]
  const sequence = original?.data.sequence ?? progress(book, t).stop!.sequence
  const x = book.stops.find((s) => s.sequence === Number(sequence))!
  const [data, change] = useState<Values>(() => defaults(form.fields, original?.data || { sequence }))
  const submit = useSubmit(async () => {
    const next = edit(book, action, data, t, index)
    await save(next)
    close()
  })
  return (
    <Modal title={t(...form.title)} close={close} locked={submit.busy}>
      <form className="work-act" onSubmit={submit.run}>
        <div className="modal-body stack">
          <p>
            <b>
              {x.sequence} · {x.site}
            </b>{" "}
            · {x.name} {x.order && " · " + x.order}
          </p>
          {form.help[0] && <p className="hint">{t(...form.help)}</p>}
          {original?.rejected && <Flag danger>{original.rejected}</Flag>}
          <Fields
            fields={form.fields.filter((f) => f.name !== "sequence")}
            data={data}
            path=""
            change={(k, v) => change((prev) => ({ ...prev, [k]: v }))}
          />
          <p className="hint">
            {t(
              "记录实际发生的操作。离线记录不能替代正式放行或现场调度指令。",
              "Record actual events only. A local entry cannot authorise release or replace dispatch instructions.",
            )}
          </p>
        </div>
        <FormFooter
          close={close}
          busy={submit.busy}
          error={submit.error}
          submit={t("存入待补传", "Save for upload")}
        />
      </form>
    </Modal>
  )
}

function Remove({ v, close, lock }: { v: Vault; close: () => void; lock: Lock }) {
  const { t } = useLang()
  const n = v.book.items.filter((x) => !x.ack).length
  const submit = useSubmit(async (data) => {
    if (data.get("confirm") !== v.book.number) throw Error(t("请核对运次编号。", "Check trip number."))
    await erase(v)
    lock(true)
  })
  return (
    <Modal title={t("移除本机记录", "Remove local records")} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          {n > 0 && (
            <Flag danger>
              {n}{" "}
              {t(
                "条待补传内容将永久丢失。请先核实服务端结果并妥善保管原件。",
                "unsent entries will be lost. Verify receipt and retain originals first.",
              )}
            </Flag>
          )}
          <p>
            {t(
              "只删除本机副本，已获回执的正式记录仍保留。输入运次编号以确认。",
              "Only the local copy will be removed. Enter the trip number to confirm.",
            )}
          </p>
          <label>
            {v.book.number}
            <input name="confirm" autoComplete="off" required />
          </label>
        </div>
        <FormFooter
          danger
          busy={submit.busy}
          close={close}
          error={submit.error}
          submit={t("确认移除", "Remove permanently")}
        />
      </form>
    </Modal>
  )
}

export default function Journal({
  initial,
  lock,
  online,
}: {
  initial: Vault
  lock: Lock
  online: boolean
}) {
  const { t, lang } = useLang()
  const [v, apply] = useState(initial)
  const [error, fail] = useState("")
  const [busy, bump] = useState(false)
  const [request, open] = useState<Request>()
  const [removing, remove] = useState(false)
  const [retry, wake] = useState(0)
  const blocker = useRef(false)
  const aborted = useRef(new AbortController())
  const b = v.book
  const { stop: x, actions, hold, km } = progress(b, t)
  const pending = b.items.filter((x) => !x.ack)
  const rejected = pending.some((x) => x.rejected)
  const save = async (book: RecordBook) => {
    if (blocker.current) throw Error(t("正在补传", "Uploading"))
    blocker.current = true
    try {
      apply(await write(v, book))
      fail("")
      wake((k) => k + 1)
    } finally {
      blocker.current = false
    }
  }
  function sync() {
    if (
      blocker.current ||
      request ||
      removing ||
      !pending.length ||
      !navigator.onLine ||
      document.hidden ||
      rejected
    )
      return
    blocker.current = true
    bump(true)
    fail("")
    transfer(v, lang, t, apply, aborted.current.signal)
      .catch((e) => fail(e.message))
      .finally(() => {
        blocker.current = false
        bump(false)
      })
  }
  useEffect(() => {
    const controller = aborted.current
    let timer: number
    function reset() {
      clearTimeout(timer)
      timer = window.setTimeout(() => lock(), document.hidden ? 60000 : 600000)
    }
    const listen = ["visibilitychange", "keydown", "pointerdown", "input"]
    for (const name of listen) document.addEventListener(name, reset)
    reset()
    const freeze = () => lock()
    window.addEventListener("pagehide", freeze)
    return () => {
      controller.abort()
      clearTimeout(timer)
      for (const name of listen) document.removeEventListener(name, reset)
      window.removeEventListener("pagehide", freeze)
    }
  }, [])
  useEffect(() => {
    if (online && !request && !removing) sync()
  }, [online, retry, request, removing])
  useEffect(() => {
    const resume = () => {
      if (!document.hidden) wake((n) => n + 1)
    }
    document.addEventListener("visibilitychange", resume)
    return () => document.removeEventListener("visibilitychange", resume)
  }, [])
  const dropLast = async () => {
    if (!window.confirm(t("撤回本机最后一条未发送的记录？", "Remove the last unsent entry?"))) return
    try {
      await save({ ...b, items: b.items.slice(0, -1) })
    } catch (e) {
      fail((e as Error).message)
    }
  }
  return (
    <>
      <section>
        <div className="kit-row">
          <div>
            <h1>{b.number}</h1>
            <p>
              {b.company} · {b.operator}
            </p>
          </div>
          <button className="btn" onClick={() => lock()}>
            <LockKeyhole size={15} />
            {t("锁定", "Lock")}
          </button>
        </div>
        <div className="kit-row">
          <strong role="status">
            {busy ? t("补传中", "Syncing") : t("待补传", "Queued")} · {pending.length}
          </strong>
          <button
            className="btn"
            disabled={!online || busy || !pending.length || rejected}
            onClick={sync}
          >
            <CloudUpload size={16} />
            {t("立即补传", "Sync now")}
          </button>
        </div>
        {error && (
          <p role="alert" className="negative">
            {error}
          </p>
        )}
        {rejected && (
          <Flag danger>
            {t("补传已暂停。请核实未通过的记录并修正。", "Upload paused. Review the rejected entry.")}
          </Flag>
        )}
        <p className="hint">
          {t(
            "仅记录现场实绩。以服务端回执为准，调度变更须联网核实。",
            "Record actuals only. Check dispatch updates online and verify server receipts.",
          )}
        </p>
      </section>
      {x && !hold ? (
        <section className="kit-stop">
          <div className="kit-row">
            <b>
              <MapPin size={16} />
              {t("站序", "Stop")} {x.sequence} · {t(...x.label)}
            </b>
            <span>
              {b.plate} · {km} km
            </span>
          </div>
          <div>
            <h2>
              {x.site} · {x.name}
            </h2>
            <p>{x.address}</p>
          </div>
          {x.order && (
            <div className="kit-order">
              <strong>{x.order}</strong>
              <span>
                {x.goods} · {x.pieces} / {x.expected} {t("件", "pcs")}
              </span>
              <p>{x.slot.join(" → ")}</p>
              {x.appointment && (
                <p>
                  {t("预约", "Appointment")} · {x.appointment}
                </p>
              )}
            </div>
          )}
          {(x.note || x.instructions) && <p>{[x.note, x.instructions].filter(Boolean).join(" · ")}</p>}
          <div className="kit-actions">
            {actions.map((a, i) => (
              <button
                className={"btn " + (i ? "negative" : "primary")}
                key={a}
                disabled={busy || rejected}
                onClick={() => open({ action: a })}
              >
                {t(...b.forms[a].title)}
              </button>
            ))}
          </div>
        </section>
      ) : (
        <section>
          <b>
            {hold
              ? t(
                  "已记录异常，请联系调度并等候核实。",
                  "Incident recorded. Contact dispatch for review.",
                )
              : pending.length
                ? t("本站序已记录完毕，仍有待补传内容。", "All stops recorded. Upload still pending.")
                : t("全部站次已获回执", "All stops acknowledged")}
          </b>
        </section>
      )}
      <section className="kit-log">
        <div className="kit-row">
          <strong>{t("本机流水", "Local journal")}</strong>
          <small>
            {t("准备时间", "Prepared")} · {timestamp(b.at)}
          </small>
        </div>
        {!b.items.length && <p>{t("未保存现场记录", "No events recorded")}</p>}
        {b.items.map((m, i) => (
          <details key={m.key}>
            <summary>
              <span>
                {String(m.data.sequence)} · {t(...b.forms[m.action].title)}{" "}
                {m.data.pieces ? " · " + String(m.data.pieces) : ""}
              </span>
              <b className={m.ack ? "posted" : "unposted"}>
                {m.ack ? (
                  <>
                    <CheckCheck size={14} />
                    {m.ack.event}
                  </>
                ) : m.rejected ? (
                  t("未通过", "Rejected")
                ) : m.attempted ? (
                  t("待核实回执", "Receipt pending")
                ) : (
                  t("待补传", "Queued")
                )}
              </b>
            </summary>
            {Object.entries(m.data).map(([key, value]) => {
              if (!value) return null
              const spec = b.forms[m.action].fields.find((f) => f.name === key)
              if (!spec) return null
              if (["signature", "photo"].includes(key))
                return <img key={key} src={String(value)} alt={t(...spec.label)} />
              const choice = spec.options?.find((o) => o[0] === value)
              return (
                <p key={key}>
                  {t(...spec.label)} · {choice ? t(...choice[1]) : String(value)}
                </p>
              )
            })}
            {m.ack && (
              <p>
                {t("收到回执", "Acknowledged")} · {timestamp(m.ack.at)} · v{m.ack.version}
              </p>
            )}
            {m.rejected && (
              <>
                <p className="negative">{m.rejected}</p>
                <button className="btn" onClick={() => open({ action: m.action, index: i })}>
                  {t("修正并重传", "Correct and retry")}
                </button>
              </>
            )}
            {i === b.items.length - 1 && !m.ack && (!m.attempted || m.rejected) && (
              <button className="link negative" disabled={busy} onClick={dropLast}>
                {t("撤回本机末条", "Undo last local entry")}
              </button>
            )}
          </details>
        ))}
        <div className="kit-row">
          <a href={"/work/road-runs/" + b.run} className="link">
            {t("核对线上运次", "Review live trip")}
          </a>
          <button className="btn" disabled={busy} onClick={() => remove(true)}>
            <Trash2 size={14} />
            {t("移除本机记录", "Remove local records")}
          </button>
        </div>
      </section>
      {request && <Editor book={b} request={request} close={() => open(undefined)} save={save} />}
      {removing && <Remove v={v} close={() => remove(false)} lock={lock} />}
    </>
  )
}
