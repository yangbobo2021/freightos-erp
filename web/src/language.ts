// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useCallback, useMemo, useSyncExternalStore } from "react"
import type { Lang, Workspace } from "./types"

const changed = "portfold-language"
function listen(onChange: () => void) {
  window.addEventListener("storage", onChange)
  window.addEventListener(changed, onChange)
  return () => {
    window.removeEventListener("storage", onChange)
    window.removeEventListener(changed, onChange)
  }
}

function read(key: string) {
  const saved = localStorage.getItem(key)
  return saved === "en" || saved === "zh" ? saved : null
}

export function useLanguage(user?: number, office?: Workspace, customer = false) {
  const key =
    user && customer
      ? "pf-lang-client-" + user
      : user && office
        ? "pf-lang-office-" + user + "-" + office.id
        : "pf-lang"
  const login = useSyncExternalStore(listen, () => read("pf-lang")) || "zh"
  const base = !customer && office && user ? office.language || login : login
  const selected = useSyncExternalStore(listen, () => read(key))
  const lang: Lang = selected || base
  const save = useCallback(
    (choice?: Lang) => {
      if (choice && (key === "pf-lang" || choice !== base)) localStorage.setItem(key, choice)
      else localStorage.removeItem(key)
      window.dispatchEvent(new Event(changed))
    },
    [key, base],
  )
  return useMemo(
    () => ({
      lang,
      t: (zh: string, en: string) => (lang === "zh" ? zh : en),
      toggle: () => save(lang === "zh" ? "en" : "zh"),
      follow: selected && key !== "pf-lang" ? () => save() : undefined,
    }),
    [lang, save, selected, key],
  )
}
