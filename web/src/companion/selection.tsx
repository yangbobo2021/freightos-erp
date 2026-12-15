// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowRight, ClipboardList, FileSearch, Route } from "lucide-react"
import { useLang, useQuery } from "../api"
import { stages } from "../labels"
import { icons, modeLabel, stageName } from "../movement"
import { Load } from "../ui"

type Selected = {
  number: string
  version: number
  values: {
    origin: string
    destination: string
    mode: string
    direction: string
    stage: string
    equipment?: string
    customer_name?: string
    reference?: string
    incoterm?: string
  }
}

export function SelectedJob({
  id,
  read,
  evidence,
  assign,
}: {
  id: number
  read: (text: string) => void
  evidence: () => void
  assign: boolean
}) {
  const { t } = useLang()
  const { data, error, retry } = useQuery<Selected>("semantics/shipments/" + id)
  if (!data) return <Load error={error} retry={retry} />
  const row = data.values
  const Icon = icons[row.mode] || Route
  const stage = stageName(t, row.stage, row) || (stages[row.stage] ? t(...stages[row.stage]) : row.stage)
  return (
    <section className="pf-selected-job" aria-label={t("当前单票", "Selected shipment")}>
      <header>
        <div>
          <Icon size={19} />
          {modeLabel(t, row)}
        </div>
        <span>{stage}</span>
      </header>
      <h2>
        {data.number}
        <small>v{data.version}</small>
      </h2>
      <div className="pf-selected-route">
        {row.origin}
        <ArrowRight size={15} />
        {row.destination}
        {row.incoterm && <span>{row.incoterm}</span>}
      </div>
      <p>{[row.customer_name, row.reference].filter(Boolean).join(" · ")}</p>
      <div className="pf-next">
        <button type="button" onClick={() => read(t("下一节点还缺什么？", "Check next milestone"))}>
          <Route size={17} />
          {t("核对下一节点", "Review next milestone")}
          <ArrowRight size={14} />
        </button>
        <button type="button" onClick={evidence}>
          <FileSearch size={17} />
          {t("查看原件和变更", "View originals and changes")}
          <ArrowRight size={14} />
        </button>
        {assign && (
          <button
            type="button"
            onClick={() =>
              read(
                t(
                  "为这票准备今天到期的任务，核对运输节点与单证",
                  "Draft a task due today: Verify milestones and documents",
                ),
              )
            }
          >
            <ClipboardList size={17} />
            {t("起草跟进任务", "Draft a follow-up task")}
            <ArrowRight size={14} />
          </button>
        )}
      </div>
    </section>
  )
}
