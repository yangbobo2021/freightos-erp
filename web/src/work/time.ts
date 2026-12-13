// SPDX-FileCopyrightText: 2026 yangbobo2021
// Resolve wall times in a named zone independently of the computer clock.
export function offsetLabel(minutes: number) {
  const pad = (n: number) => String(n).padStart(2, "0")
  const value = Math.abs(minutes)
  return (minutes < 0 ? "-" : "+") + pad(Math.floor(value / 60)) + ":" + pad(value % 60)
}

function parts(zone: string) {
  const fmt = new Intl.DateTimeFormat("en-GB", {
    calendar: "iso8601",
    numberingSystem: "latn",
    timeZone: zone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  })
  return (at: number) => {
    const unit = Object.fromEntries(fmt.formatToParts(at).map((p) => [p.type, p.value]))
    return (
      unit.year +
      "-" +
      unit.month +
      "-" +
      unit.day +
      "T" +
      unit.hour +
      ":" +
      unit.minute +
      ":" +
      unit.second
    )
  }
}

// Sample offsets on either side of a possible clock change, then validate each
// candidate by converting the instant back to the exact wall time requested.
export function offsetsAt(wall: string, zone: string): string[] | null {
  try {
    const pivot = Date.parse(wall + "Z")
    if (!Number.isFinite(pivot) || !zone) return null
    const local = parts(zone)
    const second = Math.floor(pivot / 1000) * 1000
    const offsets = new Set<number>()
    for (const hours of [-36, 0, 36]) {
      const at = second + hours * 3600000
      const difference = (Date.parse(local(at) + "Z") - at) / 60000
      if (!Number.isInteger(difference)) return null
      offsets.add(difference)
    }
    return [...offsets]
      .filter((offset) => Date.parse(local(second - offset * 60000) + "Z") === second)
      .sort((a, b) => b - a)
      .map(offsetLabel)
  } catch {
    return null
  }
}

export function atStation(iso: string, zone: string) {
  try {
    return parts(zone)(Date.parse(iso)).slice(0, 16).replace("T", " ")
  } catch {
    return ""
  }
}
