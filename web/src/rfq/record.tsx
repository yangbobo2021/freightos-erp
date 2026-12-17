// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link, useLocation } from "react-router-dom"
import {
  ArrowRight,
  BadgeCheck,
  CalendarClock,
  Check,
  ChevronRight,
  CircleAlert,
  FileText,
  History,
  MessagesSquare,
  Paperclip,
  Plus,
  RefreshCw,
  Sparkles,
  UserPlus,
} from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { AskClient, ReplyButton } from "../inbound"
import { fields, leads, money, states, timestamp } from "../labels"
import { describe, nameOf } from "../movement"
import { Card } from "../panels"
import { channels as contacts } from "../sales/communication"
import { losses } from "../sales/data"
import { Prepare } from "../studio"
import type { Mail } from "../types"
import { Flag, Heading, Load } from "../ui"
import { CommandDialog } from "./action"
import { DutyBadge } from "../ownership/badge"
import { Deadline, RouteLabel, Stage, useFresh } from "./common"
import { channels, decision, events, sources, type Dossier, type Selection, type Show } from "./data"
import { Letter, Suppliers } from "./suppliers"

function Progress({ row: r, show }: { row: Dossier; show: Show }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const canManage =
    r.active && r.basis && (!r.owner || r.owner === r.me || leads.includes(workspace.role))
  return (
    <section className="card rq-progress">
      <div className="rq-profile">
        <div>
          <small>
            {r.number} · {nameOf(t, channels, r.channel)}
          </small>
          <h2>
            {r.customer ? (
              <Link to={"/customers/" + r.customer}>
                {r.customer_name} <ChevronRight size={14} />
              </Link>
            ) : (
              r.sender || t("客户待核对", "Identify customer")
            )}
          </h2>
          {r.owner_missing && (
            <small className="rq-risk">
              {t("原负责人已失效，请重新分派。", "Previous owner unavailable. Reassign.")}
            </small>
          )}
        </div>
        <RouteLabel entry={r} />
        <div>
          <Stage entry={r} />
          <small>
            {r.owner_name
              ? t("经办 · ", "Handler · ") + r.owner_name
              : r.responsibility
                ? t("待分派", "To assign")
                : "—"}
          </small>
        </div>
        <Deadline entry={r} />
      </div>
      {r.responsibility && (
        <div className="rq-duty">
          <DutyBadge value={r.responsibility} />
        </div>
      )}
      <details className="rq-stage-help">
        <summary>{t("为什么是这个阶段？", "Why this stage?")}</summary>
        <p>{t(...r.stage_meaning)}</p>
      </details>
      <ol className="rq-trail">
        {[
          [t("收件", "Received"), r.received_at, ""],
          [t("首响", "First response"), r.first_at, r.reply_due],
          [t("首次报价", "Issued"), r.issued_at, r.price_due],
          [t("成交转单", "Converted"), r.shipment?.number, null],
        ].map(([label, at, due], index) => {
          const done = !!at
          const past =
            due &&
            (at ? Date.parse(at) > Date.parse(due) : r.active && Date.parse(r.as_of) > Date.parse(due))
          return (
            <li key={label} className={past ? "past" : done ? "done" : ""}>
              <b>
                {done ? <Check size={13} /> : past ? <CircleAlert size={13} /> : <span />}
                {label}
              </b>
              {index === 3 ? (
                <>
                  {r.shipment ? (
                    <Link className="link" to={"/shipments/" + r.shipment.id}>
                      {r.shipment.number} →
                    </Link>
                  ) : (
                    <span>
                      {r.stage === "accepted"
                        ? t("客户已接受", "Client accepted")
                        : r.loss
                          ? nameOf(t, losses, r.loss)
                          : "—"}
                    </span>
                  )}
                </>
              ) : (
                <>
                  <span>{at ? timestamp(at) : due && r.active ? timestamp(due) : "—"}</span>
                  {index === 0 ? (
                    <small>{r.zone}</small>
                  ) : (
                    <small>
                      {at
                        ? past
                          ? t("超时完成", "Late")
                          : due
                            ? t("按时", "On time")
                            : t("时限未知", "No target")
                        : r.active && due
                          ? past
                            ? t("已超时", "Late")
                            : t("目标时限", "Target")
                          : t("未记录", "Unrecorded")}
                      {index === 1 && r.first_via && " · " + nameOf(t, sources, r.first_via)}
                      {at && due && " · " + timestamp(due)}
                    </small>
                  )}
                </>
              )}
            </li>
          )
        })}
      </ol>
      {r.basis && (
        <div className="rq-targets">
          <span>
            {r.rule?.legacy
              ? t("历史询价，未追溯设定时限", "Legacy enquiry without retroactive targets")
              : r.rule?.matched
                ? t("匹配分派规则", "Routing rule matched") + " · v" + r.rule.version
                : t("收件时未匹配分派规则", "No routing match at receipt")}
          </span>
          {r.initial_due !== r.price_due && (
            <span>
              {t("最初报价目标", "Original target")} · {r.initial_due ? timestamp(r.initial_due) : "—"}
            </span>
          )}
          {canManage && !r.issued_at && (
            <button className="link plain" onClick={() => show({ action: "promise" })}>
              {t("调整报价承诺", "Change quote deadline")}
            </button>
          )}
        </div>
      )}
    </section>
  )
}

