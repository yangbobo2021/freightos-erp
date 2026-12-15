// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { useApp, useLang } from "../api"

// Store only a version marker. A thread, a server connection or an earlier
// model response never opts this member into sending the next question.
export function useChatMode() {
  const { workspace, user, notice } = useApp()
  const { t } = useLang()
  const key = "pf-chat-mode-" + user.id + "-" + workspace.id
  const scope = workspace.chat_scope
  function current() {
    try {
      return !!scope && localStorage.getItem(key) === scope
    } catch {
      return false
    }
  }
  const [chosen, select] = useState(() => (current() ? scope : ""))
  useEffect(() => {
    // Another tab can revoke a choice, but must never turn on AI for a
    // question already being composed here in local mode.
    const changed = (event: StorageEvent) => {
      if ((event.key === null || event.key === key) && event.newValue !== scope) select("")
    }
    window.addEventListener("storage", changed)
    return () => window.removeEventListener("storage", changed)
  }, [key, scope])

  function choose(external: boolean) {
    if (!external) select("")
    try {
      if (external && scope) {
        localStorage.setItem(key, scope)
        select(scope)
      } else localStorage.removeItem(key)
    } catch {
      notice(
        t(
          "浏览器未保存问答选择。本页使用本地规则，重新打开时请核对。",
          "The browser could not save your choice. This page will use local rules. Check again when reopening.",
        ),
        true,
      )
    }
  }
  return { remote: !!scope && chosen === scope, choose, current }
}
