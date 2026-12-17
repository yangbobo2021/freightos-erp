// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ArrowUpRight, ChevronRight, CornerDownRight, FilePenLine, Info } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang } from "../api"
import { Copy } from "../panels"
import { savedStep } from "../rfq/locate"
import type { Answer, Capability, Goal } from "./types"
import type { TaskSession } from "./useTask"
import "./goals.css"

type Props = { task: TaskSession; leave: () => void }

function Document({ card, task }: { card: Capability; task: TaskSession }) {
  const { t } = useLang()
  const body = card.document!
  const current = task.current.draft?.note || ""
  const includes = current.includes(body)
  const note = includes ? current : [current, body].filter(Boolean).join("\n\n")
  return (
    <div className="pf-document">
      <p className="prose">{body}</p>
      <small>{t("供人工核对，未发送或登记。", "For review. Nothing sent or logged.")}</small>
      <div className="actions">
        <button
          type="button"
          className="btn"
          disabled={task.saving || task.current.state !== "active" || note.length > 12000}
          onClick={() => {
            if (!includes) task.amend({ note })
            task.show("work")
            requestAnimationFrame(() =>
              document.querySelector<HTMLTextAreaElement>(".pf-working-note")?.focus(),
            )
          }}
        >
          <FilePenLine size={14} />
          {includes
            ? t("打开工作笔记", "Open notes")
            : current
              ? t("追加到工作笔记", "Append to notes")
              : t("继续编辑草稿", "Edit draft")}
        </button>
        <Copy value={body} />
      </div>
      {note.length > 12000 && (
        <small>
          {t("笔记空间不足，请复制草稿。", "Not enough room in notes. Copy the draft instead.")}
        </small>
      )}
    </div>
  )
}

