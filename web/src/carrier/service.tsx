// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link } from "react-router-dom"
import { ArrowRight, Check, ChevronRight } from "lucide-react"
import { useLang } from "../api"
import type { Candidate } from "./types"
import { clock, field } from "./text"
export function Service({ row }: { row: Candidate }) {
  const { t } = useLang()
  return (
    <div className="chg-service">
      <div className="chg-route">
        <strong>{row.service}</strong>
        <Link className="link" to={row.to}>
          {row.number}
          <ChevronRight size={13} />
        </Link>
      </div>
      <div>
        {row.plan.depart ? row.origin.slice(-3) : row.origin} <ArrowRight size={13} />{" "}
        {row.plan.depart ? row.destination.slice(-3) : row.destination} · {row.carrier}{" "}
        {row.name !== row.number && row.name}
      </div>
      <small>
        {clock(row.plan.depart || row.plan.etd)} → {clock(row.plan.arrive || row.plan.eta)}
      </small>
      <div className="chg-links">
        {row.match.length > 0 && (
          <span>
            <Check size={14} />
            {row.match.map((k) => field(t, k)).join(" · ")}
          </span>
        )}
        {!!row.conflict.length && (
          <span className="chg-risk">
            {t("不符", "Mismatch")} · {row.conflict.map((k) => field(t, k)).join(" · ")}
          </span>
        )}
      </div>
    </div>
  )
}
