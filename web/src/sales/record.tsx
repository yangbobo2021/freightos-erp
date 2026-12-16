// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, CalendarCheck2, CheckCircle, History as HistoryIcon } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { day, leads, sales, timestamp } from "../labels"
import { modes, nameOf, modeLabel, categories } from "../movement"
import { Card } from "../panels"
import { Heading, Status, Flag, Load, Lane } from "../ui"
import { QuoteFigures } from "../prices"
import { Prepare } from "../studio"
import { Phase } from "./phase"
import { DealForm } from "./forms"
import {
  isOpen,
  losses,
  kinds,
  remaining,
  type Detail,
  type History,
  type Offer,
  type Purpose,
  type Request,
} from "./data"

function Bid({ item: q }: { item: Offer }) {
  const { t } = useLang()
  return (
    <article className="op-bid">
      <div className="op-top">
        <Link className="link" to={"/quotes/" + q.id}>
          {q.number} · v{q.version} <ArrowRight size={15} />
        </Link>
        <Status value={q.state} />
      </div>
      <div>
        {q.carrier} · <Lane from={q.origin} to={q.destination} />
      </div>
      <small>
        {modeLabel(t, q)} · {nameOf(t, categories, q.category)} · {q.quantity} × {q.equipment} ·{" "}
        <span className={q.valid_until < day() && !["won", "void"].includes(q.state) ? "op-late" : ""}>
          {t("有效至", "Valid to")} {q.valid_until}
        </span>
      </small>
      {q.source_changed && q.state !== "void" && (
        <Flag danger>
          {t("客户已补件，请核对并重新报价。", "New evidence. Check the reply and reprice.")}
        </Flag>
      )}
      <QuoteFigures totals={q.totals} />
    </article>
  )
}

function Timeline({ list, id }: { list: History; id: number }) {
  const { t } = useLang(),
    { members } = useApp()
  const [show, more] = useState(false)
  const older = useQuery<History>(
    show && list.earlier ? "pipeline/" + id + "/history?earlier=" + list.earlier : null,
  )
  function rep(value?: number) {
    const m = members.find((x) => x.id === value)
    return m?.name || m?.username || "—"
  }
  return (
    <>
      {list.events.map((v) => {
        const quotes = v.facts.ended || v.facts.offers
        const done = v.facts.outcome
        return (
          <div className="op-activity" key={v.id}>
            <div className="op-top">
              <b>{nameOf(t, kinds, v.kind)}</b>
              <small>
                {timestamp(v.at)} · {v.actor}
              </small>
            </div>
            <div>
              {v.facts.quote ? (
                <Link className="link" to={"/quotes/" + v.facts.quote.id}>
                  {v.evidence} · v{v.facts.quote.version}
                </Link>
              ) : (
                v.evidence
              )}
            </div>
            {done?.reason && <small>{nameOf(t, losses, done.reason)}</small>}
            {v.before.owner && v.before.owner !== v.after.owner && (
              <small>
                {rep(v.before.owner)} → {rep(v.after.owner)}
              </small>
            )}
            {(v.after.next_step !== v.before.next_step || v.after.next_on !== v.before.next_on) && (
              <small>
                {v.after.next_on} · {v.after.next_step}
              </small>
            )}
            {v.before.commitment !== v.after.commitment &&
              (v.before.commitment || v.after.commitment) && (
                <small>
                  {t("承诺", "Commitments")} · {v.before.commitment && v.before.commitment + " → "}
                  {v.after.commitment || "—"}
                </small>
              )}
            {v.before.requirement && v.before.requirement !== v.after.requirement && (
              <small>
                {v.before.requirement} → {v.after.requirement}
              </small>
            )}
            {v.facts.quote && (
              <details>
                <summary>{t("当时报价", "Recorded offer")}</summary>
                <QuoteFigures totals={v.facts.quote.totals} />
              </details>
            )}
            {!!quotes?.length && (
              <small>
                {v.facts.ended ? t("已终止", "Voided") : t("已关联", "Attached")} ·{" "}
                {quotes.map((q) => q.number + " v" + q.version).join(" / ")}
              </small>
            )}
          </div>
        )
      })}
      {list.earlier &&
        (show ? (
          older.data ? (
            <Timeline list={older.data} id={id} />
          ) : (
            <Load {...older} />
          )
        ) : (
          <button className="btn tiny" onClick={() => more(true)}>
            {t("较早的记录", "Earlier activity")}
          </button>
        ))}
    </>
  )
}

