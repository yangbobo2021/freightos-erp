// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLayoutEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Check, ChevronRight, ClipboardCheck, LoaderCircle } from "lucide-react"
import { ApiError, useApp, useLang } from "../api"
import { leads, money, roles, timestamp } from "../labels"
import { nameOf } from "../movement"
import { Flag, FormFooter, Modal, useSubmit } from "../ui"
import { DeltaRows, term } from "../companion/facts"
import type { Proposal } from "../companion/types"
import { losses } from "../sales/data"
import { channels } from "../sales/communication"
import { dateInput, Options } from "./common"
import { actions, events, type Dossier, type Selection } from "./data"
import { RequestPrice, SupplierReply, UseOffer } from "./purchaseForm"

function Owner({ row, claim, reopen }: { row: Dossier; claim?: boolean; reopen: boolean }) {
  const { t } = useLang(),
    { workspace } = useApp()
  const assigned = row.owner === row.me
  const choices = (row.staff || []).filter(
    (m) =>
      (reopen || m.id !== row.owner) &&
      (claim ? m.id === row.me : assigned || leads.includes(workspace.role) || m.id === row.me),
  )
  const [owner, assign] = useState(
    claim ? row.me : reopen && choices.some((x) => x.id === row.owner) ? row.owner : choices[0]?.id,
  )
  const m = choices.find((x) => x.id === owner)
  return (
    <div className="full rq-assign">
      <label>
        {claim || reopen ? t("新负责人", "New owner") : t("拟接手人", "Proposed handler")}
        <select
          required
          name="owner"
          value={owner || ""}
          onChange={(e) => assign(Number(e.target.value))}
        >
          {!choices.length && <option value="">{t("没有可选负责人", "No eligible owner")}</option>}
          {choices.map((x) => (
            <option key={x.id} value={x.id}>
              {x.name} · {t(...roles[x.role])} · {t("在办", "Open")} {x.load}
            </option>
          ))}
        </select>
      </label>
      {m && (
        <p className="hint">
          {t("该客户在办", "Open for this customer")} {m.same} · {t("合计在办", "Total open")} {m.load}
          {!claim &&
            choices.length > 1 &&
            t(
              "。优先列出正跟进同一客户的同事，再按在办量排序。",
              " · Active contacts for this client first, then by workload.",
            )}
        </p>
      )}
      {!reopen && owner !== row.me && (
        <p className="hint">
          {t(
            "确认后发起交接。对方接手前仍由当前负责人推进。",
            "This sends a handover request. The current owner stays responsible until acceptance.",
          )}
        </p>
      )}
      {row.opportunity && (
        <small>
          {t("接手时同步关联销售机会的经办人。", "The linked opportunity updates on acceptance.")}
        </small>
      )}
    </div>
  )
}

function Follow({ row, initial }: { row: Dossier; initial?: string }) {
  const { t } = useLang()
  const [kind, set] = useState(initial || "response")
  return (
    <>
      <label className="full">
        {t("跟进类型", "Contact type")}
        <select name="kind" value={kind} onChange={(e) => set(e.target.value)}>
          {["response", "clarify", "follow", "note"].map((k) => (
            <option key={k} value={k}>
              {nameOf(t, events, k)}
            </option>
          ))}
        </select>
      </label>
      {kind !== "note" ? (
        <>
          <label>
            {t("已联系渠道", "Contact channel")}
            <select name="channel">
              <Options words={channels} />
            </select>
          </label>
          <label>
            {t("收件人或联系人", "Recipient or contact")}
            <input name="recipient" required maxLength={180} defaultValue={row.sender} />
          </label>
          <label className="full">
            {t("实际沟通时间", "When contacted")}
            <input type="datetime-local" name="happened_at" step="1" />
            <small>
              {t(
                "留空按本次确认时间登记。仅记录已发生的对客沟通。",
                "Leave blank for confirmation time. Log completed customer contact only.",
              )}
            </small>
          </label>
        </>
      ) : (
        <p className="full hint">
          {t("内部备注不计入首响。", "Internal notes do not count as a response.")}
        </p>
      )}
      {!row.owner && !row.opportunity && (
        <p className="full hint">
          {t("本次登记将同时由你认领该询价。", "Logging this will assign this enquiry to you.")}
        </p>
      )}
    </>
  )
}

