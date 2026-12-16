// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { useApp, useLang } from "../api"

export type AgentOptions = {
  version: 2
  review_steps: boolean
  share_counts: boolean
  order: "priority" | "time"
}

export function useAgentPreferences() {
  const { workspace: ws, user, notice } = useApp()
  const { t } = useLang()
  const key = "pf-assist-" + user.id + "-" + ws.id + "-" + ws.role
  const permission = key + "-counts"
  const reviewKey = key + "-review"
  const orderKey = key + "-order"

  function saved(name: string) {
    try {
      return localStorage.getItem(name) || ""
    } catch {
      return ""
    }
  }
  function allowed() {
    return !!ws.chat_scope && saved(permission) === ws.chat_scope
  }
  function mayReview() {
    return !!ws.chat_scope && saved(reviewKey) === ws.chat_scope
  }
  const [reviewGrant, setReview] = useState(() => (mayReview() ? ws.chat_scope : ""))
  const reviewing = !!ws.chat_scope && reviewGrant === ws.chat_scope
  const [grant, setGrant] = useState(() => (allowed() ? ws.chat_scope : ""))
  const [sort, setSort] = useState(() => saved(orderKey))
  const order = sort === "time" ? "time" : "priority"
  const sharing = !!ws.chat_scope && grant === ws.chat_scope
  useEffect(() => {
    const change = (e: StorageEvent) => {
      if (e.key === null || e.key === permission) setGrant((v) => (allowed() ? v : ""))
      if (e.key === null || e.key === reviewKey) setReview((v) => (mayReview() ? v : ""))
      if (e.key === null || e.key === orderKey) setSort(saved(orderKey))
    }
    window.addEventListener("storage", change)
    return () => window.removeEventListener("storage", change)
  }, [key, ws.chat_scope])

  function share(on: boolean) {
    if (!on) setGrant("")
    try {
      if (on && ws.chat_scope) {
        localStorage.setItem(permission, ws.chat_scope)
        setGrant(ws.chat_scope)
      } else localStorage.removeItem(permission)
    } catch {
      setGrant("")
      notice(
        t(
          "浏览器未能保存设置。本页不共享工作量。",
          "Setting not saved. Counts stay local on this page.",
        ),
        true,
      )
    }
  }

  function review(on: boolean) {
    setReview("")
    try {
      if (on && ws.chat_scope) {
        localStorage.setItem(reviewKey, ws.chat_scope)
        setReview(ws.chat_scope)
      } else localStorage.removeItem(reviewKey)
    } catch {
      notice(t("设置未保存，工具回查已关闭。", "Setting not saved. Extra review is off."), true)
    }
  }
  function prefer(value: string) {
    setSort(value)
    try {
      localStorage.setItem(orderKey, value)
    } catch {
      notice(t("排序只在本页生效。", "Sorting applies to this page only."), true)
    }
  }

  function options(remote: boolean): AgentOptions {
    return {
      version: 2,
      order,
      share_counts: remote && sharing && allowed(),
      review_steps: remote && reviewing && mayReview(),
    }
  }

  return { order, prefer, sharing, share, allowed, options, reviewing, review, mayReview }
}
