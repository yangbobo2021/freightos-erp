// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useId, useState, type KeyboardEvent, type PointerEvent } from "react"

type Options<T> = {
  open: boolean
  loading: boolean
  label: string
  rows?: readonly T[]
  choose: (value: T) => void
  escape: () => void
  onTab?: () => void
  expand?: () => void
}

// Keep the cursor on the exact result set it belongs to. A delayed response
// or a refresh cannot transfer the old cursor to a different customer's row.
export function useOptions<T>({
  open,
  loading,
  label,
  rows,
  choose,
  escape,
  onTab,
  expand,
}: Options<T>) {
  const list = useId()
  const [cursor, set] = useState<{ rows: readonly T[]; index: number }>()
  const results = open && !loading ? rows : undefined
  const active = cursor && results === cursor.rows ? cursor.index : 0
  const option = (index: number) => list + "-" + index

  function key(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return
    if (event.key === "Tab") {
      if (open) onTab?.()
      return
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault()
      if (!open) expand?.()
      else if (results?.length) {
        const index = Math.max(
          0,
          Math.min(results.length - 1, active + (event.key === "ArrowUp" ? -1 : 1)),
        )
        set({ rows: results, index })
        document.getElementById(option(index))?.scrollIntoView({ block: "nearest" })
      }
      return
    }
    if (!open || (event.key !== "Escape" && event.key !== "Enter")) return
    event.preventDefault()
    event.stopPropagation()
    if (event.key === "Escape") escape()
    else if (results?.[active]) choose(results[active])
  }

  return {
    results,
    input: {
      role: "combobox",
      "aria-label": label,
      "aria-expanded": open,
      "aria-controls": open ? list : undefined,
      "aria-autocomplete": "list" as const,
      "aria-activedescendant": results?.[active] ? option(active) : undefined,
      autoComplete: "off",
      onKeyDown: key,
    },
    list: { id: list, role: "listbox", "aria-label": label, "aria-busy": loading },
    item: (i: number) => ({
      id: option(i),
      role: "option",
      "aria-selected": i === active,
      tabIndex: -1,
      onPointerMove: (e: PointerEvent) => {
        if (results && e.pointerType === "mouse" && i !== active) set({ rows: results, index: i })
      },
      onMouseDown: (e: React.MouseEvent) => e.preventDefault(),
      onClick: () => {
        if (results?.[i]) choose(results[i])
      },
    }),
  }
}
