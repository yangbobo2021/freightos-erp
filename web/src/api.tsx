// SPDX-FileCopyrightText: 2026 yangbobo2021
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react"
import type {
  Lang,
  Geography,
  Session,
  Workspace,
  User,
  Member,
  Ports,
  Kind,
  Draft,
  AnyRow,
  Overview,
} from "./types"
import { fields, type T } from "./labels"

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}
function explain(error: unknown, lang: Lang): string {
  if (Array.isArray(error)) return error.map((value) => explain(value, lang)).join(" ")
  if (error && typeof error === "object")
    return Object.entries(error)
      .map(([key, value]) => {
        const label = fields[key]?.[lang === "zh" ? 0 : 1] || key
        return (["non_field_errors", "detail"].includes(key) ? "" : label + " · ") + explain(value, lang)
      })
      .join("\n")
  return String(error)
}
export type Options = {
  method?: "PATCH" | "POST" | "PUT"
  data?: unknown
  version?: number
  key?: string
  signal?: AbortSignal
  keepalive?: boolean
  download?: boolean
}
type Request = <T = unknown>(path: string, options?: Options) => Promise<T>
export type Client = Request & { read?: Request }
export function createClient(
  lang: Lang,
  csrf: string,
  workspace?: number,
  customer?: { id: number; version: number },
  provider?: Workspace["ai_provider"],
): Client {
  return async <T,>(path: string, options: Options = {}) => {
    const headers = new Headers()
    headers.set("Accept-Language", lang === "zh" ? "zh-Hans" : "en")
    if (workspace) headers.set("X-Workspace", String(workspace))
    if (customer) {
      headers.set("X-Client-Access", String(customer.id))
      headers.set("X-Client-Version", String(customer.version))
    }
    let body
    if (options.data !== undefined) {
      if (workspace && provider) headers.set("X-Portfold-Provider", provider)
      headers.set("X-CSRFToken", csrf)
      headers.set("Idempotency-Key", options.key || crypto.randomUUID())
      if (options.version !== undefined) headers.set("If-Match", String(options.version))
      if (options.data instanceof FormData) body = options.data
      else {
        headers.set("Content-Type", "application/json")
        body = JSON.stringify(options.data)
      }
    }
    const [resource, query] = path.split("?")
    const response = await fetch("/api/" + resource + "/" + (query ? "?" + query : ""), {
      method: options.method ?? (body ? "POST" : "GET"),
      body,
      headers,
      signal: options.signal,
      // Larger drafts still use ordinary fetch, outside the browser's keepalive quota.
      keepalive: options.keepalive && typeof body === "string" && new Blob([body]).size <= 64 * 1024,
      credentials: "same-origin",
      cache: "no-store",
    })
    if (!response.ok) {
      const json = await response.json().catch(() => null)
      const message = json
        ? explain(json, lang)
        : lang === "zh"
          ? "请求失败，请刷新后重试。"
          : "Request failed. Refresh and try again."
      if ((response.status === 403 || (customer && response.status === 409)) && resource !== "session")
        window.dispatchEvent(new Event("check-session"))
      throw new ApiError(response.status, message)
    }
    if (options.download) return (await response.blob()) as T
    return (await response.json()) as T
  }
}
export const queryString = (values: Draft) => {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(values))
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value))
  return params.toString()
}
export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}
export interface FormRequest {
  kind: Kind
  initial?: Draft
  edit?: AnyRow
  stay?: boolean
  enquiryFiles?: boolean
  rfq?: boolean
  camera?: boolean
  onSave?: (row: AnyRow) => void
}
export type MenuRequest = {
  resume?: string
  evidence?: boolean
  runLocally?: boolean
  enquiryDraft?: boolean
  question?: string
  shipment?: number
  number?: string
  comparison?: { context: string; title: string; intro: string }
  report?: { context: string; title: string; intro: string; preset: Record<string, string> }
}
export type Notice = { text: string; error?: boolean }

export const Locale = createContext<{ t: T; lang: Lang; toggle: () => void; follow?: () => void }>({
  t: (zh) => zh,
  lang: "zh",
  toggle: () => {},
})
export const useLang = () => useContext(Locale)
export interface Root {
  user: User
  workspace: Workspace
  session: Session
  api: Client
  refresh: () => void
  revision: number
  members: Member[]
  geography?: Geography
  ports: Ports
  overview?: Overview
  notice: (message: string, error?: boolean) => void
  open: (request: FormRequest) => void
  ask: (request?: MenuRequest) => void
  reloadSession: () => void
}
export const AppState = createContext<Root | null>(null)
export function useApp() {
  const state = useContext(AppState)
  if (!state) throw Error("Workspace missing")
  return state
}

export function useResource<T>(client: Client, path: string | null, revision = 0) {
  const read = client.read || client
  const [state, setState] = useState<{
    read?: Request
    path: string | null
    revision?: number
    data?: T
    error?: string
    loading: boolean
  }>({ path: null, loading: true })
  const [tick, setTick] = useState(0)
  const retry = useCallback(() => setTick((t) => t + 1), [])
  useEffect(() => {
    if (!path) return
    const ctrl = new AbortController()
    setState((s) => ({
      read,
      path,
      revision,
      data: s.read === read && s.path === path ? s.data : undefined,
      loading: true,
    }))
    read<T>(path, { signal: ctrl.signal })
      .then((data) => {
        if (!ctrl.signal.aborted) setState({ read, path, revision, data, loading: false })
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setState({ read, path, revision, error: e.message, loading: false })
      })
    return () => ctrl.abort()
  }, [read, path, tick, revision])
  if (!path) return { loading: false, retry, data: undefined, error: undefined }
  if (state.read !== read || state.path !== path)
    return { loading: true, retry, data: undefined, error: undefined }
  return { ...state, loading: state.loading || state.revision !== revision, retry }
}
export function useQuery<T>(path: string | null) {
  const { api, revision } = useApp()
  return useResource<T>(api, path, revision)
}
export function useDebounced(value: string, delay = 220) {
  const [term, setTerm] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setTerm(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return term
}
export type Slot = ReactNode
