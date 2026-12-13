// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react"

// Move just the strip. scrollIntoView on a deep link would also scroll the page
// past the customer name, warning flags or readiness checks.
function reveal(bar: HTMLElement, current: HTMLElement) {
  if (!bar.clientWidth) return
  const item = current.getBoundingClientRect()
  const box = bar.getBoundingClientRect()
  if (item.left < box.left || item.right > box.right) {
    bar.scrollLeft += item.left - box.left - (box.width - item.width) / 2
  }
}

export function useStrip<T extends HTMLElement>(key: string) {
  const ref = useRef<T>(null)
  const [overflow, set] = useState(false)
  useLayoutEffect(() => {
    const bar = ref.current
    if (!bar?.parentElement) return
    const parent = bar.parentElement
    const items = Array.from(bar.children) as HTMLElement[]
    const update = () => {
      const first = items.at(0),
        last = items.at(-1)
      const needed =
        first && last ? last.getBoundingClientRect().right - first.getBoundingClientRect().left : 0
      set(needed > parent.clientWidth + 0.5)
      const active = bar.querySelector<HTMLElement>("[aria-current],[aria-pressed=true]")
      if (active) reveal(bar, active)
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(bar)
    observer.observe(parent)
    for (const item of items) observer.observe(item)
    return () => observer.disconnect()
  }, [key])
  return { ref, overflow }
}

export function moveOnStrip(event: KeyboardEvent<HTMLElement>) {
  if (event.altKey || event.shiftKey || event.metaKey || event.ctrlKey) return
  const bar = event.currentTarget
  const items = Array.from(bar.querySelectorAll<HTMLButtonElement>("button:enabled"))
  const index = items.indexOf(event.target as HTMLButtonElement)
  if (index < 0) return
  const last = items.length - 1
  const next = (
    {
      Home: 0,
      End: last,
      ArrowLeft: Math.max(0, index - 1),
      ArrowRight: Math.min(last, index + 1),
    } as Record<string, number>
  )[event.key]
  if (next === undefined || !items[next]) return
  event.preventDefault()
  items[next].focus({ preventScroll: true })
  reveal(bar, items[next])
}