function Source({ row: r, show }: { row: Dossier; show: Show }) {
  const { t } = useLang(),
    { ask } = useApp()
  const { data: mail, error, retry } = useQuery<Mail>("inbox/" + r.id)
  const locked = !mail || mail.version !== r.version
  const title = (k: string) => (fields[k] ? t(...fields[k]) : k)
  const evidence = [
    "goods",
    "category",
    "equipment",
    "quantity",
    "weight",
    "volume",
    "packages",
    "ready_on",
    "deliver_by",
    "incoterm",
  ]
  return (
    <Card
      title={
        <>
          <FileText size={17} />
          {t("需求与凭据", "Request & evidence")}
        </>
      }
      actions={
        <Link className="btn tiny" to={"/inbox/" + r.id}>
          {t("核对原件", "Review source")}
          <ArrowRight size={14} />
        </Link>
      }
    >
      <div className="rq-source">
        <div className="rq-inline">
          <Paperclip size={15} />
          {r.attachment_count}{" "}
          {t("份当前附件", r.attachment_count === 1 ? "current file" : "current files")} ·{" "}
          {r.replies.length} {t("次补件", r.replies.length === 1 ? "reply" : "replies")} ·{" "}
          {r.reviewed ? t("已核对", "Checked") : t("待核对", "Unchecked")}
        </div>
        {mail && !locked ? (
          <details className="rq-original">
            <summary>
              {t("来件原文", "Original request")} · {mail.sender || mail.subject}
            </summary>
            <p>{mail.body || "—"}</p>
            <small>SHA-256 · {mail.source_hash}</small>
          </details>
        ) : error ? (
          <Load error={error} retry={retry} />
        ) : mail && locked ? (
          <Flag danger>{t("来件已更新，请刷新后复核。", "Source changed. Refresh to review.")}</Flag>
        ) : null}
        <dl className="rq-facts">
          {evidence
            .filter((k) => r.fields[k])
            .map((k) => (
              <div key={k}>
                <dt>{title(k)}</dt>
                <dd>{describe(t, k, r.fields[k])}</dd>
              </div>
            ))}
        </dl>
        {r.conflicts.length > 0 && (
          <Flag danger>
            {t("凭据有冲突", "Conflicting evidence")} · {r.conflicts.map(title).join(" / ")}
          </Flag>
        )}
        {r.active && r.missing.length > 0 && (
          <div className="rq-needs">
            <strong>{t("建议补充", "Suggested details")}</strong> · {r.missing.map(title).join(" / ")}
          </div>
        )}
        {r.active && r.draft.zh && <Letter draft={r.draft} />}
        {r.active && (
          <div className="actions">
            {r.missing.length > 0 && (
              <button
                className="btn ai"
                onClick={() =>
                  ask({
                    question: t(
                      "这份询价还缺什么？起草补件追问。",
                      "What is missing from this enquiry? Draft a clarification.",
                    ),
                  })
                }
              >
                <Sparkles size={15} />
                {t("助手核对缺项", "Check missing details")}
              </button>
            )}
            {mail && r.portal && (
              <AskClient
                row={{
                  ...mail,
                  ...(mail.client ? { client: { ...mail.client, suggestion: r.draft } } : {}),
                }}
                disabled={locked}
                update={retry}
              />
            )}
            {mail && <ReplyButton row={mail} disabled={locked} update={retry} />}
            {r.basis && r.missing.length > 0 && !r.portal && (
              <button
                className="link plain"
                onClick={() => show({ action: "contact", kind: "clarify" })}
              >
                {t("已向客户追问", "Log clarification sent")}
              </button>
            )}
          </div>
        )}
        {r.questions.map((q) => (
          <div key={q.id} className="rq-contact">
            <small>
              {timestamp(q.created_at)} ·{" "}
              {q.answered_id ? t("客户已补充", "Answered") : t("等待客户回复", "Awaiting details")}
            </small>
            <p>{q.message}</p>
          </div>
        ))}
        {r.replies.map((q) => (
          <Link to={"/inbox/" + r.id} key={q.id} className="link">
            {timestamp(q.created_at)} · {q.subject} →
          </Link>
        ))}
      </div>
    </Card>
  )
}

