// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"
import { CheckCheck, CircleStop, LocateFixed, MessagesSquare, RefreshCw, Send } from "lucide-react"
import { useApp, useLang, useResource } from "../api"
import { timestamp } from "../labels"
import { useSubmit } from "../ui"
import type { Phrase } from "./types"
import "./channel.css"

type Inbox = {
  unread: number
  trips: { id: number; number: string; count: number; priority: number; at: string }[]
}
type Message = {
  id: number
  by: string
  at: string
  byReader: string
  seen?: string
  crew: boolean
  body: string
  priority: boolean
}
type Signal = {
  site: string
  at: string
  entered?: string
  meters: number
  accuracy: number
  radius: number
  fence: string
  status: string
  stale: boolean
  eta?: string
  basis: { samples: number; drive: number; remaining?: number }
}
type Feed = {
  state: string
  sequence: number
  version: number
  site: string
  live: boolean
  position?: Signal
  messages: Message[]
  more: boolean
}

function useChannel<T>(url: string, pause = false) {
  const { api, revision } = useApp()
  const record = useResource<T>(api, url, revision)
  const update = record.retry
  useEffect(() => {
    if (pause) return
    const poll = () => {
      if (!document.hidden && navigator.onLine) update()
    }
    const timer = window.setInterval(poll, 12000)
    window.addEventListener("online", poll)
    document.addEventListener("visibilitychange", poll)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener("online", poll)
      document.removeEventListener("visibilitychange", poll)
    }
  }, [update, pause])
  return record
}

export function WaitingMessages() {
  const { t } = useLang()
  const { data: d } = useChannel<Inbox>("field")
  if (!d?.unread) return null
  return (
    <aside className="channel waiting noprint">
      <strong>
        <MessagesSquare size={18} />
        {t("待确认消息", "Awaiting acknowledgment")} · {d.unread}
      </strong>
      {d.trips.map((v) => (
        <Link
          key={v.id}
          to={"/work/road-runs/" + v.id}
          className={"btn" + (v.priority ? " negative" : "")}
        >
          {v.number} · {v.count}
          {v.priority ? " · " + t("优先", "Priority") : ""}
        </Link>
      ))}
    </aside>
  )
}

const statuses: Record<string, Phrase> = {
  mismatch: ["与已登记到场地点不符，请核实", "Location conflicts with arrival. Please check."],
  onsite: ["已登记到场", "Arrival recorded"],
  candidate: ["已进入围栏，待核实到场", "Inside the fence. Confirm actual arrival."],
  uncertain: ["位置待核对", "Insufficient precision"],
  review: ["偏离预计区间，请核实", "Off planned corridor. Please check."],
  late: ["有错过窗口风险", "At risk of missing window"],
  estimate: ["预计在窗口内", "Within estimated window"],
}
const fences: Record<string, Phrase> = {
  inside: ["围栏内", "Inside"],
  outside: ["围栏外", "Outside"],
  boundary: ["边界不确定", "Boundary uncertain"],
}

function Reading({ p }: { p: Signal }) {
  const { t } = useLang()
  const expired = p.stale || Date.now() - Date.parse(p.at) > 300000
  return (
    <div className="field-fix">
      <b>
        {p.site} · {t(...fences[p.fence])} · {t("直距", "Direct")} {p.meters} m
      </b>
      <span className={expired || ["mismatch", "review", "late"].includes(p.status) ? "negative" : ""}>
        {expired ? t("读数过期", "Stale reading") : t(...statuses[p.status])}
      </span>
      {!expired && p.eta && (
        <span>
          {t("预估到站", "Estimated arrival")} {timestamp(p.eta)} · {p.basis.remaining} min
        </span>
      )}
      <small>
        {timestamp(p.at)} · ±{p.accuracy} m · {t("围栏半径", "Fence radius")} {p.radius} m
      </small>
      {!expired && p.eta && (
        <small>
          {t("按站点直距比例与路段用时估算", "Direct-distance fraction of leg estimate")} ·{" "}
          {p.basis.drive} min · {t("历史样本", "Samples")} {p.basis.samples}
        </small>
      )}
    </div>
  )
}

