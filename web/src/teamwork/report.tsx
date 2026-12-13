// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { useApp, useLang, useQuery, queryString } from "../api"
import { timestamp } from "../labels"
import { Empty, Load, Modal, Pager } from "../ui"
import type { Vocabulary } from "../movement"
import { Evidence } from "./preview"
import { statuses, methods, type Report, type Team, type RecordView, type Stats } from "./data"

function Reason({ id, types, close }: { id: number; types: Vocabulary; close: () => void }) {
  const { t } = useLang(),
    { members } = useApp()
  const { data, ...state } = useQuery<RecordView>("allocations/" + id)
  return (
    <Modal title={t("分派时的依据", "Assignment evidence")} close={close} size="large">
      {data ? (
        <div className="modal-body stack team-proposal">
          <div>
            {timestamp(data.assigned)} · {t(...methods[data.method])} ·{" "}
            {members.find((m) => m.id === data.by)?.name || "#" + data.by}
          </div>
          <Evidence row={data.basis} types={types} />
          {data.reason && (
            <div>
              {t("记录", "Note")} · {data.reason}
            </div>
          )}
        </div>
      ) : (
        <Load {...state} />
      )}
    </Modal>
  )
}

function Summary({ value: s }: { value: Stats }) {
  const { t } = useLang()
  const interval = (n: number | null) => (n == null ? "—" : n + t(" 分", " min"))
  const cards = [
    [t("分派次数", "Assignments"), s.assigned, t("已接手 ", "Accepted ") + s.accepted],
    [
      t("在办", "Open"),
      s.open,
      t("待接手 ", "Pending ") + s.pending + " · " + t("超时 ", "Overdue ") + s.overdue,
    ],
    [
      t("按期办结", "Within target"),
      s.done ? Math.round((1000 * s.within) / s.done) / 10 + "%" : "—",
      s.within + " / " + s.done + t(" 项办结", " completed"),
    ],
    [t("响应中位数", "Median response"), interval(s.response), t("已接手 ", "Accepted ") + s.responding],
    [
      t("本人办理中位数", "Median handling"),
      interval(s.handling),
      t("有效样本 ", "Eligible ") + s.handled,
    ],
    [t("全程中位数", "Median cycle"), interval(s.total), t("已办结 ", "Completed ") + s.done],
  ]
  return (
    <div className="team-summary">
      {cards.map(([k, v, n]) => (
        <div key={k}>
          <span>{k}</span>
          <b>{v}</b>
          <small>{n}</small>
        </div>
      ))}
    </div>
  )
}

export function Performance({ team, types }: { team: Team; types: Vocabulary }) {
  const { t } = useLang()
  const [page, turn] = useState(1)
  const [days, period] = useState("30")
  const [member, person] = useState("")
  const [filter, select] = useState("")
  const [view, open] = useState(0)
  const { data: r, ...state } = useQuery<Report>(
    "teams/" + team.id + "/performance?" + queryString({ page, days, member, filter }),
  )
  return (
    <div className="stack team-performance">
      <div className="team-filters">
        <select
          aria-label={t("统计期间", "Period")}
          value={days}
          onChange={(e) => {
            period(e.target.value)
            turn(1)
            person("")
          }}
        >
          {[7, 30, 90, 180, 365].map((n) => (
            <option key={n} value={n}>
              {t("近 ", "Last ") + n + t(" 天", " days")}
            </option>
          ))}
        </select>
        <select
          aria-label={t("经办成员", "Member")}
          value={member}
          onChange={(e) => {
            person(e.target.value)
            turn(1)
          }}
        >
          <option value="">{t("全团队", "All members")}</option>
          {(r?.members || []).map((m) => (
            <option key={m.member} value={m.member}>
              {m.name}
            </option>
          ))}
        </select>
        <Link className="btn" to={"/performance?report=tasks&group=team&f_team=" + team.id}>
          {t("任务运营分析", "Task analytics")}
        </Link>
      </div>
      {!r ? (
        <Load {...state} />
      ) : (
        <>
          <Summary value={r.totals} />
          <div className="team-explain">
            <p>
              {t("按分派日统计", "Assigned since")} · {r.start}　{t("已转交", "Reassigned")}{" "}
              {r.totals.moved}　{t("取消或替代", "Cancelled / superseded")} {r.totals.cancelled}
            </p>
            {t(
              "响应从分派算到接手。本人办理从接手算到本人办结，全程从创建算到最终办结。均按自然经过时间统计。改派前的记录、取消或替代的任务不计入按期办结率。",
              "Response spans assignment to acceptance. Handling spans acceptance to personal completion. Cycle time spans creation to final completion. All are elapsed times. Superseded, cancelled and replaced assignments are excluded from on-time completion.",
            )}
          </div>
          <section className="card">
            <div className="team-filters">
              <h3>
                {t("分派明细", "Assignment history")} · {r.count}
              </h3>
              <select
                aria-label={t("明细筛选", "Filter history")}
                value={filter}
                onChange={(e) => {
                  select(e.target.value)
                  turn(1)
                }}
              >
                <option value="">{t("全部状态", "All statuses")}</option>
                <option value="late">{t("曾超时或仍超时", "Late or overdue")}</option>
                <option value="open">{t("在办", "Open")}</option>
                {Object.entries(statuses).map(([key, pair]) => (
                  <option key={key} value={key}>
                    {t(...pair)}
                  </option>
                ))}
              </select>
            </div>
            {!r.results.length && <Empty />}
            {r.results.map((a) => (
              <div className="team-outcome" key={a.id}>
                <div>
                  <Link to={"/tasks/" + a.task}>{a.title}</Link>
                  <small>
                    {a.number} · {a.name} · {t(...methods[a.method])}
                  </small>
                  <small>
                    {t("分派", "Assigned")} {timestamp(a.assigned)}　{t("接手", "Accepted")}{" "}
                    {a.accepted ? timestamp(a.accepted) : "—"}
                  </small>
                </div>
                <div>
                  <b className={a.late ? "team-warn" : ""}>
                    {t(...statuses[a.state])}
                    {a.late ? " · " + t("超时", "Late") : ""}
                  </b>
                  <small>
                    {t("目标", "Target")} {timestamp(a.target)}
                  </small>
                  {a.completed && (
                    <small>
                      {t("办结", "Done")} {timestamp(a.completed)}{" "}
                      {!a.by_owner && t("他人处理", "By another operator")}
                    </small>
                  )}
                  {a.replaced && (
                    <small>
                      {t("转交", "Passed on")} {timestamp(a.replaced)}
                    </small>
                  )}
                </div>
                <button className="btn tiny" onClick={() => open(a.id)}>
                  {t("分派依据", "Reasoning")}
                </button>
              </div>
            ))}
            <Pager page={page} onPage={turn} total={r.count} />
          </section>
        </>
      )}
      {view > 0 && <Reason id={view} types={types} close={() => open(0)} />}
    </div>
  )
}
