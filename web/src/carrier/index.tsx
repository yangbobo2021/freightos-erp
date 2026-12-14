// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { ChevronRight, FilePlus2, Plane, Ship, Search } from "lucide-react"
import { useApp, useLang, useQuery, useDebounced, queryString } from "../api"
import { ops, timestamp } from "../labels"
import type { Page } from "../types"
import { Heading, Load, Empty, Pager, Status } from "../ui"
import { modes, progress } from "./text"
import { root, path, type Notice } from "./types"
import NewNotice from "./new"
import Case from "./case"
import "./notice.css"

function Queue() {
  const { workspace, members } = useApp(),
    { t } = useLang()
  const [adding, setAdding] = useState(false)
  const [state, setState] = useState("open")
  const [page, setPage] = useState(1)
  const [owner, setOwner] = useState("")
  const [mode, setMode] = useState("")
  const [search, setSearch] = useState("")
  const q = useDebounced(search)
  const { data, error, retry } = useQuery<Page<Notice>>(
    root + "?" + queryString({ state, page, mode, q, owner }),
  )
  const hint = t("按编号、主题、发件人或文件名查找", "Search reference, subject, sender or file")
  const airOnly = workspace.role === "dispatch"
  const start = (
    <button type="button" className="btn primary" onClick={() => setAdding(true)}>
      <FilePlus2 size={16} />
      {t("登记承运通知", "Add carrier notice")}
    </button>
  )
  return (
    <>
      <Heading
        title={t("承运改期", "Carrier changes")}
        subtitle={
          airOnly
            ? t(
                "从航班通知核对分批订舱和转机安排。",
                "Check flight changes against split bookings and connections.",
              )
            : t(
                "核对航班和船期通知，跟进受影响的分单。",
                "Review flight and sailing changes, then follow up on affected shipments.",
              )
        }
        actions={start}
      />
      {adding && <NewNotice close={() => setAdding(false)} />}
      <section className="card changes-list">
        <div className="filters">
          <label className="find">
            <Search size={16} />
            <input
              type="search"
              aria-label={hint}
              placeholder={hint}
              maxLength={120}
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setPage(1)
              }}
            />
          </label>
          <select
            aria-label={t("办理状态", "Review status")}
            value={state}
            onChange={(e) => {
              setState(e.target.value)
              setPage(1)
            }}
          >
            <option value="">{t("全部状态", "All statuses")}</option>
            {Object.entries(progress(t)).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          {!airOnly && (
            <select
              aria-label={t("运输方式", "Mode")}
              value={mode}
              onChange={(e) => {
                setMode(e.target.value)
                setPage(1)
              }}
            >
              <option value="">{t("全部方式", "All modes")}</option>
              {Object.entries(modes(t)).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
          <select
            aria-label={t("经办人", "Owner")}
            value={owner}
            onChange={(e) => {
              setOwner(e.target.value)
              setPage(1)
            }}
          >
            <option value="">{t("所有经办人", "All owners")}</option>
            {members
              .filter((m) => ops.includes(m.role) || m.role === "dispatch")
              .map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.username}
                </option>
              ))}
          </select>
        </div>
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {data.results.length ? (
              <div className="chg-rows">
                {data.results.map((n) => (
                  <Link key={n.id} to={"/" + path(n.id)}>
                    <span className={"chg-symbol " + n.mode}>
                      {n.mode === "air" ? <Plane /> : <Ship />}
                      {modes(t)[n.mode]}
                    </span>
                    <span className="chg-summary">
                      <small>
                        {n.number} · {n.sender || n.filename}
                      </small>
                      <strong>{n.subject}</strong>
                    </span>
                    <span className="chg-person">
                      {n.owner_name}
                      <small>{timestamp(n.created_at)}</small>
                    </span>
                    <span className="chg-stage">
                      <Status text={progress(t)[n.state]} value={n.state} />
                      <small className={n.late ? "chg-risk" : ""}>
                        {n.state === "open"
                          ? t("截止 ", "Due ") + n.due_on
                          : t("已调整 ", "Changes ") + n.applied}
                      </small>
                    </span>
                    <ChevronRight size={16} />
                  </Link>
                ))}
              </div>
            ) : (
              <Empty>
                {!q && !mode && !owner && state === "open"
                  ? t(
                      "没有待核对的来件。收到航班或船期调整时，可在此登记原文或邮件。",
                      "No notices are waiting. Add a message or email when a carrier changes its schedule.",
                    )
                  : t("未找到符合条件的来件", "No notices match these filters")}
              </Empty>
            )}
            <Pager page={page} total={data.count} onPage={setPage} />
          </>
        )}
      </section>
    </>
  )
}
export default function CarrierNotices() {
  const { id } = useParams()
  return id ? <Case id={Number(id)} /> : <Queue />
}
