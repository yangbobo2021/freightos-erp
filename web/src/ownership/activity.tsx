// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef } from "react"
import { Link, useLocation, useSearchParams } from "react-router-dom"
import { ArrowUpRight, Clock3, History, ListChecks, RefreshCw } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { leads, roles, timestamp } from "../labels"
import { Heading, Load } from "../ui"
import {
  capacities,
  causes,
  elapsed,
  root,
  states,
  words,
  type Detail,
  type Interval,
  type Offer,
} from "./data"
import { Manage } from "./forms"
import { AsOf } from "./filters"

function Transfer({ offer: o }: { offer: Offer }) {
  const { t } = useLang()
  return (
    <li>
      <div className="ow-pair">
        <strong>
          {o.sender_name} → {o.name}
        </strong>
        <b className={o.late ? "ow-alert" : ""}>
          {t(...states[o.state])}
          {o.late && t(" · 超时", " · late")}
        </b>
      </div>
      <span>
        {timestamp(o.at)} → {o.decided_at ? timestamp(o.decided_at) : t("现在", "Now")} ·{" "}
        {elapsed(t, o.seconds)}
      </span>
      <span>
        {t("回复期限", "Respond by")} {timestamp(o.respond_by)}
        {o.channel === "team" ? t(" · 团队分派", " · Team assignment") : ""}
      </span>
      {o.reason && <p>{o.reason}</p>}
      {o.evidence &&
        !["source_changed", "membership_changed", "accept", "resume", "take", "wait"].includes(
          o.evidence,
        ) && <p>{o.evidence}</p>}
    </li>
  )
}

function Trace({ record: r, start, focus }: { record: Interval; start: boolean; focus: boolean }) {
  const { t } = useLang()
  const ref = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (focus && start) ref.current?.scrollIntoView({ block: "center" })
  }, [focus, start])
  return (
    <li className={(start ? "new-phase " : "") + (focus ? "ow-marked" : "")} ref={ref}>
      {start && (
        <header>
          <strong>{t(...r.stage_label)}</strong>
          <span>
            {t("原目标", "Original target")} {timestamp(r.expected)}
          </span>
        </header>
      )}
      <div className="ow-pair">
        <b>
          {r.name} · {t(...capacities[r.capacity])}
        </b>
        <strong>{elapsed(t, r.seconds)}</strong>
      </div>
      <span>
        {timestamp(r.start)} → {r.end ? timestamp(r.end) : t("现在", "Now")}
      </span>
      <div className="ow-meta">
        <span>{causes[r.reason] ? t(...causes[r.reason]) : r.reason}</span>
        {r.dispatch_by && (
          <span>
            {t("分派期限", "Dispatch by")} {timestamp(r.dispatch_by)}
          </span>
        )}
        {r.due !== r.expected && (
          <span>
            {t("跟进期限", "Follow up by")} {timestamp(r.due)}
          </span>
        )}
        {r.late_seconds > 0 && (
          <span className="ow-alert">
            {t("本段超时 ", "Late in interval ")}
            {elapsed(t, r.late_seconds)}
          </span>
        )}
        {r.actor_name && (
          <span>
            {t("记录人 ", "Recorded by ")}
            {r.actor_name}
          </span>
        )}
      </div>
      {r.waiting && (
        <p className="ow-wait">
          {t("等待", "Waiting")} · {t(...r.waiting_label)}
        </p>
      )}
      {r.note && r.note !== r.waiting && (
        <p>{r.partial && r.note === "历史接管|Existing work taken over" ? words(t, r.note) : r.note}</p>
      )}
      {!!r.operation && (
        <details>
          <summary>{t("操作凭据", "Operation reference")}</summary>
          <code>{r.operation}</code>
        </details>
      )}
    </li>
  )
}

