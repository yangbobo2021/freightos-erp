// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useLayoutEffect, useRef } from "react"
import { Link } from "react-router-dom"
import { ArrowRight, Check, ClipboardCheck, ChartNoAxesCombined, ReceiptText } from "lucide-react"
import { useLang, useApp } from "../api"
import { stages, timestamp, type T } from "../labels"
import { Card } from "../panels"
import { Flag, Spinner, useSubmit } from "../ui"
import { path, type Detail } from "./types"
import { Warnings } from "./source"
import { clock } from "./text"
import ProofRow, { canPick, Origin, Related, fields, changes } from "./proof-row"
import type { Actual, Receipts, Picked, Preview, Data, Saved, Editable } from "./proof-types"
import "./proofs.css"

type Proposal = Preview & { request: Data }
const blank: Picked = { selected: false, edits: {}, reason: "" }
function action(t: T, a: Actual) {
  if (a.remaining) return t("部分签收", "Partial receipt")
  return a.stage ? t(...stages[a.stage]) : t("交接完成", "Handover complete")
}

function Difference({ entry: e }: { entry: Actual }) {
  const { t } = useLang()
  const delta = Object.keys(e.edits) as Editable[]
  return (
    <article className="pod-impact">
      <div className="pod-heading">
        <b>{e.receipt}</b>
        <span>{action(t, e)}</span>
      </div>
      <Related order={e.order} />
      <div className="pod-sums">
        <div>
          <small>{t("此前已收", "Previous")}</small>
          <b>{e.before}</b>
        </div>
        <div>
          <small>{t("本次签收", "This receipt")}</small>
          <b>+{e.pieces}</b>
        </div>
        <ArrowRight size={16} aria-hidden />
        <div>
          <small>{t("累计实收", "Received")}</small>
          <b>{e.after}</b>
        </div>
        <div>
          <small>{t("仍待交接", "Remaining")}</small>
          <b>{e.remaining}</b>
        </div>
      </div>
      <p>
        {e.person} · {clock(e.at)}
      </p>
      {e.reading && (
        <small>{t("采用模型读数，已核对引用位置", "Model reading with located evidence")}</small>
      )}
      {!!delta.length && (
        <div className="pod-change">
          {delta.map((k) => (
            <div key={k}>
              {fields(t)[k]}　{e.original[k]} → <strong>{e.edits[k]}</strong>
            </div>
          ))}
          <p>{e.reason}</p>
        </div>
      )}
    </article>
  )
}

