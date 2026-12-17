// SPDX-FileCopyrightText: 2026 yangbobo2021
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
  type CSSProperties,
} from "react"
import { useLocation, useNavigate } from "react-router-dom"
import type { View, Pointer } from "./types"
import { same } from "./types"

export const records = [
  "shipments",
  "tasks",
  "customers",
  "inbox",
  "quotes",
  "consols",
  "containers",
  "documents",
  "charges",
  "bills",
  "remittances",
  "air-bookings",
  "ocean-bookings",
  "air-files",
  "rates",
  "cargo",
  "payments",
  "legs",
]
function base(pathname: string, search: string): View {
  const parts = pathname.split("/").filter(Boolean)
  const [name, id] = parts[0] === "work" ? parts.slice(1) : parts
  const key = name === "rfqs" ? "inbox" : name
  const view: View = { route: /^\/(?:[a-zA-Z0-9_-]+\/?)*$/.test(pathname) ? pathname : "/" }
  if (records.includes(key)) {
    view.kind = key
    if (/^\d+$/.test(id)) view.selected = [{ kind: key, id: Number(id) }]
  }
  const params = Object.fromEntries(
    [...new URLSearchParams(search)].filter(
      ([k, v]) =>
        /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,60}$/.test(k) &&
        !/token|credential|password|secret|signature|auth|cookie|api_key|^constructor|^prototype/i.test(
          k,
        ) &&
        v.length <= 1500,
    ),
  )
  if (pathname === "/explore" && (params.saved || params.kind)) {
    if (!params.saved && records.includes(params.kind)) {
      view.kind = params.kind
      view.destination = "analysis." + params.kind
    }
    return view
  }
  if (Object.keys(params).length) view.filters = params
  return view
}
export function locationFor(view: View) {
  const route = view.route || "/"
  if (!/^\/(?!\/)[a-zA-Z0-9_/-]*$/.test(route)) return "/"
  if (route === "/explore")
    return view.library
      ? route +
          "?saved=" +
          view.library.uid +
          (view.library.snapshot ? "&snapshot=" + view.library.snapshot : "")
      : view.destination?.startsWith("analysis.") && view.kind
        ? route + "?kind=" + encodeURIComponent(view.kind)
        : route
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(view.filters || {})) query.set(key, String(value))
  return route + (query.size ? "?" + query : "")
}
type Context = {
  active: boolean
  view: View
  go: (view: View, replace?: boolean) => void
  change: (view: View) => void
  select: (record: Pointer) => void
  showRows: (key: string, visible: Pointer[]) => void
  width: number
  resize: (pixels: number) => void
}
const Desk = createContext<Context | null>(null)
export function DeskProvider({
  children,
  active,
  className,
}: {
  children: ReactNode
  active: boolean
  className: string
}) {
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  const path = pathname + search
  const initial = useMemo(() => base(pathname, search), [pathname, search])
  const [state, setState] = useState<{ path: string; view: View }>()
  const view = state?.path === path ? state.view : initial
  const [width, setWidth] = useState(() => Number(localStorage.getItem("pf-panel-width")) || 432)
  function resize(value: number) {
    const pixels = Math.max(352, Math.min(720, window.innerWidth - 510, Math.round(value)))
    setWidth(pixels)
    localStorage.setItem("pf-panel-width", String(pixels))
  }
  const change = useCallback((next: View) => setState({ path, view: next }), [path])
  const go = useCallback(
    (next: View, replace = false) => {
      const link = locationFor(next)
      setState({ path: link, view: next })
      if (link !== path) navigate(link, { replace })
    },
    [navigate, path],
  )
  const showRows = useCallback(
    (key: string, visible: Pointer[]) => {
      setState((old) => {
        const current = old?.path === path ? old.view : initial
        if (current.kind !== key || JSON.stringify(current.visible) === JSON.stringify(visible))
          return old
        return { path, view: { ...current, visible } }
      })
    },
    [path, initial],
  )
  function select(ref: Pointer) {
    const values = view.selected || []
    const selected = values.some((r) => same(r, ref))
      ? values.filter((r) => !same(r, ref))
      : [...values, ref]
    if (selected.length <= 100) change({ ...view, selected })
  }
  return (
    <Desk.Provider value={{ active, view, go, change, showRows, select, width, resize }}>
      <div
        className={className + " companion-desk" + (active ? " engaged" : "")}
        style={{ "--assistant-width": width + "px" } as CSSProperties}
      >
        {children}
      </div>
    </Desk.Provider>
  )
}
export function useDesk() {
  const desk = useContext(Desk)
  if (!desk) throw Error("Missing business view")
  return desk
}
export function useListDesk() {
  return useContext(Desk)
}
