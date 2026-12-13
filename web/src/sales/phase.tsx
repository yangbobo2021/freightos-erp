// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLang } from "../api"
import { Status } from "../ui"
import { nameOf } from "../movement"
import { phases, type Stage } from "./data"
export function Phase({ phase }: { phase: Stage }) {
  const { t } = useLang()
  return (
    <Status
      value={
        phase === "offered"
          ? "review"
          : phase === "qualified"
            ? "active"
            : phase === "lost"
              ? "off"
              : phase
      }
      text={nameOf(t, phases, phase)}
    />
  )
}