function Locate({ url, sequence, update }: { url: string; sequence: number; update: () => void }) {
  const { api } = useApp()
  const { t } = useLang()
  const [message, say] = useState("")
  const [mode, setMode] = useState<"once" | "watch">()
  const [consent, allow] = useState(false)
  useEffect(() => {
    if (!mode) return
    const geo = navigator.geolocation
    const fail = (text: string) => {
      say(text)
      setMode(undefined)
    }
    if (!geo || !window.isSecureContext || document.hidden) {
      fail(
        t(
          "请在前台通过 HTTPS 或本机打开。",
          "Open this page over HTTPS or localhost in the foreground.",
        ),
      )
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    let last = 0,
      sending = false
    const receive = async (p: GeolocationPosition) => {
      if (signal.aborted || document.hidden || sending || Date.now() - last < 30000) return
      const c = p.coords
      last = Date.now()
      sending = true
      try {
        await api(url, {
          signal,
          data: {
            kind: "position",
            mode,
            sequence,
            authorised: true,
            at: new Date(p.timestamp).toISOString(),
            lat: c.latitude.toFixed(6),
            lon: c.longitude.toFixed(6),
            accuracy: c.accuracy.toFixed(1),
          },
        })
        if (!signal.aborted) {
          update()
          say(t("位置已核对", "Location checked"))
          if (mode === "once") setMode(undefined)
        }
      } catch (e) {
        if (!signal.aborted) fail((e as Error).message)
      } finally {
        sending = false
      }
    }
    const stop = () => {
      controller.abort()
      setMode(undefined)
      allow(false)
    }
    const hide = () => {
      if (document.hidden) stop()
    }
    const timer = window.setTimeout(stop, 15 * 60 * 1000)
    const watch = geo.watchPosition(
      receive,
      () => {
        if (!signal.aborted)
          fail(
            t(
              "无法取得定位，仍可按现场凭据登记。",
              "Location unavailable. You can still record the visit manually.",
            ),
          )
      },
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 },
    )
    document.addEventListener("visibilitychange", hide)
    window.addEventListener("offline", stop)
    return () => {
      controller.abort()
      geo.clearWatch(watch)
      window.clearTimeout(timer)
      window.removeEventListener("offline", stop)
      document.removeEventListener("visibilitychange", hide)
    }
  }, [mode, url, api, sequence, t, update])
  return (
    <div className="field-location">
      {mode ? (
        <button
          className="btn negative"
          onClick={() => {
            setMode(undefined)
            allow(false)
            say("")
          }}
        >
          <CircleStop size={16} />
          {t("停止分享", "Stop sharing")}
        </button>
      ) : (
        <>
          <label>
            <input type="checkbox" checked={consent} onChange={(e) => allow(e.target.checked)} />
            {t(
              "同意为本站分享位置。仅保存距离、精度和围栏判断等结果。",
              "Share position for this stop. Only the distance, accuracy and derived indicators are retained.",
            )}
          </label>
          <button
            className="btn"
            disabled={!consent}
            onClick={() => {
              say("")
              setMode("once")
            }}
          >
            <LocateFixed size={16} />
            {t("核对一次", "Check once")}
          </button>
          <button
            className="btn"
            disabled={!consent}
            onClick={() => {
              say("")
              setMode("watch")
            }}
          >
            {t("前台分享 15 分钟", "Share in foreground for 15 min")}
          </button>
        </>
      )}
      {message && <small role="status">{message}</small>}
    </div>
  )
}

function Composer({ url, update }: { url: string; update: () => void }) {
  const { api } = useApp()
  const { t } = useLang()
  const [body, type] = useState("")
  const [priority, mark] = useState(false)
  const send = useSubmit(async (_, key) => {
    await api(url, { key, data: { kind: "message", priority, body } })
    type("")
    mark(false)
    update()
  })
  return (
    <form className="field-write" onSubmit={send.run}>
      <input
        aria-label={t("给对方留言", "Message")}
        placeholder={t("补充现场情况或调度要求…", "Add a dispatch or site update…")}
        required
        maxLength={600}
        disabled={send.busy}
        value={body}
        onChange={(e) => type(e.target.value)}
      />
      <label>
        <input
          type="checkbox"
          disabled={send.busy}
          checked={priority}
          onChange={(e) => mark(e.target.checked)}
        />
        {t("优先", "Priority")}
      </label>
      <button className="btn primary" disabled={send.busy || !body.trim()}>
        <Send size={14} />
        {t("发送", "Send")}
      </button>
      {send.error && (
        <span role="alert" className="negative">
          {send.error}
        </span>
      )}
    </form>
  )
}

