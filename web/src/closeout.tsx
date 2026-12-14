// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Advisory } from "./billing/feecheck"
import type { Summary } from "./billing/basis"
import { Link } from "react-router-dom"
import { ArrowUpRight, CircleCheck, ClipboardList, RefreshCcw } from "lucide-react"
import { useApp, useLang, useQuery } from "./api"
import { Load } from "./ui"

interface Checklist {
  number: string
  version: number
  ready: boolean
  fees?: Summary
  stage: string
  day: string
  issues: { key: string; label: string; reason: string; to: string }[]
}

export function Closeout({ id, version }: { id: number; version: number }) {
  const { t } = useLang()
  const { refresh } = useApp()
  const { data, loading, error, retry } = useQuery<Checklist>(`shipments/${id}/closeout`)
  if (!data || loading)
    return (
      <div className="job-checks">
        <Load error={error} retry={retry} />
      </div>
    )
  const stale = data.stage !== "delivered" || version !== data.version
  const clear = data.ready && !stale
  return (
    <section
      className={"job-checks " + (clear ? "is-clear" : "")}
      aria-label={t("结案核对", "Closeout check")}
    >
      <header>
        {clear ? <CircleCheck size={18} /> : <ClipboardList size={18} />}
        <strong aria-live="polite">
          {stale
            ? t("单票已更新，请刷新业务", "Shipment changed. Refresh the file.")
            : clear
              ? t("可提交结案", "Ready for closeout")
              : t("结案待处理", "Blocking closeout") + " · " + data.issues.length}
        </strong>
        <small>{data.day}</small>
        <button className="plain" type="button" onClick={stale ? refresh : retry}>
          <RefreshCcw size={14} />
          {stale ? t("刷新业务", "Refresh file") : t("重新核对", "Recheck")}
        </button>
      </header>
      {!stale && data.fees && <Advisory fees={data.fees} />}
      {!stale && !clear && (
        <ul>
          {data.issues.map((row) => (
            <li key={row.key}>
              <Link to={row.to}>
                <b>{row.label}</b>
                <span>{row.reason}</span>
                <ArrowUpRight size={15} />
              </Link>
            </li>
          ))}
        </ul>
      )}
      {!stale && (
        <p>
          {clear
            ? t(
                "请核实结案凭据。提交时将按所选业务日期重新检查。",
                "Verify the evidence. Checks run again for the selected date on submission.",
              )
            : t(
                "各环节列出首项限制。办理后重新核对，提交时以最新记录为准。",
                "The first blocker in each area is shown. Recheck after changes. Submission uses current records.",
              )}
        </p>
      )}
    </section>
  )
}