function Quotes({ row: r }: { row: Dossier }) {
  const { t } = useLang(),
    { open } = useApp()
  const available = r.active && r.reviewed && r.customer_active && r.stage !== "waiting"
  function create() {
    open({
      kind: "quotes",
      initial: {
        quantity: "",
        equipment: "",
        ...r.fields,
        enquiry: r.id,
        enquiry_version: r.version,
        customer: r.customer,
        opportunity: r.opportunity,
        opportunity_version: r.opportunity_version,
      },
    })
  }
  return (
    <Card
      title={
        <>
          <BadgeCheck size={17} />
          {t("对客报价", "Customer offers")} · {r.offers?.length || 0}
        </>
      }
      actions={
        r.entry_blocks &&
        !r.entry_blocks.rates && (
          <button className="btn tiny" onClick={create}>
            <Plus size={14} />
            {t("创建报价", "Create quote")}
          </button>
        )
      }
    >
      <div className="rq-quotes">
        {!!r.offers?.length ? (
          <>
            {r.offers.map((q) => (
              <Link className="rq-quote" to={"/quotes/" + q.id} key={q.id}>
                <div>
                  <b>
                    {q.number} · {q.carrier}
                  </b>
                  <small>
                    {t("有效至", "Valid to")} {q.valid_until}
                    {q.follow_on && " · " + t("下次跟进", "Follow-up") + " " + q.follow_on}
                  </small>
                </div>
                <div>
                  {Object.entries(q.totals).map(([code, v]) => (
                    <div key={code}>
                      <strong>
                        {code} {money(v.sell, code)}
                      </strong>
                      <small>
                        {t("预计毛利", "Gross profit")} {money(v.margin, code)}
                      </small>
                    </div>
                  ))}
                </div>
                <div>
                  <span className="rq-stage">{nameOf(t, states, q.state)}</span>
                  {q.source_changed && (
                    <small className="rq-risk">{t("来源已更新", "Source changed")}</small>
                  )}
                  {q.decision && <small>{nameOf(t, decision, q.decision)}</small>}
                </div>
                <ChevronRight size={16} />
              </Link>
            ))}
            <small>
              {t(
                "进入对应报价办理审批、出具、登记客户反馈或转单。同一需求只可转单一次。",
                "Open an offer to review, issue, record feedback or convert. Each request can convert only once.",
              )}
            </small>
          </>
        ) : (
          <p className="hint">
            {available
              ? t(
                  "可从供应商回价、协议运价或人工核价起草。",
                  "Start from a supplier offer, tariff or manual pricing.",
                )
              : t("暂无关联报价。", "No associated quotes.")}
          </p>
        )}
        {r.shipment && (
          <Link className="btn primary" to={"/shipments/" + r.shipment.id}>
            {t("查看成交单票", "Converted shipment")} · {r.shipment.number}
            <ArrowRight size={16} />
          </Link>
        )}
        <div className="actions">
          {r.opportunity ? (
            <Link className="link" to={"/pipeline/" + r.opportunity}>
              {t("销售机会", "Opportunity")} · {r.sales_number} →
            </Link>
          ) : (
            available && (
              <Link className="link" to={"/pipeline?new=1&enquiry=" + r.id}>
                {t("建立销售机会", "New opportunity")} →
              </Link>
            )
          )}
          {r.follow_on && (
            <small>
              {t("机会跟进日", "Opportunity follow-up")} · {r.follow_on}
            </small>
          )}
        </div>
      </div>
    </Card>
  )
}

