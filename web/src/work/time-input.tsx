// SPDX-FileCopyrightText: 2026 yangbobo2021
import { createContext, useContext, useId, useLayoutEffect, useMemo, useRef, useState } from "react"
import { CalendarClock } from "lucide-react"
import { AppState, useLang, useQuery } from "../api"
import type { Airport } from "../types"
import type { Field, Values } from "./types"
import { atStation, offsetsAt, offsetLabel } from "./time"

type Props = {
  value: string
  name: string
  title: string
  required: boolean
  update: (value: string) => void
  station?: string
}

const offsets = Array.from({ length: 105 }, (_, i) => offsetLabel(i * 15 - 720))
const suffix = /(Z|[+-]\d\d:\d\d)$/

export const Stations = createContext<{ data?: Airport[]; loading: boolean; error?: string }>({
  loading: false,
})

export function stationCode(key: string | undefined, values: Values) {
  if (!key) return undefined
  return String(values[key] ?? (/^[A-Z]{5}$/.test(key) ? key : ""))
    .trim()
    .toUpperCase()
}

export function useStations(fields: Field[], values: Values) {
  const codes = new Set<string>()
  for (const f of fields) {
    const code = stationCode(f.station, values)
    // Blur may expand JFK to USJFK. Fetch once by IATA and check the full
    // code in TimeInput so a mismatched country never inherits the clock.
    if (code && /^([A-Z]{3}|[A-Z]{5})$/.test(code)) codes.add(code.slice(-3))
  }
  const params = new URLSearchParams()
  for (const code of codes) params.append("exact", code)
  return useQuery<Airport[]>(codes.size ? "airports?" + params.toString() : null)
}

export function TimeInput({ value, name, title, required, update, station }: Props) {
  const { data, loading, error } = useContext(Stations)
  const airport = data?.find((a) => a.iata === station || a.code === station)
  const { t } = useLang()
  const office = useContext(AppState)?.workspace.time_zone
  const info = useId()
  const input = useRef<HTMLInputElement>(null)
  const [mode, setMode] = useState(() => {
    const original = value.match(suffix)?.[0]
    if (original) return original === "Z" ? "+00:00" : original
    if (station !== undefined) return "station"
    // Offline field forms have no office session. Keep an explicit offset.
    return office ? "office" : offsetLabel(-new Date().getTimezoneOffset())
  })
  const automatic = mode === "office" || mode === "station"
  const zone = mode === "station" ? airport?.time_zone : office
  const wall = value.replace(suffix, "")
  const matches = useMemo(
    () => (automatic && zone && wall ? offsetsAt(wall, zone) : null),
    [automatic, zone, wall],
  )
  const choice = automatic ? (matches?.length === 1 ? matches[0] : "") : mode
  const resolved = wall ? wall + choice : ""
  const hint =
    mode === "station" && !airport
      ? loading
        ? t("正在核对机场时区…", "Checking the airport time zone…")
        : error
          ? t(
              "无法读取机场时区，请重试或明确选择 UTC 偏移。",
              "Airport lookup failed. Retry or choose a UTC offset.",
            )
          : t("请先填写有效的机场代码。", "Enter a valid airport first.")
      : automatic && wall && !choice
        ? !matches
          ? t("无法核实时区，请指定 UTC 偏移。", "Unable to verify this time zone. Choose a UTC offset.")
          : matches.length === 0
            ? t(
                "当地没有这个时刻，请核对夏令时调整。",
                "This time falls in a local clock gap. Check the time change.",
              )
            : t(
                "当地时钟重复此时刻，请选择 UTC 偏移。",
                "This time occurs twice. Choose a UTC offset.",
              ) +
              " " +
              matches.join(" / ")
        : ""
  const invalid = !!hint && !!wall
  useLayoutEffect(() => {
    input.current?.setCustomValidity(invalid ? hint : "")
    // Re-evaluate on an airport or calendar change, including loss of a match.
    if (value !== resolved && !(value.endsWith("Z") && resolved === wall + "+00:00")) update(resolved)
  }, [value, resolved, invalid, hint, wall, update])
  const reference = airport?.time_zone || office
  const local = !automatic && wall && reference ? atStation(resolved, reference) : ""
  return (
    <div className="work-time-box">
      <div className="work-time">
        <CalendarClock size={14} />
        <input
          ref={input}
          aria-label={title}
          aria-invalid={invalid}
          aria-describedby={info}
          name={name}
          type="datetime-local"
          min="1900-01-01T00:00"
          max="9998-12-31T23:59"
          step="any"
          required={required}
          value={wall}
          onChange={(e) => {
            const next = e.currentTarget.value
            update(next ? next + choice : "")
          }}
        />
        <select
          aria-label={title + t(" · 时区", " · UTC offset")}
          value={mode}
          onChange={(e) => setMode(e.target.value)}
        >
          {station !== undefined && (
            <option value="station">
              {airport?.iata || t("机场", "Airport")} · {t("当地", "Local")}
            </option>
          )}
          {office && <option value="office">{t("公司时区", "Office time")}</option>}
          {offsets.map((o) => (
            <option value={o} key={o}>
              UTC{o}
            </option>
          ))}
        </select>
      </div>
      <small id={info} className={invalid ? "time-warning" : ""}>
        {hint ||
          (automatic
            ? [
                airport?.iata && mode === "station" ? airport.iata : null,
                zone,
                choice ? "UTC" + choice : null,
              ]
                .filter(Boolean)
                .join(" · ")
            : local
              ? local + " · " + reference
              : "UTC" + choice)}
      </small>
    </div>
  )
}
