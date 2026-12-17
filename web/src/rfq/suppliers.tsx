// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useRef, useState } from "react"
import { Link, useLocation } from "react-router-dom"
import { Clock3, FileUp, Plus, Sparkles, Truck } from "lucide-react"
import { useApp, useLang } from "../api"
import { money, states, timestamp } from "../labels"
import { bases, nameOf } from "../movement"
import { Card, Copy } from "../panels"
import { channels } from "../sales/communication"
import { DownloadButton } from "../ui"
import { statuses, type Bid, type Dossier, type Show } from "./data"

export function Letter({
  draft,
  supplier = false,
}: {
  draft: Partial<Record<"en" | "zh", string>>
  supplier?: boolean
}) {
  const { lang, t } = useLang()
  const [active, set] = useState(lang)
  const text = draft[active]
  if (!text) return null
  return (
    <details className="rq-letter">
      <summary>
        {supplier
          ? t("供应商询价草稿", "Request draft for suppliers")
          : t("补件追问草稿", "Clarification draft")}
      </summary>
      <textarea key={text} rows={5} readOnly value={text} aria-label={t("草稿内容", "Draft text")} />
      <div className="actions">
        <Copy value={text} label={t("复制草稿", "Copy draft")} />
        <button className="link plain" onClick={() => set(active === "zh" ? "en" : "zh")}>
          {active === "zh" ? "English" : "中文"}
        </button>
      </div>
      <small>
        {supplier
          ? t(
              "已略去客户、联系人和品名。请复核敏感信息并补充必要的品名与特殊要求。",
              "Client, contacts and free-text goods omitted. Check for sensitive details and add necessary handling constraints.",
            )
          : t("请先核实已有资料再联系客户。", "Check the evidence before contacting the customer.")}
      </small>
    </details>
  )
}

function Option({ bid: b, row: r, show }: { bid: Bid; row: Dossier; show: Show }) {
  const { t } = useLang()
  const { hash, key } = useLocation()
  const selected = hash === "#bid-" + b.id
  const proof = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    if (!selected || !proof.current) return
    proof.current.open = true
    proof.current.closest("article")?.scrollIntoView({ block: "start" })
  }, [selected, key])
  const v = b.terms
  const price = !!v.currency
  const pending = b.status === "pending" && b.block === "pending"
  const eligible = !b.used.some((x) => x.state !== "void") && r.active
  const late = pending && Date.parse(b.due_at) < Date.parse(r.as_of)
  return (
    <article className="rq-bid" id={"bid-" + b.id} aria-current={selected || undefined}>
      <div className="rq-bid-title">
        <div>
          <b>{b.supplier}</b>
          <small>
            {b.number} · {b.service} · v{b.edition + 1}
          </small>
        </div>
        <div className="actions">
          {b.tags.map((k) => (
            <span className="rq-stage s-price" key={k}>
              {nameOf(t, statuses, k)}
            </span>
          ))}
          <span className={"rq-stage " + (!b.block ? "s-won" : pending && !late ? "" : "s-expired")}>
            {nameOf(t, statuses, b.block || b.status)}
          </span>
        </div>
      </div>
      {price ? (
        <div className="rq-three rq-bid-cost">
          <div>
            <small>{t("复算成本", "Calculated cost")}</small>
            <b>
              {v.currency} {money(v.total!, v.currency)}
            </b>
            <small>{v.carrier}</small>
          </div>
          <div>
            <small>{t("预计到达", "Est. arrival")}</small>
            <b>{b.arrival || "—"}</b>
            <small>
              {v.transit_days} {t("个自然日", "calendar days")}
            </small>
          </div>
          <div>
            <small>{t("有效至", "Valid through")}</small>
            <b>{v.valid_until}</b>
            <small>
              {v.units} · {nameOf(t, bases, v.rate_basis || "")}
            </small>
          </div>
        </div>
      ) : pending ? (
        <div className={"rq-inline " + (late ? "rq-risk" : "")}>
          <Clock3 size={14} />
          {late ? t("回价已超时", "Reply overdue") : t("回价截止", "Reply due")} · {timestamp(b.due_at)}
        </div>
      ) : null}
      <details ref={proof}>
        <summary>
          {t("计费条件与沟通凭据", "Pricing and contact evidence")} · {b.documents.length}{" "}
          {t("份原件", "files")}
        </summary>
        <div className="rq-bid-proof">
          {price && (
            <>
              <p>
                {nameOf(t, bases, v.rate_basis!)} · {v.currency} {v.buy} × {v.units} ·{" "}
                {t("最低收费", "Minimum")} {v.minimum_buy} · {t("运费", "Freight")} {v.base}
              </p>
              <small>
                {t("进位", "Increment")} {v.increment}
                {v.rate_basis === "chargeable" && " · " + t("体积系数", "Divisor") + " " + v.divisor}
              </small>
              {v.extras?.map((x, i) => (
                <p key={i}>
                  {x.item} · {x.buy}{" "}
                  {x.basis === "freight" ? t("% 运费", "% of freight") : nameOf(t, bases, x.basis)}
                </p>
              ))}
              {v.conditions && <p>{v.conditions}</p>}
            </>
          )}
          <small>
            {timestamp(b.asked)} · {nameOf(t, channels, b.channel)} · {t("询价", "Requested")}
          </small>
          <p>{b.request_proof}</p>
          {b.responded_at && (
            <>
              <small>
                {timestamp(b.responded_at)} · {t("回价", "Reply")}
              </small>
              <p>{b.response_proof}</p>
            </>
          )}
          {b.withdrawn && (
            <p>
              {t("撤回依据", "Withdrawal evidence")} · {b.withdrawn}
            </p>
          )}
          {b.documents.map((d) => (
            <div key={d.id}>
              <DownloadButton
                path={"rfqs/" + r.id + "/file?id=" + d.id}
                name={d.filename}
                label={d.filename}
              />
              <small>SHA-256 · {d.checksum}</small>
            </div>
          ))}
          {r.active && (
            <div className="actions">
              <button className="btn tiny" onClick={() => show({ action: "attach", bid: b })}>
                <FileUp size={14} />
                {t("上传回价原件", "Attach evidence")}
              </button>
              {eligible && ["pending", "priced"].includes(b.status) && (
                <button className="link plain" onClick={() => show({ action: "withdraw", bid: b })}>
                  {t("撤回供应商方案", "Withdraw option")}
                </button>
              )}
            </div>
          )}
        </div>
      </details>
      <div className="actions">
        {b.used.map((x) => (
          <Link key={x.id} to={"/quotes/" + x.id} className="link">
            {x.number} · {nameOf(t, states, x.state)} →
          </Link>
        ))}
        {pending && (
          <button className="btn" onClick={() => show({ action: "bid", bid: b })}>
            {t("登记回价", "Record supplier reply")}
          </button>
        )}
        {!b.block && eligible && (
          <button className="btn primary" onClick={() => show({ action: "select", bid: b })}>
            {t("用回价起草报价", "Quote from bid")}
          </button>
        )}
      </div>
    </article>
  )
}

