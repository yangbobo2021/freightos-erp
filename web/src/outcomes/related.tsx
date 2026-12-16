// SPDX-FileCopyrightText: 2026 yangbobo2021
import { createContext, useContext, useState } from "react"
import { Link } from "react-router-dom"
import { ArrowUpRight, ChevronDown, ListTree } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { auditors, staff, timestamp } from "../labels"
import { briefStates } from "../decisions"
import { nameOf } from "../movement"
import { verdicts } from "./data"
import "./related.css"

export const RefreshingSource = createContext(false)

type Kind = "inbox" | "quotes" | "shipments" | "tasks" | "bills" | "funds"
type Props = { kind: Kind; row: { id: number; version: number } }
type Entry = {
  id: number
  number: string
  title: string
  relation: "source" | "created" | "accepted"
  state: string
  author: string
  created: string
  selected_by: string
  selected: string | null
  recommended: boolean | null
  corrections: number
  edition: number | null
  feedback: string
  verdict?: string | null
}
type Links = { origin: Entry | null; entries: Entry[]; before: number | null }

function Plan({ entry: p, kind }: { entry: Entry; kind: Kind }) {
  const { t } = useLang()
  const link =
    p.relation === "accepted"
      ? t("成交报价来源", "Accepted quote source")
      : p.relation === "created"
        ? t("生成本记录", "Created this record")
        : kind === "shipments"
          ? t("单票跟进", "Job follow-up")
          : kind === "inbox"
            ? t("委托研判", "Enquiry review")
            : t("账单研判", "Bill review")
  const decision =
    p.recommended == null
      ? ""
      : p.recommended
        ? t("按推荐", "Recommendation used")
        : t("人工改选", "Alternative chosen")
  const status = [
    nameOf(t, briefStates, p.state),
    decision,
    p.corrections ? t("修订 " + p.corrections + " 项", p.corrections + " fields revised") : "",
    p.edition ? "V" + p.edition : "",
  ].filter(Boolean)
  const description = [
    p.selected_by || p.author,
    timestamp(p.selected || p.created),
    p.feedback === "useful"
      ? t("经办认为有效", "Marked useful")
      : p.feedback === "change"
        ? t("经办建议改进", "Needs work")
        : "",
    p.verdict ? t("主管复盘 · ", "Assessment · ") + nameOf(t, verdicts, p.verdict) : "",
  ].filter(Boolean)
  return (
    <li>
      <Link to={"/studio/" + p.id}>
        <div>
          <span>{link}</span>
          <b>{p.number}</b>
          <small>{status.join(" · ")}</small>
          <strong>{p.title}</strong>
          <small>{description.join(" · ")}</small>
        </div>
        <ArrowUpRight size={16} />
      </Link>
    </li>
  )
}

function List({ kind, row }: Props) {
  const { t } = useLang()
  const [cursors, set] = useState<number[]>([])
  const cursor = cursors.at(-1)
  const path =
    "briefs/related?kind=" +
    kind +
    "&target=" +
    row.id +
    "&version=" +
    row.version +
    (cursor ? "&before=" + cursor : "")
  // Refreshing the parent and its version-bound links in parallel would query the old revision.
  const refreshing = useContext(RefreshingSource)
  const { data, error, retry, loading } = useQuery<Links>(refreshing ? null : path)
  if (error)
    return (
      <div className="origin-fail noprint">
        {t("暂时无法核对关联方案", "Related plans unavailable")} · {error}{" "}
        <button className="link" type="button" onClick={retry}>
          {t("重试", "Retry")}
        </button>
      </div>
    )
  if (!data && !cursor) return null
  if (!cursor && !data?.origin && !data?.entries.length) return null
  const before = data?.before
  const first = data?.origin || data?.entries[0]
  return (
    <details className="plan-links noprint" aria-busy={loading}>
      <summary>
        <ListTree size={16} />
        <b>{t("关联方案", "Related plans")}</b>
        {first && (
          <span>
            {data?.origin ? t("成交报价", "Accepted quote") : nameOf(t, briefStates, first.state)} ·{" "}
            {first.number}
          </span>
        )}
        <ChevronDown size={15} />
      </summary>
      <div>
        <p>
          {kind === "shipments"
            ? t(
                "成交报价与后续跟进分别列出。打开方案可核对当时的依据和后续结果。",
                "The accepted quote and later follow-ups are separate. Open a plan to review evidence and outcomes.",
              )
            : t(
                "打开方案查看原始依据、人员选择和后续结果。",
                "Open a plan to check evidence, human decisions and outcomes.",
              )}
        </p>
        <ul inert={loading}>
          {data?.origin && <Plan entry={data.origin} kind={kind} />}
          {data?.entries.map((p) => (
            <Plan key={p.id} entry={p} kind={kind} />
          ))}
        </ul>
        {(cursor || before) && (
          <div className="actions">
            {cursor && (
              <button
                type="button"
                className="btn tiny"
                disabled={loading}
                onClick={() => set(cursors.slice(0, -1))}
              >
                {t("更新的方案", "Newer plans")}
              </button>
            )}
            {before && (
              <button
                type="button"
                className="btn tiny"
                disabled={loading}
                onClick={() => set([...cursors, before])}
              >
                {t("更早的方案", "Older plans")}
              </button>
            )}
          </div>
        )}
      </div>
    </details>
  )
}

export function RelatedPlans(props: Props) {
  const { workspace } = useApp()
  if (!staff.includes(workspace.role) && !auditors.includes(workspace.role)) return null
  return <List {...props} key={props.kind + "-" + props.row.id + "-" + props.row.version} />
}