export function DealRecord({ id }: { id: string }) {
  const { t } = useLang(),
    { workspace, open } = useApp()
  const { data: item, ...state } = useQuery<Detail>("pipeline/" + id)
  const [dialog, select] = useState<Request>()
  if (!item) return <Load {...state} />
  const lead = leads.includes(workspace.role),
    seller = sales.includes(workspace.role),
    active = isOpen(item),
    editing = active && seller
  const bids = remaining(item)
  const mail = item.mail
  const action = (kind: Purpose) => () => select({ kind, item })
  const outcome = item.outcome
  function compose() {
    if (!item) return
    const mode = mail?.fields.mode || item.mode || "ocean"
    open({
      kind: "quotes",
      initial: {
        mode,
        quantity: mail ? "" : 1,
        equipment: mail
          ? ""
          : (
              {
                air: "LOOSE",
                ocean: "40HQ",
                road: "FTL",
                rail: "WAGON",
                river: "BULK",
                parcel: "PIECE",
                multimodal: "PALLET",
              } as Record<string, string>
            )[mode] || "",
        ...(mode === "air" ? { basis: "chargeable", increment: "0.5" } : {}),
        ready_on: item.target_on || "",
        ...mail?.fields,
        customer: item.customer,
        enquiry: mail?.id,
        enquiry_version: mail?.version,
        opportunity: item.id,
        opportunity_version: item.version,
      },
    })
  }
  return (
    <>
      <Heading
        back="/pipeline"
        title={
          <>
            {item.title}
            <Phase phase={item.phase} />
          </>
        }
        subtitle={
          <>
            {item.number} ·{" "}
            <Link className="link" to={"/customers/" + item.customer}>
              {item.customer_name}
            </Link>{" "}
            · {item.owner_name}
          </>
        }
        actions={
          <>
            {editing && (
              <button className="btn" onClick={action("loss")}>
                {t("记录流失", "Close lost")}
              </button>
            )}
            {lead && item.phase === "lost" && (
              <button className="btn primary" onClick={action("reopen")}>
                {t("重新跟进", "Reopen")}
              </button>
            )}
            {editing && (
              <button className="btn" onClick={action("follow")}>
                {t("记录跟进", "Log contact")}
              </button>
            )}
            {editing && item.phase === "lead" && (
              <button className="btn primary" onClick={action("qualify")}>
                {t("核实需求", "Qualify")}
              </button>
            )}
            {editing && lead && item.phase !== "lead" && item.mail?.state !== "new" && (
              <button className="btn" onClick={action("sign")}>
                {t("登记签约", "Record agreement")}
              </button>
            )}
            {editing && (
              <button className="btn primary" disabled={item.mail?.state === "new"} onClick={compose}>
                {t("新建报价", "New quote")}
              </button>
            )}
          </>
        }
      />
      <div className="stack sales-page">
        {item.mail?.state === "new" && (
          <Flag danger>
            {t("请先核对最新委托资料。", "Review the latest evidence first.")}{" "}
            <Link className="link" to={"/inbox/" + item.mail.id}>
              {item.mail.number} ↗
            </Link>
          </Flag>
        )}
        {active ? (
          <div className={"op-action" + (item.next_on < day() || !item.can_follow ? " late" : "")}>
            <CalendarCheck2 size={22} />
            <div>
              <small>
                {item.can_follow
                  ? t("下次跟进", "Follow up")
                  : t(
                      "原负责人无法跟进，请主管转派",
                      "Owner unavailable, manager reassignment required",
                    )}
              </small>
              <b>{item.next_step}</b>
            </div>
            <strong>{item.next_on}</strong>
          </div>
        ) : (
          <div className={"op-action" + (item.phase === "lost" ? " neutral" : "")}>
            <CheckCircle size={22} />
            <div>
              <small>
                {item.closed_at && timestamp(item.closed_at)} ·{" "}
                {outcome.reason
                  ? nameOf(t, losses, outcome.reason)
                  : outcome.kind === "contract"
                    ? t("协议签约", "Agreement signed")
                    : t("成交转单", "Converted")}
              </small>
              <b>{outcome.evidence}</b>
            </div>
            {outcome.id && (
              <Link className="btn" to={"/shipments/" + outcome.id}>
                {outcome.number} <ArrowRight size={15} />
              </Link>
            )}
            {outcome.contract && (
              <Link className="btn" to={"/work/quotas/" + outcome.contract.quota}>
                {outcome.contract.number} · v{outcome.contract.revision} <ArrowRight size={15} />
              </Link>
            )}
          </div>
        )}
        <div className="op-grid">
          <div className="stack">
            <Card
              title={t("需求与承诺", "Requirement and commitments")}
              actions={
                mail && (
                  <>
                    <Link className="link" to={"/inbox/" + mail.id}>
                      {mail.number} <ArrowRight size={14} />
                    </Link>
                    {seller && (
                      <Link className="link" to={"/rfqs/" + mail.id}>
                        {t("询价进度", "Enquiry progress")} →
                      </Link>
                    )}
                  </>
                )
              }
            >
              <div className="op-require">
                <small>
                  {[
                    item.source,
                    item.mode && nameOf(t, modes, item.mode),
                    item.target_on && t("预计出运", "Target") + " " + item.target_on,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
                <p>{item.requirement}</p>
                {item.commitment && (
                  <>
                    <small>{t("服务承诺与限制", "Commitments and exclusions")}</small>
                    <p>{item.commitment}</p>
                  </>
                )}
              </div>
            </Card>
            <Card
              title={
                <>
                  <HistoryIcon size={16} /> {t("跟进记录", "Activity")}
                </>
              }
            >
              <Timeline list={item} id={item.id} key={item.version} />
            </Card>
          </div>
          <Card
            title={t("备选报价", "Offers") + " · " + item.offers.length}
            actions={
              editing &&
              (mail ? (
                !bids.length && <Prepare input={{ source: mail.id }} />
              ) : (
                <button className="btn tiny" onClick={action("attach")}>
                  {t("关联已有报价", "Attach quote")}
                </button>
              ))
            }
          >
            {!item.offers.length ? (
              <small>
                {t(
                  "在客户确认一份有效报价后，系统会结束同一机会下的其他报价。",
                  "Accepting a valid offer will close its alternatives.",
                )}
              </small>
            ) : (
              <>
                {bids.length > 1 && (
                  <Flag>
                    {t(
                      "这些报价对应同一需求，只能成交一次。",
                      "These offers represent one requirement. Only one can win.",
                    )}
                  </Flag>
                )}
                {item.offers.map((q) => (
                  <Bid item={q} key={q.id} />
                ))}
              </>
            )}
          </Card>
        </div>
      </div>
      {dialog && <DealForm request={dialog} close={() => select(undefined)} />}
    </>
  )
}
