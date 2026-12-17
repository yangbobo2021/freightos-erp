// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState, useMemo } from "react"
import { useApp, useLang } from "../api"
import { useDesk } from "./view"
import { pagePath } from "./types"
import type { AgentOptions } from "./preferences"
import type { Scope, Draft, Thread, View, Pointer, Proposal, Answer, Interaction, Tab } from "./types"

type Parts = Pick<Thread, "draft" | "view" | "scope" | "title" | "steps" | "step" | "state">
function defaultScope(view: View): Scope {
  if (view.selected?.length === 1) return "record"
  return view.route && view.route !== "/" ? "view" : "global"
}
export function useTask() {
  const { api, refresh, notice } = useApp()
  const { t } = useLang()
  const { view, go } = useDesk()
  const [tab, show] = useState<Tab>("chat")
  const [thread, display] = useState<Thread>()
  const [error, fail] = useState("")
  const [saving, toggle] = useState(false)
  const latest = useRef<Thread | undefined>(undefined)
  const editing = useRef<Promise<unknown>>(Promise.resolve())
  const onScreen = useRef(view)
  onScreen.current = view
  // A late response must respect a manual page, filter or selection change.
  // Loading the first page of rows in the background is not a user change.
  const key = JSON.stringify({ ...view, visible: undefined })
  const currentScreen = useMemo(() => ({ key }), [key])
  const screen = useRef(currentScreen)
  screen.current = currentScreen
  const [changed, hold] = useState(false)
  const pending = useRef<Partial<Parts>>({})
  const timer = useRef<number | undefined>(undefined)
  const [input, render] = useState<Partial<Parts>>({})
  const current = { ...thread, ...input }
  function replace(item?: Thread) {
    latest.current = item
    display(item)
  }
  // Serialise autosaves and explicit operations. A conflict keeps the user's
  // edits in this tab until they choose to reload the newer server version.
  function sequence<T>(action: () => Promise<T>): Promise<T> {
    const run = editing.current.then(async () => {
      toggle(true)
      try {
        const result = await action()
        fail("")
        return result
      } catch (e) {
        if ((e as Error).name !== "AbortError") fail((e as Error).message)
        throw e
      } finally {
        toggle(false)
      }
    })
    editing.current = run.catch(() => undefined)
    return run
  }
  function scopeFor(active: View, item?: Thread) {
    const scope = pending.current.scope || item?.scope || defaultScope(active)
    return scope === "record" && !active.selected?.length ? "view" : scope
  }
  function content(update: Partial<Parts>) {
    pending.current = { ...pending.current, ...update }
    render(pending.current)
    hold(true)
  }
  function discard() {
    window.clearTimeout(timer.current)
    pending.current = {}
    render({})
    hold(false)
  }
  async function write(add: Partial<Parts> = {}, force = false) {
    const item = latest.current
    const changes = pending.current
    if (!Object.keys(changes).length && !Object.keys(add).length && !force) return item
    const active = add.view || changes.view || onScreen.current
    const values = { ...changes, ...add, view: active, scope: add.scope || scopeFor(active, item) }
    if (!item && !values.title) {
      values.title = (
        values.draft?.question?.trim() ||
        values.draft?.note?.trim() ||
        t("未命名任务", "Untitled task")
      ).slice(0, 160)
    }
    const result = await api<Thread>(item ? "threads/" + item.uid : "threads", {
      data: values,
      version: item?.version,
      method: item ? "PATCH" : "POST",
      // Only task state may finish after navigation. Never replay a business action.
      keepalive: true,
    })
    replace(result)
    if (pending.current === changes) discard()
    return result
  }
  function save(add: Partial<Parts> = {}) {
    window.clearTimeout(timer.current)
    if (Object.keys(add).length) content(add)
    return sequence(() => write({}, true))
  }
  function edit(add: Partial<Parts>) {
    content(add)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void sequence(() => write()).catch(() => {}), 800)
  }
  function amend(fields: Draft) {
    edit({ draft: { ...(pending.current.draft || latest.current?.draft), ...fields } })
  }
  function flush() {
    window.clearTimeout(timer.current)
    return sequence(() => write())
  }
  function read(uid: string) {
    return api<Thread>("threads/" + uid)
  }
  function restore(uid: string, reset = false) {
    return sequence(async () => {
      if (reset) discard()
      else await write()
      const result = await read(uid)
      discard()
      replace(result)
      if (result.view.route) go(result.view)
      else if (result.view.selected?.length)
        go({
          ...result.view,
          route: pagePath(result.view.selected[0]) || "/explore",
          kind: result.view.selected[0].kind,
        })
      return result
    })
  }
  async function more() {
    const item = latest.current
    if (!item?.more || !item.turns.length) return
    const earlier = await api<Thread>("threads/" + item.uid + "?before=" + item.turns[0].sequence)
    if (latest.current === item && earlier.version === item.version) {
      const restored = { ...item, turns: [...earlier.turns, ...item.turns], more: earlier.more }
      replace(restored)
      return restored
    }
  }
  function clear() {
    discard()
    replace()
    fail("")
    show("chat")
  }
  function ask(
    data: object,
    label: string,
    active: View,
    carry: boolean,
    signal: AbortSignal,
    preferences?: AgentOptions,
    stillSelected?: () => boolean,
  ) {
    window.clearTimeout(timer.current)
    const seen = screen.current
    return sequence(async () => {
      // Don't save a second copy of a submitted prompt. Keep all other manual changes.
      if (!("purpose" in data) && pending.current.draft) {
        const { question, ...draft } = pending.current.draft
        const other = { ...pending.current }
        if (Object.keys(draft).length) other.draft = draft
        else delete other.draft
        pending.current = other
        render(other)
      }
      await write()
      const item = latest.current
      const work = {
        thread: item?.uid,
        scope: scopeFor(active, item),
        view: active,
        carry,
        label,
        fallback: true,
        agent: preferences,
      }
      // A queued autosave can outlive the choice in another tab.
      if (stillSelected && !stillSelected())
        throw Error(
          t("问答方式已变更，请核对后重新提问。", "Chat mode changed. Review it and ask again."),
        )
      const result = await api<Answer>("assist", {
        data: { ...data, work },
        version: item?.version,
        signal,
      })
      const updated = await read(result.work.uid)
      replace(updated)
      if (!Object.keys(pending.current).length) discard()
      if (result.interaction && !signal.aborted) {
        const target = result.interaction.view
        if (seen === screen.current && !updated.view_restricted) {
          go(target)
          if (target.destination) result.moved = true
        } else if (target.destination && seen !== screen.current) {
          // A first question may complete after the user switches pages before
          // the server has created the task. Preserve the manual choice too.
          edit({ view: onScreen.current })
          result.moved = false
        }
      }
      return result
    })
  }
  async function reopen(target: View, leave: () => void) {
    const seen = screen.current
    if (!target.destination) {
      go(target)
      return
    }
    try {
      const fresh = await api<Interaction>("views/adjust", {
        data: {
          view: target.selected ? { selected: target.selected } : {},
          operations: [{ op: "open", view: target.destination }],
        },
      })
      if (seen === screen.current) {
        go(fresh.view)
        leave()
      }
    } catch (e) {
      notice((e as Error).message, true)
    }
  }
  function preview() {
    return sequence(async () => {
      const item = await write()
      if (!item?.draft.action) throw Error(t("请先选择业务操作。", "Select an action first."))
      const { action, target, version, purpose, arguments: args } = item.draft
      const result = await api<{ proposal: Proposal }>("threads/" + item.uid + "/preview", {
        version: item.version,
        data: { action, target, version, purpose, arguments: args, channel: "ai" },
      })
      replace(await read(item.uid))
      return result.proposal
    })
  }
  function decide(proposal: Proposal, cancel?: string) {
    return sequence(async () => {
      const item = await write()
      if (!item || item.proposal !== proposal.uid)
        throw Error(t("草稿已变更，请重新预览。", "The draft changed. Preview it again."))
      const result = await api<Proposal>("actions/" + proposal.uid, {
        data: cancel
          ? { cancel: true, reason: cancel }
          : { confirm: true, fingerprint: proposal.fingerprint },
      })
      replace(await read(item.uid))
      refresh()
      if (!cancel && result.action === "inbox.create" && result.result?.id)
        go({
          route: "/rfqs/" + result.result.id,
          kind: "inbox",
          selected: [{ kind: "inbox", id: result.result.id }],
        })
      notice(
        cancel
          ? t("已撤回方案", "Proposal withdrawn")
          : t("操作已完成", "Action completed") +
              (result.result?.number ? " · " + result.result.number : ""),
      )
      return result
    })
  }
  function transfer(
    recipient: number,
    role: string,
    version: number,
    note: string,
    selected: Pointer[],
  ) {
    return sequence(async () => {
      const item = await write()
      if (!item) throw Error(t("请先保存任务。", "Save this task first."))
      await api("threads/" + item.uid + "/transfer", {
        data: { recipient, role, version, note, selected },
        version: item.version,
      })
      clear()
      notice(t("接收人可在任务记录中继续办理", "The new owner can resume from their history"))
    })
  }
  const lastView = useRef("")
  useEffect(() => {
    if (key === lastView.current) return
    lastView.current = key
    if (!thread || thread.state !== "active") return
    // An intermediate list can still be queued or in flight when the user
    // returns to the very same detail. Compare against the newest intent.
    const scheduled = pending.current.view || thread.view
    if (JSON.stringify({ ...scheduled, visible: undefined }) === key) return
    edit({ view })
    if (view.selected?.length === 1 && /\/\d+$/.test(view.route || "")) void flush().catch(() => {})
  }, [key])
  const pendingWrite = useRef(flush)
  pendingWrite.current = flush
  useEffect(() => {
    function leave(event: Event) {
      if ((document.hidden || event.type === "pagehide") && Object.keys(pending.current).length)
        void pendingWrite.current().catch(() => {})
    }
    document.addEventListener("visibilitychange", leave)
    window.addEventListener("pagehide", leave)
    return () => {
      window.clearTimeout(timer.current)
      document.removeEventListener("visibilitychange", leave)
      window.removeEventListener("pagehide", leave)
    }
  }, [])
  return {
    thread,
    current,
    tab,
    show,
    saving,
    changed,
    error,
    fail,
    clear,
    save,
    edit,
    amend,
    ask,
    restore,
    reopen,
    preview,
    decide,
    flush,
    transfer,
    more,
  }
}
export type TaskSession = ReturnType<typeof useTask>
