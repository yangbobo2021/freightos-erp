// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useSearchParams } from "react-router-dom"
import { useDebounced } from "../api"

export function useLedgerQuery() {
  const [params, update] = useSearchParams()
  const page = Number(params.get("page")) || 1
  const q = params.get("q") || ""
  const query = useDebounced(q)
  const filter = (key: string, value: string | number) => {
    // BrowserRouter can still be committing the previous filter when the next input arrives.
    const next = new URLSearchParams(window.location.search)
    if (value) next.set(key, String(value))
    else next.delete(key)
    if (key !== "page") next.delete("page")
    update(next, { replace: true })
  }
  return { params, update, filter, page, q, query }
}
