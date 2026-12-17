// SPDX-FileCopyrightText: 2026 yangbobo2021

import { useEffect } from "react"
import { useLocation } from "react-router-dom"

export const sections = ["customer-offers", "suppliers"]

// Older saved answers only retained the list route for follow-on steps. A
// link can request a selection, never silently bind to today's open record.
export function savedStep(key: string, to: string, related?: boolean) {
  if (!related || to !== "/rfqs") return ""
  if (key === "rfq.rates") return "/rfqs?focus=customer-offers"
  if (["rfq.supplier", "rfq.reply", "rfq.compare", "rfq.select"].includes(key))
    return "/rfqs?focus=suppliers"
  return ""
}

export function useStepFocus(section: string, record?: number) {
  const { key, state } = useLocation()
  const id = sections.includes(section) ? (record ? section : "rq-select-step") : ""
  // React Router can create a fresh navigation for a repeated click even
  // if the same hash is open. Do not steal focus while editing filters.
  const navigation = record || state?.locateStep ? key : ""
  useEffect(() => {
    if (!id) return
    const frame = requestAnimationFrame(() => {
      const target = document.getElementById(id)
      if (!target) return
      target.focus({ preventScroll: true })
      target.scrollIntoView({ block: "start" })
    })
    return () => cancelAnimationFrame(frame)
  }, [id, navigation, record])
}
