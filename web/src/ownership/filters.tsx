// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useLocation, useSearchParams } from "react-router-dom"
import { Search, X } from "lucide-react"
import { useLang } from "../api"
import { timestamp } from "../labels"
import { root, type List, type Subject } from "./data"

export function useFilters(analysis = false) {
  const [p, setP] = useSearchParams()
  const query = new URLSearchParams(p)
  query.delete("tab")
  function change(patch: Record<string, string | number>) {
    setP((old) => {
      const next = new URLSearchParams(old)
      next.delete("page")
      for (const [k, v] of Object.entries(patch))
        if (v) next.set(k, String(v))
        else next.delete(k)
      return next
    })
  }
  const tab = analysis ? { tab: "analysis" } : { tab: "" }
  return {
    p,
    endpoint: "responsibilities" + (analysis ? "/bottlenecks" : "") + "?" + query.toString(),
    change,
    clear: () => setP(analysis ? tab : {}),
    page: (n: number) => change({ page: n === 1 ? "" : n }),
  }
}
type Controls = ReturnType<typeof useFilters>
export function Filters({
  controls: { p, change, clear },
  types,
  analysis = false,
}: {
  controls: Controls
  types?: List["types"]
  analysis?: boolean
}) {
  const { t } = useLang()
  const get = (k: string) => p.get(k) || ""
  const active = get("resource"),
    stage = get("stage")
  const filtered = Array.from(p.keys()).some((k) => k !== "tab")
  return (
    <div className="ow-filters">
      <form
        key={get("q")}
        onSubmit={(e) => {
          e.preventDefault()
          const q = String(new FormData(e.currentTarget).get("q") || "").trim()
          change({ q, shipment: "" })
        }}
      >
        <label className="ow-search">
          <Search size={16} />
          <input
            type="search"
            maxLength={120}
            name="q"
            defaultValue={get("q")}
            placeholder={t("单票号、业务编号或任务内容", "Job, reference or task")}
            aria-label={t("查询责任", "Find responsibilities")}
          />
        </label>
        <button className="btn">{t("查询", "Search")}</button>
      </form>
      {types && (
        <select
          aria-label={t("业务类型", "Type of work")}
          value={active}
          onChange={(e) => change({ resource: e.target.value, stage: "" })}
        >
          <option value="">{t("全部业务", "All types")}</option>
          {active && !types.some((x) => x.resource === active) && (
            <option value={active}>{active}</option>
          )}
          {types.map((x) => (
            <option key={x.resource} value={x.resource}>
              {t(...x.label)} · {x.count}
            </option>
          ))}
        </select>
      )}
      {analysis && (
        <>
          <label>
            {t("进入节点", "Entered")}
            <input
              type="date"
              value={get("from_on")}
              aria-label={t("进入节点起日", "Entry date from")}
              onChange={(e) => change({ from_on: e.target.value })}
            />
          </label>
          <label>
            {t("至", "to")}
            <input
              type="date"
              value={get("through")}
              aria-label={t("进入节点止日", "Entry date to")}
              onChange={(e) => change({ through: e.target.value })}
            />
          </label>
          <select
            aria-label={t("节点状态", "Stage status")}
            value={get("status")}
            onChange={(e) => change({ status: e.target.value })}
          >
            <option value="">{t("全部状态", "All stages")}</option>
            <option value="open">{t("仍在办理", "In progress")}</option>
            <option value="ended">{t("已离开节点", "Left stage")}</option>
            <option value="late">{t("超过原目标", "Over original target")}</option>
            <option value="dispatch_late">{t("分派超时", "Late dispatch")}</option>
            <option value="handover_late">{t("交接超时", "Late handover")}</option>
            <option value="complete">{t("完整办结样本", "Complete visits")}</option>
          </select>
        </>
      )}
      {get("shipment") && (
        <button className="btn tiny" onClick={() => change({ shipment: "" })}>
          {t("单票", "Job")} #{get("shipment")}
          <X size={14} />
        </button>
      )}
      {stage && (
        <button className="btn tiny" onClick={() => change({ stage: "", resource: "" })}>
          {t("取消节点筛选", "Clear stage")}
          <X size={14} />
        </button>
      )}
      {filtered && (
        <button className="link" onClick={clear}>
          {t("清空筛选", "Clear filters")}
        </button>
      )}
    </div>
  )
}
export function WorkLink({ row: x, phase }: { row: Subject; phase?: string }) {
  const { t } = useLang(),
    loc = useLocation()
  return (
    <Link
      className="ow-ref"
      to={x.to + (phase ? "?phase=" + encodeURIComponent(phase) : "")}
      state={{ from: root + loc.search }}
    >
      <strong>{x.number}</strong>
      <span>
        {x.subject || t(...x.label)}
        {x.shipment_number && x.shipment_number !== x.number ? " · " + x.shipment_number : ""}
      </span>
      {x.partial && <small>{t("从接管开始", "Since takeover")}</small>}
    </Link>
  )
}
export function AsOf({ time, zone }: { time: string; zone: string }) {
  const { t } = useLang()
  return (
    <small className="ow-asof">
      {t("截至", "As of")} {timestamp(time)} · {zone}
    </small>
  )
}
