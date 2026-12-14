// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, type KeyboardEvent } from "react"

const ledger = new Set([
  "opening-balances",
  "aging",
  "receipts",
  "remittances",
  "payables",
  "accruals",
  "funds",
  "statements",
  "periods",
  "credit",
  "collections",
  "cashflow",
])

export function sectionOf(pathname: string, billing: boolean) {
  const name = pathname.split("/")[1]
  if (ledger.has(name)) return "charges"
  if (name === "bill-runs") return "bills"
  if (name === "opening-shipments") return "shipments"
  if (name === "capacity") return "work"
  if (name === "booking-review") return billing ? "analytics" : "performance"
  if (
    /^\/work\/(air-[^/]+|waybills|flights)(?:\/|$)/.test(pathname) ||
    name === "flight-recovery" ||
    name === "air-charges"
  )
    return "work/air-files"
  return name
}

// Only move the rail. Opening a deep link must leave the record itself at the top.
export function useRail(key: string, mobile: boolean, show: (open: boolean) => void) {
  const panel = useRef<HTMLElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const wasOpen = useRef(false)
  useLayoutEffect(() => {
    const rail = panel.current
    if (!rail) return
    const bar = rail.querySelector("nav")!
    const active = rail.querySelector<HTMLElement>("[aria-current=page]")
    function reveal() {
      if (!active || !bar.contains(active)) return
      const bounds = bar.getBoundingClientRect()
      const box = active.getBoundingClientRect()
      if (box.top < bounds.top) bar.scrollTop += box.top - bounds.top - 4
      if (box.bottom > bounds.bottom) bar.scrollTop += box.bottom - bounds.bottom + 4
    }
    if (mobile && !wasOpen.current)
      (active || rail.querySelector<HTMLElement>(".brand-link"))?.focus({ preventScroll: true })
    if (!mobile && wasOpen.current) trigger.current?.focus({ preventScroll: true })
    wasOpen.current = mobile
    reveal()
    const observer = new ResizeObserver(reveal)
    observer.observe(bar)
    return () => observer.disconnect()
  }, [key, mobile])
  useLayoutEffect(() => {
    if (!mobile) return
    const media = window.matchMedia("(max-width: 999px)")
    const close = () => {
      if (!media.matches) show(false)
    }
    media.addEventListener("change", close)
    close()
    const scroll = document.body.style.overflow
    document.body.style.overflow = "hidden"
    return () => {
      media.removeEventListener("change", close)
      document.body.style.overflow = scroll
    }
  }, [mobile, show])
  function contain(e: KeyboardEvent<HTMLElement>) {
    if (!mobile || e.key !== "Tab") return
    const items = e.currentTarget.querySelectorAll<HTMLElement>("a,button")
    const first = items[0],
      last = items[items.length - 1]
    if (e.shiftKey ? e.target === first : e.target === last) {
      e.preventDefault()
      ;(e.shiftKey ? last : first).focus()
    }
  }
  return { panel, trigger, contain }
}