function Source({
  card,
  leave,
  task,
  showTitle,
  hasText,
}: Props & { card: Capability; showTitle: boolean; hasText: boolean }) {
  const { t } = useLang()
  const term = card.category === "term"
  const saved = savedStep(card.key, card.to, card.related)
  const linkName = card.issue
    ? t("核实前提", "Check prerequisites")
    : card.record
      ? t("定位入口", "Locate step")
      : card.selection_required || saved
        ? t("选择记录", "Select record")
        : t("打开查看", "Open")
  const contents = term ? (
    <>
      <p>{card.meaning}</p>
      {card.step && (
        <p className="pf-term-step">
          <b>{card.restricted ? t("岗位权限", "Access") : t("下一步", "Next step")}</b>
          {card.step}
        </p>
      )}
    </>
  ) : (
    <>
      <p>{card.condition}</p>
      <p>{card.effect}</p>
    </>
  )
  return (
    <div className="pf-grounding" data-capability={card.key}>
      <div className="pf-term-title">
        {showTitle && (
          <strong>
            {card.related && t("关联步骤 · ", "Related step · ")}
            {card.title}
          </strong>
        )}
        <Link
          to={saved || card.to}
          state={saved || card.selection_required ? { locateStep: true } : undefined}
          onClick={leave}
          aria-label={linkName + " · " + card.title}
        >
          {linkName} <ArrowUpRight size={14} aria-hidden />
        </Link>
      </div>
      {card.changed && (
        <p className="pf-goal-note">
          {card.changed === "explicit"
            ? t(
                "问题中指定了另一份记录，以下按指定编号核对。",
                "Checked the number in your question. It differs from the page selection.",
              )
            : card.changed === "record"
              ? t("已切换记录，以下按当前选择核对。", "Selection changed. Checked the current record.")
              : t("业务有更新，以下按最新资料核对。", "Data changed. Current details checked.")}
        </p>
      )}
      {card.record && (
        <small>
          {card.record} · v{card.version} ·{" "}
          {card.issue ? t("暂不可用", "Unavailable") : t("已核对入口", "Entry checked")}
        </small>
      )}
      {card.issue && (
        <p className="pf-goal-note">
          <Info size={14} aria-hidden />
          {card.issue}
        </p>
      )}
      {card.summary && <p className="pf-goal-summary">{card.summary}</p>}
      {card.impact && card.impact.length > 0 && (
        <section className="pf-impact" aria-label={t("影响预览", "Impact preview")}>
          <b>{t("影响预览", "Impact preview")}</b>
          <small>{t("当前 → 预计变化后 · 尚未执行", "Now → projected · not executed")}</small>
          <dl>
            {card.impact.map((line, i) => (
              <div key={i}>
                <dt>
                  {line.to ? (
                    <Link className="link" to={line.to} onClick={leave}>
                      {line.label} ↗
                    </Link>
                  ) : (
                    line.label
                  )}
                </dt>
                <dd>
                  <span>{line.before}</span> → <strong>{line.after}</strong>
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      {card.entry_only && (
        <small>
          {t(
            "业务目录入口，具体操作须在页面核对。",
            "Module entry. Check the available controls on the page.",
          )}
        </small>
      )}
      {card.route && (
        <ol className="pf-breadcrumb" aria-label={t("操作路径", "Steps")}>
          {card.route.map((step, i) => (
            <li key={i}>
              {i > 0 && <ChevronRight size={12} aria-hidden />}
              {step}
            </li>
          ))}
        </ol>
      )}
      {!hasText || term || card.issue || card.impact ? (
        contents
      ) : (
        <details>
          <summary>{t("查看条件和操作后果", "Conditions and effects")}</summary>
          {contents}
        </details>
      )}
      {card.document && <Document card={card} task={task} />}
    </div>
  )
}

function Result({
  row,
  index,
  total,
  reply,
  ...props
}: Props & { row: Goal; index: number; total: number; reply: Answer }) {
  const { t } = useLang()
  const primary = row.cards.filter((c) => !c.related)
  const one = primary.length === 1 ? primary[0] : null
  const heading = row.status === "pending" ? row.subject : one?.title || (total > 1 ? row.subject : "")
  const read = reply.proof
  const live = read?.rfq?.priority
  return (
    <article className="pf-goal" data-status={row.status} aria-label={heading || row.subject}>
      {(total > 1 || heading) && (
        <div className="pf-goal-head">
          {total > 1 && <span>{String(index + 1).padStart(2, "0")}</span>}
          <b>{heading}</b>
        </div>
      )}
      {row.text && <p className="prose pf-explanation">{row.text}</p>}
      {row.note && (
        <p className="pf-goal-note">
          <Info size={14} aria-hidden />
          {row.note}
        </p>
      )}
      {row.destinations && (
        <div className="pf-nav-choices">
          {row.destinations.map(({ title, view }) => (
            <button
              className="btn"
              key={view.destination}
              data-view-key={view.destination}
              onClick={() => void props.task.reopen(view, props.leave)}
            >
              {title}
              <ArrowUpRight size={15} aria-hidden />
            </button>
          ))}
        </div>
      )}
      {row.cards.map((card) => (
        <Source
          key={card.key}
          card={card}
          {...props}
          showTitle={heading !== card.title}
          hasText={!!row.text}
        />
      ))}
      {row.reads.map((r, i) => (
        <div className="pf-goal-reading" key={i}>
          {r.tool === "get_enquiries" && live && (
            <section className="pf-term-data">
              <strong>{t("当前业务", "Live records")}</strong>
              <div className="pf-term-links">
                <Link
                  to={read.to}
                  onClick={props.leave}
                  aria-label={t("查看全部匹配询价", "Open matching enquiries")}
                >
                  <b>{read.rfq?.total}</b>
                  {t("全部匹配", "All matches")}
                  <ArrowUpRight size={13} />
                </Link>
                <Link
                  to={live.to}
                  onClick={props.leave}
                  aria-label={t("查看本人待跟进", "Open my follow-ups")}
                >
                  <b>{live.total}</b>
                  {t("本人待跟进", "My follow-ups")}
                  <ArrowUpRight size={13} />
                </Link>
              </div>
            </section>
          )}
          <p className="prose">
            {r.tool === "get_my_tasks" && read?.agenda?.summary ? read.agenda.summary : r.text}
          </p>
          {row.navigation && r.tool === "open_view" ? (
            <button
              className="plain link pf-view-open"
              data-view-key={row.navigation.destination}
              onClick={() => void props.task.reopen(row.navigation!, props.leave)}
            >
              {t("打开", "Open")} · {r.title} <ArrowUpRight size={15} aria-hidden />
            </button>
          ) : (
            r.to &&
            r.to !== read?.to && (
              <Link className="link" onClick={props.leave} to={r.to}>
                {r.title} ↗
              </Link>
            )
          )}
        </div>
      ))}
    </article>
  )
}

export function GoalAnswer({ reply, ...props }: Props & { reply: Answer }) {
  const { t } = useLang()
  const agent = reply.agent!
  const goals = agent.goals!
  const choices = agent.choices || []
  const visible = goals.flatMap((g) => g.cards.map((c) => c.key))
  return (
    <div className="pf-guidance pf-goals" aria-label={t("分项回答", "Goal details")}>
      {reply.review_failed && (
        <p className="pf-goal-note">
          {t(
            "补充核查未完成，以下保留首轮说明与系统依据。",
            "Additional review unavailable. Initial guidance and local facts retained.",
          )}
        </p>
      )}
      {!!agent.pending && (
        <p className="pf-pending">
          {t("待核实", "Needs clarification")} · {agent.pending}
        </p>
      )}
      {reply.proof?.definitions?.length && !reply.degraded ? (
        <small>
          {t("模型根据你的描述匹配了业务定义。", "The model matched your description to product terms.")}
        </small>
      ) : null}
      {goals.map((row, i) => (
        <Result key={i} row={row} index={i} total={goals.length} reply={reply} {...props} />
      ))}
      {choices.length > 0 && choices.some((c) => !visible.includes(c.key)) && (
        <div className="pf-continue">
          <span>
            <CornerDownRight size={14} aria-hidden />
            {t("可以接着问", "Continue with")}
          </span>
          <ol>
            {choices.map((choice) => (
              <li key={choice.key}>{choice.title}</li>
            ))}
          </ol>
        </div>
      )}
    </div>
  )
}