function payload(form: FormData, selection: Selection, row: Dossier) {
  const get = (k: string) => String(form.get(k) || "").trim()
  const fields = Object.fromEntries(
    [...form.entries()].filter(([k, v]) => !!v && !k.startsWith("extra_") && k !== "party_version"),
  )
  const args: Record<string, unknown> = { ...fields, basis: row.basis }
  if (selection.bid) args.bid = selection.bid.id
  if (get("party")) args.party = { id: Number(get("party")), version: Number(get("party_version")) }
  if (get("owner")) args.owner = Number(get("owner"))
  if (selection.action === "loss") args.alternatives = row.alternatives
  if (selection.action === "bid") {
    const extras = form.getAll("extra_item").map((item, i) => ({
      item,
      basis: form.getAll("extra_basis")[i],
      buy: form.getAll("extra_buy")[i],
    }))
    const { status, evidence, bid, basis, ...terms } = args
    return {
      bid,
      basis,
      status,
      evidence,
      ...(status === "priced" ? { terms: { ...terms, extras } } : {}),
    }
  }
  return args
}

function Impact({ plan }: { plan: Proposal }) {
  const { t } = useLang()
  const ref = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => {
    ref.current?.focus({ preventScroll: true })
    ref.current?.closest("dialog")?.scrollTo({ top: 0 })
  }, [])
  return (
    <section className="rq-impact" aria-label={t("办理预览", "Action preview")}>
      <h3 ref={ref} tabIndex={-1}>
        <ClipboardCheck size={17} />
        {t("核对本次影响", "Review impact")}
      </h3>
      {[...plan.impact]
        .sort(
          (a, b) =>
            Number(!!b.statement || b.resource === "supplierbid") -
              Number(!!a.statement || a.resource === "supplierbid") ||
            Number(a.kind === "rfq-events") - Number(b.kind === "rfq-events"),
        )
        .map(({ kind, resource, statement, number, changes, effect }, index) => {
          const updated = Object.fromEntries(
            Object.entries(changes).filter(
              ([key]) =>
                ![
                  "rule",
                  "cargo",
                  "details",
                  "procurement",
                  "terms",
                  "fields",
                  "version",
                  "raw",
                  "original",
                  "references",
                  "owner_version",
                  "sender",
                  "body",
                  "source_hash",
                ].includes(key),
            ),
          )
          const price = changes.terms?.[1] as
            | {
                currency?: string
                total?: string
                units?: string
                buy?: string
                base?: string
                minimum_buy?: string
                rate_basis?: string
                divisor?: number
                increment?: string
              }
            | undefined
          if (!Object.keys(updated).length && !price && !statement) return null
          return (
            <div key={index}>
              <b>
                {effect === "create"
                  ? t("新增", "Create")
                  : effect === "update"
                    ? t("更新", "Update")
                    : t("移除", "Remove")}{" "}
                · {t(...term(kind))} {number || ""}
              </b>
              {resource === "supplierbid" && price?.total && (
                <p>
                  {t("复算成本", "Recalculated cost")} ·{" "}
                  <strong>
                    {price.currency} {money(price.total, price.currency)}
                  </strong>{" "}
                  · {t("计费量", "Billable quantity")} {price.units} × {price.buy} ·{" "}
                  {t("基础运费", "Base freight")} {price.base}
                  {price.rate_basis === "chargeable" && (
                    <small>
                      {t(
                        "按毛重与体积重的较大值进位",
                        "Round up the greater of gross and volumetric weight",
                      )}{" "}
                      · {t("体积系数", "Divisor")} {price.divisor} · {t("进位", "Increment")}{" "}
                      {price.increment} kg
                    </small>
                  )}
                </p>
              )}
              {statement?.totals &&
                Object.entries(statement.totals).map(([code, values]) => (
                  <dl className="rq-three" key={code}>
                    {["buy", "sell", "margin"].map((k, i) => (
                      <div key={k}>
                        <dt>
                          {
                            [
                              t("采购成本", "Cost"),
                              t("对客总价", "Sell"),
                              t("预计毛利", "Gross profit"),
                            ][i]
                          }
                        </dt>
                        <dd className={Number(values[k]) < 0 ? "rq-risk" : ""}>
                          {code} {money(values[k], code)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ))}
              {Object.keys(updated).length > 0 && (
                <details open={resource === "rfqfile" || resource === "supplierbid" || !!number}>
                  <summary>{t("前后值", "Changes")}</summary>
                  <DeltaRows items={updated} kind={kind} statement={statement} />
                </details>
              )}
            </div>
          )
        })}
      <small>
        {t("确认有效至", "Confirm by")} {timestamp(plan.expires_at)} ·{" "}
        {t(
          "正式办理前将重查权限、版本和关联方案。",
          "Access, versions and related offers are rechecked on confirmation.",
        )}
      </small>
    </section>
  )
}

type Result = { result?: { quote?: number } }
export function CommandDialog({
  row,
  selection: s,
  close,
}: {
  row: Dossier
  selection: Selection
  close: () => void
}) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp(),
    navigate = useNavigate()
  const [plan, set] = useState<Proposal>()
  const [expanded, expand] = useState(false)
  const { action, bid } = s
  const title = s.claim ? t("认领询价", "Claim enquiry") : nameOf(t, actions, action)
  const external = action === "contact" || action === "source"
  const danger = action === "loss" || action === "withdraw"
  function done(reply?: Result) {
    refresh()
    close()
    notice(t("已记录", "Recorded") + " · " + row.number)
    if (reply?.result?.quote) navigate("/quotes/" + reply.result.quote)
  }
  const preview = useSubmit(async (form, key) => {
    if (action === "attach" && bid) {
      form.set("bid", String(bid.id))
      form.set("basis", row.basis || "")
      await api("rfqs/" + row.id + "/attach", { key, data: form, version: row.version })
      done()
      return
    }
    const args = payload(form, s, row)
    const proposal = await api<Proposal>("actions/preview", {
      key,
      data: {
        channel: "human",
        action: "rfqs." + action,
        target: row.id,
        version: row.version,
        arguments: args,
        purpose: form.get("evidence"),
      },
    })
    expand(false)
    set(proposal)
  })
  const [stale, markStale] = useState(false)
  const confirm = useSubmit(async (_, key) => {
    if (!plan || stale) return
    const reply = await api<Result>("actions/" + plan.uid, {
      key,
      data: { confirm: true, fingerprint: plan.fingerprint },
    }).catch((error) => {
      if (error instanceof ApiError && error.status === 409) markStale(true)
      throw error
    })
    done(reply)
  })
  const [cancelling, cancel] = useState(false)
  const [problem, note] = useState("")
  const busy = cancelling || preview.busy || confirm.busy
  async function back(exit = false) {
    if (busy) return
    if (plan) {
      cancel(true)
      try {
        await api("actions/" + plan.uid, {
          data: { cancel: true, reason: t("经办人取消当前预览", "Operator cancelled preview") },
        })
      } catch (err) {
        if (!exit) {
          note((err as Error).message)
          return
        }
      } finally {
        cancel(false)
      }
      set(undefined)
      note("")
    }
    if (exit) {
      if (stale) refresh()
      close()
    }
  }
  return (
    <Modal size="large" title={title + " · " + row.number} close={() => void back(true)} locked={busy}>
      <form onSubmit={preview.run} className="rq-form">
        <div className="modal-body stack">
          <div>
            <strong>{row.customer_name || row.subject}</strong>
            <small>
              {row.origin || "—"} → {row.destination || "—"} · {row.zone}
              {bid && " · " + bid.number + " · " + bid.supplier}
            </small>
          </div>
          {plan && (
            <button
              type="button"
              className="plain link"
              aria-expanded={expanded}
              onClick={() => expand(!expanded)}
            >
              {expanded
                ? t("收起已填内容", "Hide submitted values")
                : t("复核已填内容", "Review submitted values")}
            </button>
          )}
          <fieldset
            style={plan && !expanded ? { display: "none" } : undefined}
            disabled={busy || !!plan}
            className="form-grid"
          >
            {["assign", "reopen"].includes(action) && (
              <Owner row={row} claim={s.claim} reopen={action === "reopen"} />
            )}
            {action === "contact" && <Follow row={row} initial={s.kind} />}
            {action === "promise" && (
              <>
                <p className="full">
                  {t("原目标", "Original target")} {row.initial_due ? timestamp(row.initial_due) : "—"} ·{" "}
                  {t("当前承诺", "Current target")} {row.price_due ? timestamp(row.price_due) : "—"}
                </p>
                <label className="full">
                  {t("新报价时限", "New quote deadline")}
                  <input name="price_due" type="datetime-local" required />
                  <small>
                    {t(
                      "延长现有时限需要主管权限，最初目标将保留。",
                      "Extensions require manager access. The original target stays on file.",
                    )}
                  </small>
                </label>
              </>
            )}
            {action === "loss" && (
              <>
                <label className="full">
                  {t("流失原因", "Loss reason")}
                  <select required name="reason">
                    <option value="">{t("请选择已核实原因", "Select a verified reason")}</option>
                    <Options words={losses} />
                  </select>
                </label>
                <Flag danger>
                  {t(
                    "将结束本次跟进，作废下列未成交报价。",
                    "Ends follow-up and voids the following open offers.",
                  )}{" "}
                  {row.offers
                    ?.filter((o) => row.alternatives?.some((v) => o.id === v.id))
                    .map((o) => o.number)
                    .join(" · ") || t("无在办报价", "No open offers")}
                </Flag>
              </>
            )}
            {action === "reopen" && (
              <Flag>
                {t(
                  "保留原流失记录，旧报价不会恢复。",
                  "Loss history is retained. Previous offers stay void.",
                )}
              </Flag>
            )}
            {["contact", "reopen"].includes(action) && (
              <>
                <label>
                  {t("下一步", "Next step")}
                  <input name="next_step" maxLength={240} required />
                </label>
                <label>
                  {t("下次跟进时间", "Next follow-up")}
                  <input
                    name="next_at"
                    type="datetime-local"
                    required
                    defaultValue={dateInput(row.as_of, 60)}
                  />
                </label>
              </>
            )}
            {action === "source" && <RequestPrice row={row} />}
            {action === "bid" && <SupplierReply row={row} />}
            {action === "select" && bid && <UseOffer row={row} bid={bid} />}
            {action === "attach" && (
              <label className="full">
                {t("原始文件", "Original file")}
                <input type="file" name="file" required />
              </label>
            )}
            {action === "withdraw" && (
              <Flag danger>
                {t("撤回后此回价不能再用于报价。", "Withdrawn bids cannot be used for further quotes.")}
              </Flag>
            )}
            <label className="full">
              {external
                ? t("沟通内容与依据", "Contact summary and evidence")
                : t("办理依据", "Evidence")}
              <textarea
                required
                rows={2}
                maxLength={600}
                name="evidence"
                defaultValue={s.claim ? t("本人接手并跟进此询价", "Taking ownership for follow-up") : ""}
              />
            </label>
            {external && (
              <small className="full">
                {t("此操作不会向外部发送消息。", "This action sends no external message.")}
              </small>
            )}
          </fieldset>
        </div>
        {!plan && (
          <FormFooter
            close={close}
            error={preview.error}
            busy={busy}
            submit={action === "attach" ? t("确认上传", "Attach file") : t("预览影响", "Preview impact")}
            danger={danger}
          />
        )}
      </form>
      {plan && (
        <form onSubmit={confirm.run} className="rq-form" key={plan.uid}>
          <div className="modal-body">
            <Impact plan={plan} />
          </div>
          <footer className="form-footer">
            {(problem || confirm.error) && <Flag danger>{problem || confirm.error}</Flag>}
            <div className="actions">
              {stale ? (
                <button
                  type="button"
                  disabled={busy}
                  className="btn primary"
                  onClick={() => void back(true)}
                >
                  {t("关闭并刷新询价", "Close and refresh enquiry")}
                </button>
              ) : (
                <>
                  <button type="button" disabled={busy} className="btn" onClick={() => void back()}>
                    {t("返回修改", "Revise")}
                  </button>
                  <button
                    disabled={busy}
                    type="submit"
                    className={"btn " + (danger ? "destructive" : "primary")}
                  >
                    {busy ? <LoaderCircle size={16} className="spin" /> : <Check size={16} />}
                    {t("确认执行", "Confirm action")}
                    <ChevronRight size={14} />
                  </button>
                </>
              )}
            </div>
          </footer>
        </form>
      )}
    </Modal>
  )
}
