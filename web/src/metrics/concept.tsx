// SPDX-FileCopyrightText: 2026 yangbobo2021
import { BookOpenCheck, ArrowUpRight } from "lucide-react"
import { useLang, useQuery } from "../api"
import { useDesk } from "../companion/view"
import type { View } from "../companion/types"
import type { Term } from "../explore/data"
import type { Result, Change } from "./data"

export const acceptsConcept = (report: string) => ["volume", "service", "profit"].includes(report)

export function DefinitionScope({ data, change }: { data: Result; change: Change }) {
  const { t } = useLang(),
    { go } = useDesk()
  const list = useQuery<{ results: (Term & { view: View })[] }>("concepts?kind=shipments")
  const current = data.concept
  const term = list.data?.results.find((v) => v.id === current?.id && v.version === current.version)
  if (!current && !list.data?.results.length) return null
  return (
    <section className="mt-definition">
      <label>
        <BookOpenCheck size={16} />
        {t("单票口径", "Shipment definition")}
        <select value={current?.token || ""} onChange={(e) => change({ concept: e.target.value }, true)}>
          <option value="">{t("全部可见业务", "All visible shipments")}</option>
          {list.data?.results.map((v) => (
            <option value={v.id + "." + v.version} key={v.id}>
              {v.title} · v{v.version}
            </option>
          ))}
          {current && !term && (
            <option value={current.token}>
              {current.title} · v{current.version}
            </option>
          )}
        </select>
      </label>
      {current && (
        <>
          <span>{current.summary}</span>
          {term && (
            <button className="plain link" onClick={() => go({ ...term.view, route: "/explore" })}>
              {t("核对企业口径", "Check definition")} <ArrowUpRight size={14} />
            </button>
          )}
          <small>
            {t(
              "先按机构当前口径确定范围，再比较报表期间。机构命中 ",
              "Determine eligibility with the current office definition, then compare reporting periods. Office matches ",
            )}
            {current.counts.matched} · {t("缺证 ", "Missing ")}
            {current.counts.missing} · {t("版本 ", "Version ")}
            {current.version}
          </small>
        </>
      )}
    </section>
  )
}
