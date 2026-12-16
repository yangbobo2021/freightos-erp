// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, BookOpen, ListChecks } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang } from "../api"
import type { Answer } from "./types"
import "./guidance.css"
import { GoalAnswer } from "./goals"
import type { TaskSession } from "./useTask"

export type BusinessDefinition = {
  key: string
  title: string
  source: string
  meaning: string
  step: string
  to: string
  restricted: boolean
}

export function BusinessAnswer({
  reply,
  leave,
  task,
}: {
  reply: Answer
  leave: () => void
  task: TaskSession
}) {
  const { t } = useLang()
  if (reply.agent?.goals?.length) return <GoalAnswer reply={reply} leave={leave} task={task} />
  const proof = reply.proof
  if (!proof?.definitions?.length)
    return <p className="prose">{proof?.agenda?.summary ?? reply.answer}</p>

  return (
    <div className="pf-guidance">
      <section aria-label={t("业务说明", "Business guidance")}>
        {proof.matching_note && <p className="pf-term-step">{proof.matching_note}</p>}
        {proof.definitions.map((d) => (
          <article key={d.key}>
            <div className="pf-term-title">
              <strong>{d.title}</strong>
              <Link to={d.to} onClick={leave} aria-label={t("查看", "Open ") + d.title}>
                {d.to.includes("/rfqs?stage=")
                  ? t("查看这类询价", "Show enquiries")
                  : t("打开查看", "Open")}
                <ArrowUpRight size={14} aria-hidden />
              </Link>
            </div>
            <p>{d.meaning}</p>
            {d.step && (
              <p className="pf-term-step">
                <b>{d.restricted ? t("岗位权限", "Access") : t("下一步", "Next step")}</b>
                {d.step}
              </p>
            )}
            <div className="pf-term-source">
              <BookOpen size={13} aria-hidden />
              {d.source}
            </div>
          </article>
        ))}
      </section>
      {proof.live_answer && (
        <section aria-label={t("本次核对", "This check")} className="pf-term-data">
          <strong>
            <ListChecks size={16} aria-hidden />
            {proof.rfq ? t("当前业务", "Live records") : t("还需确认", "Needs clarification")}
          </strong>
          {proof.rfq?.priority && (
            <div className="pf-term-links">
              <Link
                to={proof.to}
                onClick={leave}
                aria-label={t("查看全部匹配询价", "Open matching enquiries")}
              >
                <b>{proof.rfq.total}</b>
                {t("全部匹配", "All matches")}
                <ArrowUpRight size={13} aria-hidden />
              </Link>
              <Link
                to={proof.rfq.priority.to}
                onClick={leave}
                aria-label={t("查看本人待跟进", "Open my follow-ups")}
              >
                <b>{proof.rfq.priority.total}</b>
                {t("本人待跟进", "My follow-ups")}
                <ArrowUpRight size={13} aria-hidden />
              </Link>
            </div>
          )}
          <p className="prose">{proof.live_answer}</p>
        </section>
      )}
    </div>
  )
}