export function Suppliers({ row: r, show }: { row: Dossier; show: Show }) {
  const { t } = useLang(),
    { ask } = useApp()
  const bids = r.bids || []
  const ready = !!r.entry_blocks && !r.entry_blocks.supplier
  return (
    <div id="suppliers" tabIndex={-1}>
      <Card
        title={
          <>
            <Truck size={17} />
            {t("采购询价与比选", "Supplier requests & bids")} · {bids.length}
          </>
        }
        actions={
          ready && (
            <button className="btn tiny" onClick={() => show({ action: "source" })}>
              <Plus size={14} />
              {t("登记供应商询价", "Log supplier request")}
            </button>
          )
        }
      >
        {!ready && r.active && (
          <p className="hint">
            {t(
              "请先核对有效客户、路线、品名、货类、装载单元及数量。",
              "First verify an active customer, route, cargo, packaging and quantity.",
            )}
          </p>
        )}
        {ready && r.supplier_draft && <Letter draft={r.supplier_draft} supplier />}
        {bids.length > 0 && (
          <>
            <div className="rq-comparison">
              <small>
                {t(
                  "同服务、同币种内比较。成本含采购附加费，预计到达按较晚的今天或备货日起算。",
                  "Ranked by service and currency. Cost includes surcharges. Arrival starts from today or the cargo ready date, whichever is later.",
                )}
              </small>
              <button
                className="btn tiny ai"
                onClick={() =>
                  ask({
                    question: t("比选这份询价的供应商回价", "Compare supplier bids for this enquiry"),
                  })
                }
              >
                <Sparkles size={14} />
                {t("辅助比选", "Compare bids")}
              </button>
            </div>
            {bids.map((b) => (
              <Option key={b.id} bid={b} row={r} show={show} />
            ))}
          </>
        )}
        {bids.length === 0 && (
          <small>
            {t(
              "没有已登记的供应商请求。也可以选用有效协议价或直接准备报价。",
              "No supplier requests recorded. Existing tariffs and manual quoting are also available.",
            )}
          </small>
        )}
      </Card>
    </div>
  )
}
