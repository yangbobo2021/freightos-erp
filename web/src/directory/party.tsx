// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Building2 } from "lucide-react"
import { useApp, useLang, useQuery, useDebounced } from "../api"
import { Flag } from "../ui"
import type { Draft } from "../types"
import { company, reasons, type Match, type Terms } from "./data"
import "./directory.css"

export function Country({
  name,
  label,
  value,
  set,
  required = false,
}: {
  name: string
  label: string
  value: string
  set: (v: string) => void
  required?: boolean
}) {
  const { t, lang } = useLang(),
    { geography } = useApp()
  return (
    <label>
      <span>
        {label}
        {required && <em>*</em>}
      </span>
      <select name={name} value={value} onChange={(e) => set(e.target.value)} required={required}>
        <option value="">{t("请选择", "Select")}</option>
        {Object.entries(geography?.countries || {}).map(([k, o]) => (
          <option key={k} value={k}>
            {k} · {o[lang]}
          </option>
        ))}
      </select>
    </label>
  )
}

export function Signals({ values }: { values: Record<string, number> }) {
  const { t } = useLang()
  return (
    <small>
      {Object.keys(values)
        .map((k) => t(...reasons[k]))
        .join(" · ")}
    </small>
  )
}

export function Profile({
  draft,
  update,
  pick,
}: {
  draft: Draft
  update: (k: string, v: Draft[string]) => void
  pick: (id: number) => void
}) {
  const { t } = useLang(),
    { api } = useApp()
  const { data: terms, error } = useQuery<Terms>("directory/compare")
  const [preview, set] = useState<{ results: Match[]; international: string }>()
  const [fail, warn] = useState("")
  const source = JSON.stringify(company(draft))
  const sample = useDebounced(source, 420)
  useEffect(() => {
    const controller = new AbortController()
    const values = JSON.parse(sample)
    if (!values.name && !values.phone && !values.email && !values.registration) {
      set(undefined)
      return
    }
    warn("")
    api<{ results: Match[]; international: string }>("directory/compare", {
      data: values,
      signal: controller.signal,
    })
      .then((r) => {
        if (!controller.signal.aborted) set(r)
      })
      .catch((e) => {
        if (!controller.signal.aborted) warn(e.message)
      })
    return () => controller.abort()
  }, [api, sample])
  const selected = String(draft.types || "")
    .split(",")
    .filter(Boolean)
  const phone = preview?.international
  return (
    <>
      <Country
        name="country"
        label={t("登记国家或地区", "Registered country or region")}
        value={String(draft.country || "")}
        set={(v) => update("country", v)}
      />
      <label>
        {t("登记号", "Registration no.")}
        <input
          name="registration"
          maxLength={90}
          value={String(draft.registration || "")}
          onChange={(e) => update("registration", e.target.value)}
        />
      </label>
      <Country
        name="phone_country"
        label={t("电话地区（默认同登记地）", "Phone region if different")}
        value={String(draft.phone_country || "")}
        set={(v) => update("phone_country", v)}
      />
      <label>
        {t("语言偏好", "Language preference")}
        <input
          name="locale"
          maxLength={12}
          placeholder="zh-CN / en / de"
          value={String(draft.locale || "")}
          onChange={(e) => update("locale", e.target.value)}
        />
      </label>
      {sample === source && phone && (
        <small className="full">
          {t("国际号码", "International format")} · {phone}
        </small>
      )}
      <div className="full registry-block">
        <h3>{t("业务角色", "Business roles")}</h3>
        <div className="registry-roles">
          {terms &&
            Object.entries(terms.parties).map(([key, pair]) => (
              <label key={key} className="check">
                <input
                  type="checkbox"
                  checked={selected.includes(key)}
                  onChange={(e) =>
                    update(
                      "types",
                      (e.target.checked ? [...selected, key] : selected.filter((c) => c !== key)).join(
                        ",",
                      ),
                    )
                  }
                />
                {t(...pair)}
              </label>
            ))}
        </div>
      </div>
      <label>
        {t("别名（每行一个）", "Aliases, one per line")}
        <textarea
          name="aliases"
          rows={2}
          value={String(draft.also || "")}
          onChange={(e) => update("also", e.target.value)}
        />
      </label>
      <label>
        {t("分组（分号分隔）", "Groups, separated by semicolons")}
        <textarea
          name="segments"
          rows={2}
          value={String(draft.tags || "")}
          onChange={(e) => update("tags", e.target.value)}
        />
      </label>
      {(error || fail) && <Flag danger>{error || fail}</Flag>}
      {sample === source && !!preview?.results?.length && (
        <section className="full registry-compare" aria-live="polite">
          <h3>
            <Building2 size={16} />
            {t("可能是同一家单位", "Possible matches")} · {preview.results.length}
          </h3>
          {preview.results.slice(0, 5).map((m) => (
            <div key={m.id}>
              <div>
                <b>
                  {m.name} · {m.number}
                </b>
                <Signals values={m.signals} />
              </div>
              {!draft.id && m.active && (
                <button type="button" className="btn tiny" onClick={() => pick(m.id)}>
                  {t("使用已有资料", "Use existing")}
                </button>
              )}
            </div>
          ))}
          <small>
            {t(
              "同名不代表同一主体。已保存的资料可从单位详情核对。",
              "Names can overlap. Review saved identities on the account page.",
            )}
          </small>
        </section>
      )}
    </>
  )
}
