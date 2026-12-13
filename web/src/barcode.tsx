// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useRef, useEffect } from "react"
import JsBarcode from "jsbarcode"

export function Code({ value }: { value: string }) {
  const svg = useRef<SVGSVGElement>(null)
  useEffect(() => {
    if (svg.current)
      JsBarcode(svg.current, value, {
        format: "CODE128",
        height: 46,
        width: 2,
        margin: 8,
        fontSize: 15,
        font: "monospace",
      })
  }, [value])
  return <svg ref={svg} aria-label={value} role="img" />
}
