// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useRef, useState } from "react"
import { ArrowLeft, ChevronRight, FileText, Search } from "lucide-react"
import { Link, useSearchParams } from "react-router-dom"
import { useApp, useLang, useQuery, queryString } from "../api"
import { Empty, Flag, Heading, Load, Pager } from "../ui"
import { Card } from "../panels"
import { instant } from "../companion/facts"
import type { Pair } from "../companion/types"
import { Policy, type Rule } from "./rules"
import { Detail, status, type Item } from "./record"
import "../companion/panel.css"
import "./retention.css"

const filters = {
  "": ["全部状态", "All states"],
  active: ["未归档", "Not archived"],
  archived: ["已归档", "Archived"],
  held: ["已冻结", "Held"],
  pending: ["待处置", "Pending disposal"],
  disposed: ["已处置", "Disposed"],
} satisfies Record<string, Pair>
function Inventory({ rule }: { rule: Rule }) {
  const { workspace } = useApp(),
    { t, lang } = useLang()
  const [params, setParams] = useSearchParams()
  const selected = params.get("item") || ""
  const [text, change] = useState("")
  const [q, filter] = useState("")
  const [state, choose] = useState("")
  const [page, turn] = useState(1)
  const list = useQuery<{ count: number; results: Item[] }>(
    "evidence/retained?" + queryString({ page, q, state }),
  )
  const view = useRef<HTMLDivElement>(null)
  const browse = useRef<HTMLDivElement>(null)
  const previous = useRef<HTMLButtonElement | null>(null)
  function pick(uid: string, source?: HTMLButtonElement) {
    if (source) previous.current = source
    setParams(uid ? { item: uid } : {}, { replace: !!selected })
    requestAnimationFrame(() => {
      const target = uid
        ? view.current
        : previous.current?.isConnected
          ? previous.current
          : browse.current
      target?.focus({ preventScroll: true })
      target?.scrollIntoView({ block: "nearest" })
    })
  }
  return (
    <div className="vault-grid" data-detail={!!selected}>
      <div ref={browse} tabIndex={-1}>
        <Card title={t("留存副本", "Retained copies")} flush>
          <form
            className="vault-find"
            onSubmit={(e) => {
              e.preventDefault()
              filter(text.trim())
              turn(1)
              if (selected) pick("")
            }}
          >
            <input
              name="q"
              type="search"
              value={text}
              onChange={(e) => change(e.target.value)}
              maxLength={256}
              placeholder={t("按文件名查找", "Find by file name")}
              aria-label={t("文件名", "File name")}
            />
            <button className="btn" aria-label={t("查找原件", "Find original")}>
              <Search size={16} />
            </button>
            <select
              name="state"
              value={state}
              aria-label={t("留存状态", "Retention state")}
              onChange={(e) => {
                choose(e.target.value)
                turn(1)
                if (selected) pick("")
              }}
            >
              {Object.entries(filters).map(([k, v]) => (
                <option key={k} value={k}>
                  {t(...v)}
                </option>
              ))}
            </select>
          </form>
          {list.data ? (
            <>
              <div className="vault-list">
                {list.data.results.length === 0 && (
                  <Empty>{t("未找到留存副本", "No retained copies found")}</Empty>
                )}
                {list.data.results.map((r) => (
                  <button
                    key={r.uid}
                    aria-pressed={selected === r.uid}
                    onClick={(e) => pick(r.uid, e.currentTarget)}
                  >
                    <FileText size={16} />
                    <span>
                      <strong>{r.name}</strong>
                      <small>
                        {instant(r.received, workspace.time_zone, lang)} · {r.size.toLocaleString()} B
                      </small>
                    </span>
                    <span>{t(...status(r))}</span>
                    <ChevronRight size={14} />
                  </button>
                ))}
              </div>
              <Pager
                page={page}
                total={list.data.count}
                onPage={(n) => {
                  turn(n)
                  if (selected) pick("")
                }}
              />
            </>
          ) : (
            <Load {...list} />
          )}
        </Card>
      </div>
      <div ref={view} tabIndex={-1} className="vault-pane">
        <Card
          title={t("原件与记录", "Original & history")}
          actions={
            selected && (
              <button className="plain link" onClick={() => pick("")}>
                <ArrowLeft size={14} />
                {t("返回清单", "Back to list")}
              </button>
            )
          }
        >
          {selected ? (
            <Detail uid={selected} rule={rule} />
          ) : (
            <Empty>
              {t(
                "选择一份副本，核对原件、保留期限和办理记录。",
                "Select a copy to check its contents, term and history.",
              )}
            </Empty>
          )}
        </Card>
      </div>
    </div>
  )
}
export default function Retention() {
  const { t } = useLang(),
    { workspace } = useApp()
  const { data, ...request } = useQuery<Rule>("evidence/policy")
  return (
    <div className="vault">
      <Heading
        title={t("原件留存", "Evidence retention")}
        subtitle={workspace.name + " · " + workspace.time_zone}
        actions={
          <Link className="btn" to="/settings">
            <ArrowLeft size={15} />
            {t("团队与设置", "Team & settings")}
          </Link>
        }
      />
      {data ? (
        <div className="stack">
          <Policy key={data.version} rule={data} />
          {workspace.role === "admin" ? (
            <Inventory rule={data} />
          ) : (
            <Flag>
              {t(
                "本岗位可查询机构策略。业务原件按各自的岗位权限核对。",
                "This role can read office policy. Original records are subject to their individual permissions.",
              )}
            </Flag>
          )}
        </div>
      ) : (
        <Load {...request} />
      )}
    </div>
  )
}