function Commit({ item, review, back }: { item: Detail; review: Proposal; back: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const [verified, verify] = useState(false)
  const [done, finish] = useState(false)
  const save = useSubmit(async (_, key) => {
    if (!verified || done) return
    await api(path(item.id) + "/confirm-pod", {
      key,
      version: item.version,
      data: { ...review.request, checked: verified, signature: review.signature },
    })
    finish(true)
    notice(t("签收已登记，已更新交接记录", "Receipts recorded. Handover updated."))
    refresh()
  })
  return (
    <Card title={t("核对签收影响", "Review handover changes")}>
      <div className="pod-review">
        <p>
          {t(
            "按签收时间先后登记。核对本次实收与单票节点，费用需另行确认。",
            "Receipts will be posted in time order. Check the quantities and stages. Billing is separate.",
          )}
        </p>
        {review.proposal.entries.map((e) => (
          <Difference entry={e} key={e.row} />
        ))}
        <div>
          <small>{t("核对依据", "Review evidence")}</small>
          <p>{review.request.evidence}</p>
        </div>
        {review.proposal.unreviewed ? (
          <Flag>
            {t(
              "还有未办完的回单或未读取的附件。登记后将保留待核对状态。",
              "Other records or unread attachments remain. This notice will stay open.",
            )}
          </Flag>
        ) : (
          <p>
            {review.proposal.more
              ? t("登记后继续核对来件。", "This notice will stay open.")
              : t("登记后将来件标为已办理。", "The notice will be marked as posted.")}
          </p>
        )}
        <form className="chg-stack" onSubmit={save.run}>
          <label className="check">
            <input
              type="checkbox"
              required
              checked={verified}
              disabled={save.busy || done}
              onChange={(e) => verify(e.target.checked)}
            />
            {t(
              "已对照原件核实每张凭单、件数、签收人和时间",
              "I verified each receipt, count, signer and time against the original.",
            )}
          </label>
          {save.error && <Flag danger>{save.error}</Flag>}
          <div className="pod-foot">
            <button type="button" className="btn" disabled={save.busy || done} onClick={back}>
              {t("返回修改", "Edit selection")}
            </button>
            <button type="submit" className="btn primary" disabled={!verified || save.busy || done}>
              {save.busy ? <Spinner /> : <Check size={16} aria-hidden />}
              {t("确认登记签收", "Confirm receipts")}
            </button>
          </div>
        </form>
      </div>
    </Card>
  )
}

function History({ items }: { items: Saved[] }) {
  const { t } = useLang()
  return (
    <Card title={t("已登记签收", "Recorded receipts") + " · " + items.length}>
      <div className="pod-review">
        {items.map((p) => (
          <div key={p.id} className="pod-stored">
            <Difference entry={p.decision} />
            <details className="pod-evidence">
              <summary>
                {p.actor} · {timestamp(p.recorded_at)} · {t("核对依据", "Evidence")}
              </summary>
              <p>{p.decision.evidence}</p>
              {p.engine && <small>{p.engine}</small>}
              <Origin marks={p.decision.marks} values={p.decision.original} />
            </details>
            <div className="pod-foot">
              <Link className="link" to={p.analysis}>
                <ChartNoAxesCombined size={15} aria-hidden />
                {t("承运履约", "Carrier performance")}
              </Link>
              {p.billing.map((b) => (
                <Link key={b.currency} className="link" to={b.path}>
                  <ReceiptText size={15} aria-hidden />
                  {t("核对待开应收", "Review unbilled AR")} · {b.currency}
                </Link>
              ))}
            </div>
          </div>
        ))}
      </div>
    </Card>
  )
}

function Selection({ item, info }: { item: Detail; info: Receipts }) {
  const { t } = useLang(),
    { api } = useApp()
  const [choices, pick] = useState<Record<string, Picked>>({})
  const [evidence, explain] = useState("")
  const [more, keep] = useState(false)
  const [review, show] = useState<Proposal>()
  const anchor = useRef<HTMLDivElement>(null)
  const changed = useRef(false)
  useLayoutEffect(() => {
    if (changed.current && anchor.current) {
      anchor.current.focus({ preventScroll: true })
      anchor.current.scrollIntoView({ block: "start" })
    }
    changed.current = true
  }, [review])
  const pending = info.rows.filter((r) => !r.recorded)
  const rows = pending.map((r) => {
    const picked = choices[r.key] || blank
    return { source: r, picked, row: picked.reading?.candidate || r }
  })
  const selected = rows.filter((r) => r.picked.selected)
  const available = rows.filter((r) => canPick(r.row))
  const valid = selected.every(
    ({ row, picked }) =>
      canPick(row) && (!Object.keys(changes(row, picked)).length || !!picked.reason.trim()),
  )
  const check = useSubmit(async (_, key) => {
    if (!valid || !selected.length || selected.length > info.limit || !evidence.trim()) return
    const request: Data = {
      more,
      evidence: evidence.trim(),
      items: selected.map(({ row: r, picked: p }) => {
        const edits = changes(r, p)
        return {
          row: r.key,
          order: r.match!.id,
          revision: r.match!.version,
          reading: p.reading?.id,
          edits,
          reason: Object.keys(edits).length ? p.reason.trim() : "",
        }
      }),
    }
    const answer = await api<Preview>(path(item.id) + "/check-pod", {
      data: request,
      key,
      version: item.version,
    })
    show({ ...answer, request })
  })
  function toggle() {
    const next = { ...choices }
    for (const [i, { source, picked }] of available.entries())
      next[source.key] = { ...picked, selected: !selected.length && i < info.limit }
    pick(next)
  }
  return (
    <div ref={anchor} className="chg-anchor" tabIndex={-1}>
      {review ? (
        <Commit item={item} review={review} back={() => show(undefined)} />
      ) : (
        <Card
          title={
            <>
              {t("核对签收回单", "Verify delivery receipts")} · {pending.length}
            </>
          }
          actions={
            available.length > 1 && (
              <button className="plain link" type="button" onClick={toggle} disabled={check.busy}>
                {selected.length
                  ? t("清空选择", "Clear selection")
                  : available.length > info.limit
                    ? t("选前 25 份", "Select first 25")
                    : t("选择可登记项", "Select eligible")}
              </button>
            )
          }
        >
          <div className="pod-review" inert={check.busy} aria-busy={check.busy}>
            <Warnings flags={info.flags} />
            {!rows.length ? (
              <Flag>
                {info.posted.length
                  ? t(
                      "已识别的回单都已登记。请核实未读内容，核对完毕后可在“处理来件”中结束。",
                      "All identified receipts have been recorded. Check unread material, then finish under Manage notice.",
                    )
                  : t(
                      "未找到可核对的签收凭单。请检查附件，或在承运委托中根据原件单独登记。",
                      "No receipt was identified. Check the attachments or record the original on the carrier order.",
                    )}
              </Flag>
            ) : (
              <>
                <p>
                  {t(
                    "逐份勾选已核实的委托。预览时会按签收时间排序。",
                    "Select the verified orders. The preview puts receipts in time order.",
                  )}
                </p>
                {rows.map(({ source: r, picked: p }) => (
                  <ProofRow
                    key={r.key}
                    source={r}
                    picked={p}
                    item={item}
                    allowRead={info.enabled}
                    full={selected.length >= info.limit}
                    update={(v) => pick((old) => ({ ...old, [r.key]: v }))}
                  />
                ))}
                {!!available.length && (
                  <form className="chg-stack pod-submit" onSubmit={check.run}>
                    <label>
                      {t("核对依据", "Review evidence")}
                      <textarea
                        rows={2}
                        required
                        maxLength={300}
                        value={evidence}
                        onChange={(e) => explain(e.target.value)}
                        placeholder={t(
                          "例如：对照承运人盖章回单和派送清单",
                          "For example, checked signed copies against the delivery list",
                        )}
                      />
                    </label>
                    <label className="check">
                      <input type="checkbox" checked={more} onChange={(e) => keep(e.target.checked)} />
                      {t("登记后保留来件，继续跟进", "Keep this notice open for follow-up")}
                    </label>
                    {!valid && (
                      <Flag>{t("请为每项更正填写依据。", "Give a reason for every correction.")}</Flag>
                    )}
                    {check.error && <Flag danger>{check.error}</Flag>}
                    <div className="pod-foot">
                      <span aria-live="polite">
                        {t("已选", "Selected")} {selected.length} /{" "}
                        {Math.min(available.length, info.limit)}
                      </span>
                      <button
                        type="submit"
                        className="btn primary"
                        disabled={!valid || check.busy || !evidence.trim() || !selected.length}
                      >
                        {check.busy ? <Spinner /> : <ClipboardCheck size={16} aria-hidden />}
                        {t("预览签收影响", "Preview handovers")}
                      </button>
                    </div>
                  </form>
                )}
              </>
            )}
          </div>
        </Card>
      )}
    </div>
  )
}

export default function Proofs({ item, info }: { item: Detail; info: Receipts }) {
  const { t } = useLang()
  return (
    <>
      {item.state === "open" && <Selection item={item} info={info} />}
      {info.posted.length > 0 && <History items={info.posted} />}
      {item.state !== "open" && info.rows.some((r) => !r.recorded) && (
        <Flag>
          {t(
            "仍有原文记录未在本来件登记。可从“处理来件”重新核对。",
            "Some source records were not posted from this notice. Reopen it under Manage notice to review them.",
          )}
        </Flag>
      )}
    </>
  )
}