function HistoryPanel({ row: r }: { row: Dossier }) {
  const { t } = useLang()
  const { members } = useApp()
  const member = (id: unknown) =>
    members.find((x) => x.id === id)?.name ||
    (id ? "#" + id : t("当时未指定经办人", "No handler recorded then"))
  return (
    <Card
      title={
        <>
          <History size={17} />
          {t("跟进记录", "Activity")} · {r.events?.length}
        </>
      }
    >
      <div className="rq-history">
        {r.active && r.next_at && r.follow && (
          <div className="rq-promise">
            <small>
              <CalendarClock size={13} /> {timestamp(r.next_at)}
            </small>
            <b>{r.follow}</b>
          </div>
        )}
        {r.events?.map((e) => {
          const d = e.details
          return (
            <div key={e.id} className="rq-log">
              <b>{nameOf(t, events, e.kind)}</b>
              <small>
                {timestamp(e.at)} · {e.actor}
              </small>
              {e.kind === "assign" && (
                <span>
                  {member(d.before)} → {member(d.after)}
                </span>
              )}
              {e.kind === "deadline" && (
                <span>
                  {d.before ? timestamp(String(d.before)) : "—"} → {timestamp(String(d.after))}
                </span>
              )}
              {d.channel && (
                <span>
                  {nameOf(t, contacts, String(d.channel))} · {d.recipient}{" "}
                  {d.happened_at && " · " + timestamp(String(d.happened_at))}
                </span>
              )}
              {d.bid && (
                <span>
                  {d.bid} · {d.supplier || d.quote || nameOf(t, events, e.kind)}
                </span>
              )}
              {d.reason && <span>{nameOf(t, losses, String(d.reason))}</span>}
              <p>{e.evidence}</p>
              {d.next_at && (
                <small>
                  {timestamp(String(d.next_at))} · {d.next_step}
                </small>
              )}
            </div>
          )
        })}
        <div className="rq-log">
          <b>{t("收到询价", "Enquiry received")}</b>
          <small>
            {timestamp(r.received_at)} · {nameOf(t, channels, r.channel)}
          </small>
          {r.rule?.assigned && (
            <p>
              {t("自动分派", "Auto-assigned")} · {member(r.rule.assigned)}
            </p>
          )}
        </div>
      </div>
    </Card>
  )
}

