// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, type ReactNode } from "react"
import { Languages } from "lucide-react"
import { Locale, useLang } from "./api"
import type { Lang } from "./types"

export type PaperLanguage = Lang | "dual"

export function paperText(language: PaperLanguage) {
  return (zh: string, en: string, separate = false) => {
    if (language === "dual")
      return separate ? (
        <>
          {zh}
          <br />
          {en}
        </>
      ) : (
        zh + " · " + en
      )
    return language === "zh" ? zh : en
  }
}

export function usePaperLanguage(id: string, bilingual = false) {
  const { t, lang } = useLang()
  const [choice, change] = useState<{ id: string; value: PaperLanguage }>()
  const value = choice?.id === id ? choice.value : bilingual && lang === "zh" ? "dual" : lang
  const language = value === "dual" ? lang : value
  const selector = (
    <label className="paper-language noprint">
      <Languages size={16} aria-hidden />
      <select
        aria-label={t("打印语言", "Print language")}
        value={value}
        onChange={(event) => change({ id, value: event.target.value as PaperLanguage })}
      >
        {bilingual && <option value="dual">{t("中英双语", "Bilingual")}</option>}
        <option value="zh">中文</option>
        <option value="en">English</option>
      </select>
    </label>
  )
  return {
    selector,
    language,
    value,
    text: (zh: string, en: string) => (language === "zh" ? zh : en),
  }
}

// Limit the selection to the copy. The surrounding office, network client
// and the original content all retain their own language.
export function PaperLocale({ language, children }: { language: Lang; children: ReactNode }) {
  const parent = useLang()
  return (
    <Locale.Provider value={{ ...parent, lang: language, t: (zh, en) => (language === "zh" ? zh : en) }}>
      {children}
    </Locale.Provider>
  )
}