export function Activity({ resource, id }: { resource: string; id: string }) {
  const { t } = useLang(),
    { workspace } = useApp(),
    loc = useLocation(),
    [params] = useSearchParams()
  const back =
    typeof loc.state?.from === "string" && loc.state.from.startsWith(root + "?") ? loc.state.from : root
  const {
    data: d,
    loading,
    error,
    retry,
  } = useQuery<Detail>("responsibilities/" + encodeURIComponent(resource) + "/" + encodeURIComponent(id))
  if (!d)
    return (
      <>
        <Heading back={back} title={t("责任记录", "Responsibility history")} />
        <Load error={error} retry={retry} />
      </>
    )
  const x = d.item
  const phase = params.get("phase")
  const elapsedNow = (d.ended ? Date.parse(d.ended) : Date.parse(d.as_of)) - Date.parse(x.expected)
  const manage = leads.includes(workspace.role)
  return (
    <>
      <Heading
        back={back}
        title={x.number + " · " + t(...x.label)}
        subtitle={
          x.subject ||
          (x.shipment_number && x.shipment_number !== x.number && x.shipment_number) ||
          t(...(x.current_stage_label || x.stage_label))
        }
        actions={
          <>
            <button
              className="icon"
              onClick={retry}
              aria-label={t("刷新责任记录", "Refresh responsibility history")}
            >
              <RefreshCw size={16} />
            </button>
            <Link className="btn primary" to={x.path}>
              {x.pending?.channel === "team"
                ? t("去团队任务", "Open team task")
                : t("打开原业务", "Open source")}
              <ArrowUpRight size={16} />
            </Link>
          </>
        }
      />
      <div className="ow-side">
        <div className="ow-stack">
          <section className="card ow-panel">
            <div className="ow-pair">
              <h2>
                <ListChecks size={18} />
                {t(...(x.current_stage_label || x.stage_label))}
              </h2>
              <span className={"ow-state " + (d.ended ? "finished" : x.late ? "warn" : "")}>
                {d.ended
                  ? t("已结束", "Ended")
                  : x.late
                    ? t("行动已超时", "Action overdue")
                    : t("办理中", "Open")}
              </span>
            </div>
            {x.current_stage_label && (
              <p className="ow-note">
                {t("计时节点 · ", "Timed stage · ")}
                {t(...x.stage_label)}
                {t(
                  "。有效期变化不会自动交接或重置计时。",
                  ". Expiry does not transfer responsibility or restart the clock.",
                )}
              </p>
            )}
            <div className="ow-profile">
              <div>
                <span>{d.ended ? t("最后负责人", "Last owner") : t(...capacities[x.capacity])}</span>
                <strong>{x.name}</strong>
                <span>{d.ended ? t(...capacities[x.capacity]) : t(...roles[x.role])}</span>
              </div>
              <div>
                <span>{t("节点停留", "Stage duration")}</span>
                <strong>{elapsed(t, x.seconds)}</strong>
                <span>
                  {t("本段 ", "Current interval ")}
                  {elapsed(t, x.responsible_seconds)}
                </span>
              </div>
              <div>
                <span>{t("超过原目标", "Beyond target")}</span>
                <strong className={elapsedNow > 0 ? "ow-alert" : ""}>
                  {elapsed(t, elapsedNow / 1000)}
                </strong>
                <span>{t("实际经过时间", "Elapsed time")}</span>
              </div>
            </div>
            <dl className="ow-dates">
              <dt>{t("进入节点", "Entered stage")}</dt>
              <dd>{timestamp(x.phase_at)}</dd>
              <dt>{t("本段开始", "Interval start")}</dt>
              <dd>{timestamp(x.since)}</dd>
              <dt>{t("节点原目标", "Original target")}</dt>
              <dd>{timestamp(x.expected)}</dd>
              <dt>{t("原业务期限", "Source deadline")}</dt>
              <dd>
                {x.source_due
                  ? timestamp(x.source_due)
                  : t("未约定，使用机构跟进目标", "Unspecified, office target applies")}
              </dd>
              {x.dispatch_by && (
                <>
                  <dt>{t("分派期限", "Dispatch by")}</dt>
                  <dd>{timestamp(x.dispatch_by)}</dd>
                </>
              )}
              <dt>{d.ended ? t("结束时间", "Ended at") : t("最早行动期限", "Action due")}</dt>
              <dd className={x.late && !d.ended ? "ow-alert" : ""}>{timestamp(d.ended || x.due)}</dd>
              {x.escalation && (
                <>
                  <dt>{t("超时协调人", "Escalate to")}</dt>
                  <dd>{x.escalation.name}</dd>
                </>
              )}
            </dl>
            {x.waiting && !d.ended && (
              <p className="ow-wait">
                <Clock3 size={15} /> {t(...x.waiting_label)}
              </p>
            )}
            <AsOf time={d.as_of} zone={d.zone} />
          </section>
          <section className="card ow-panel">
            <h2>
              <History size={18} />
              {t("责任时间线", "Ownership timeline")}
            </h2>
            {d.history.some((r) => r.partial) && (
              <p className="ow-note">
                {t(
                  "历史工作从接管时开始计时，接管前的负责人和经过时间未知。",
                  "Timing starts at takeover for existing work. Earlier owners and elapsed time are unknown.",
                )}
              </p>
            )}
            <ol className="ow-trace">
              {d.history.map((r, i) => (
                <Trace
                  key={r.id}
                  record={r}
                  start={r.phase !== d.history[i - 1]?.phase}
                  focus={phase === r.phase}
                />
              ))}
            </ol>
          </section>
        </div>
        <div className="ow-stack">
          <div className="ow-large-action">
            {!loading && <Manage key={d.basis} data={d} retry={retry} />}
          </div>
          {d.offers.length > 0 && (
            <section className="card ow-panel">
              <h2>{t("交接记录", "Handover history")}</h2>
              <ol className="ow-offers">
                {[...d.offers].reverse().map((o) => (
                  <Transfer key={o.channel + o.id} offer={o} />
                ))}
              </ol>
            </section>
          )}
          {manage && (
            <aside className="card ow-panel">
              <h2>{t("运营复盘", "Review performance")}</h2>
              <Link className="link" to={root + "?tab=analysis&q=" + encodeURIComponent(x.number)}>
                {t("查看本业务各节点", "Inspect all stages")}
              </Link>
              {x.shipment && (
                <Link className="link" to={root + "?tab=analysis&shipment=" + x.shipment}>
                  {t("查看同票并行工作", "See parallel work on this job")} · {x.shipment_number}
                </Link>
              )}
            </aside>
          )}
        </div>
      </div>
    </>
  )
}