export function RecordPage({ id }: { id: string }) {
  const { t } = useLang(),
    { workspace, ask } = useApp(),
    { state, hash } = useLocation()
  const { data: r, error, retry, loading } = useQuery<Dossier>(/^\d+$/.test(id) ? "rfqs/" + id : null)
  const [selected, choose] = useState<{ row: Dossier; command: Selection }>()
  useFresh(retry, !!selected)
  useEffect(() => {
    if (["#suppliers", "#customer-offers"].includes(hash) && r?.id)
      document.getElementById(hash.slice(1))?.scrollIntoView({ block: "start" })
  }, [hash, r?.id])
  if (!r)
    return (
      <Load
        error={
          error || (!/^\d+$/.test(id) ? t("请核对询价编号", "Check the enquiry number") : undefined)
        }
        retry={retry}
      />
    )
  const lead = leads.includes(workspace.role)
  const manage = r.active && r.basis && (lead || r.owner === r.me || !r.owner)
  const show: Show = (command) => choose({ row: r, command })
  const returnTo =
    "/rfqs" + (typeof state?.filters === "string" && state.filters ? "?" + state.filters : "")
  return (
    <fieldset className="rq-desk rq-detail" aria-label={r.number} disabled={loading}>
      <Heading
        back={returnTo}
        title={r.subject}
        subtitle={
          <span>
            {r.number} · {t("来件版本", "Source version")} {r.edition + 1} · {t("核对时间", "As of")}{" "}
            {loading ? (
              <span role="status">{t("正在更新询价，请稍候。", "Updating enquiry. Please wait.")}</span>
            ) : (
              timestamp(r.as_of)
            )}
          </span>
        }
        actions={
          <>
            <button
              aria-label={t("刷新询价", "Refresh enquiry")}
              className="icon"
              disabled={loading}
              onClick={retry}
            >
              <RefreshCw size={16} className={loading ? "spin" : ""} />
            </button>
            {r.responsibility?.pending && r.responsibility.to && (
              <Link className="btn primary" to={r.responsibility.to}>
                {r.responsibility.pending.recipient === r.me
                  ? t("核对并接手", "Review and accept")
                  : t("查看交接", "View handover")}
              </Link>
            )}
            {manage && !r.owner && !r.responsibility?.pending && (
              <button className="btn primary" onClick={() => show({ action: "assign", claim: true })}>
                <UserPlus size={16} />
                {t("认领询价", "Claim enquiry")}
              </button>
            )}
            {manage && !r.responsibility?.pending && (r.owner || lead) && (
              <button className="btn" onClick={() => show({ action: "assign" })}>
                {r.owner ? t("转交询价", "Transfer") : t("分派询价", "Assign enquiry")}
              </button>
            )}
            {r.active && r.basis && (!r.responsibility?.pending || r.owner) && (
              <button
                className={"btn " + (r.owner ? "primary" : "")}
                onClick={() => show({ action: "contact", kind: r.first_at ? "follow" : "response" })}
              >
                <MessagesSquare size={15} />
                {t("登记跟进", "Log follow-up")}
              </button>
            )}
            {r.stage === "lost" && lead && (
              <button className="btn primary" onClick={() => show({ action: "reopen" })}>
                {t("重新跟进", "Reopen enquiry")}
              </button>
            )}
          </>
        }
      />
      <div className="stack">
        <Progress row={r} show={show} />
        {r.active && (
          <div className="rq-suggest">
            <div>
              <Sparkles size={16} />
              <b>{t("下一步", "Next step")}</b>
              <span>{t(...r.next_step)}</span>
            </div>
            <div className="actions">
              {(!r.reviewed || !r.customer) && (
                <Link to={"/inbox/" + id} className="btn primary">
                  {t("核对来件", "Review request")}
                  <ArrowRight size={14} />
                </Link>
              )}
              <button
                className="btn ai"
                onClick={() =>
                  ask({
                    question: t("这条询价下一步怎么处理？", "What is the next step for this enquiry?"),
                  })
                }
              >
                {t("询问助手", "Ask assistant")}
              </button>
              {!r.edition && r.basis && <Prepare input={{ source: r.id }} />}
            </div>
          </div>
        )}
        <div className={"rq-layout" + (r.basis ? "" : " rq-only")}>
          <div className="stack">
            <Source row={r} show={show} />
            {r.basis && (
              <>
                <Suppliers row={r} show={show} />
                <div id="customer-offers">
                  <Quotes row={r} />
                </div>
              </>
            )}
          </div>
          {r.basis && (
            <div className="stack">
              <HistoryPanel row={r} />
              {manage && (
                <div className="rq-end">
                  <button className="link plain" onClick={() => show({ action: "loss" })}>
                    {t("登记流失", "Record loss")}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      {selected && (
        <CommandDialog row={selected.row} selection={selected.command} close={() => choose(undefined)} />
      )}
    </fieldset>
  )
}