export function DispatchChannel({
  id,
  version,
  reload,
}: {
  id: string
  version: number
  reload: () => void
}) {
  const { workspace, api, notice } = useApp()
  const { t } = useLang()
  const crew = workspace.role === "driver"
  const readonly = workspace.role === "auditor"
  const [before, go] = useState<number>()
  const [expanded, show] = useState(false)
  const url = "field/" + id
  const feed = useChannel<Feed>(url + (before ? "?before=" + before : ""), !!before)
  const busy = useRef(false)
  const confirm = async (message: number) => {
    if (busy.current) return
    busy.current = true
    try {
      await api(url, { data: { kind: "ack", message } })
      feed.retry()
    } catch (e) {
      notice((e as Error).message, true)
    } finally {
      busy.current = false
    }
  }
  const d = feed.data
  if (!d)
    return feed.error ? (
      <button className="link" onClick={feed.retry}>
        {t("重试加载运次通讯", "Retry trip communications")}
      </button>
    ) : null
  const changed = version !== d.version
  const pending = d.messages.filter((m) => !m.seen && m.crew !== crew)
  if (!d.live && !d.messages.length && !changed && !d.position) return null
  const active = expanded || !!before
  return (
    <section className="channel noprint">
      <header>
        <button
          type="button"
          aria-expanded={active}
          onClick={() => {
            show(!active)
            go(undefined)
          }}
        >
          <MessagesSquare size={17} />
          {t("运次通讯", "Trip channel")}
          {pending.length > 0 && (
            <b>
              {pending.length} {t("待确认", "pending")}
            </b>
          )}
        </button>
        <button
          className="link"
          onClick={() => {
            go(undefined)
            feed.retry()
          }}
        >
          <RefreshCw size={13} />
          {t("更新消息", "Check messages")}
        </button>
      </header>
      {changed && (
        <button className="link" onClick={reload}>
          {t("作业已变化，刷新运次", "Trip changed. Reload trip")}
        </button>
      )}
      {crew && d.state === "active" && !changed && (
        <a className="link" href={"/driver-kit/#prepare=" + workspace.id + "." + id}>
          {t("准备离线作业", "Prepare offline records")}
        </a>
      )}
      {d.position && <Reading p={d.position} />}
      {active && d.more && (
        <button className="link" onClick={() => go(d.messages[0]?.id)}>
          {t("更早的消息", "Older messages")}
        </button>
      )}
      {before && (
        <button className="link" onClick={() => go(undefined)}>
          {t("最新消息", "Latest messages")}
        </button>
      )}
      {(active ? d.messages : pending.length ? pending.slice(-2) : d.messages.slice(-1)).map((m) => (
        <article key={m.id} className={(crew === m.crew ? "sent " : "") + (m.priority ? "urgent" : "")}>
          <small>
            {m.priority ? t("优先 · ", "Priority · ") : ""}
            {m.by} · {timestamp(m.at)}
          </small>
          <p>{m.body}</p>
          {m.seen ? (
            <small>
              <CheckCheck size={14} /> {m.byReader} · {timestamp(m.seen)}
            </small>
          ) : m.crew !== crew && !readonly ? (
            <button className="link" onClick={() => confirm(m.id)}>
              {t("确认收到", "Acknowledge")}
            </button>
          ) : (
            <small>{t("待回执", "Awaiting acknowledgment")}</small>
          )}
        </article>
      ))}
      {active && (
        <>
          {crew && <small>{t("请在安全停车后操作。", "Use controls only while safely parked.")}</small>}
          {d.live && !readonly && !before && <Composer url={url} update={feed.retry} />}
          {crew && d.state === "active" && !changed && !before && (
            <Locate key={d.sequence} url={url} sequence={d.sequence} update={feed.retry} />
          )}
        </>
      )}
    </section>
  )
}
