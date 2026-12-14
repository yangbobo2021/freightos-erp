// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"
import { ChevronRight, FileText, History, PenLine, RefreshCw } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { timestamp } from "../labels"
import { Heading, Load, Modal, Pager, Spinner, useSubmit } from "../ui"
import { Card } from "../panels"
import { PrintCopies } from "../work/print"
import type { Copy, Phrase } from "../work/types"
import { changes, side, statusLabels, type Page, type Saved, type Scope, type Version } from "./data"
import { Editor } from "./edit"
import { Comparison } from "./result"
import { Fees, References } from "./sources"
import "../work/work.css"
import "./screen.css"

function title(r: Saved, s: Scope): Copy {
  const status = statusLabels[r.status],
    label = side(s)
  const name = (i: 0 | 1) => r.paper.title[i] + " · " + label[i]
  const footer = (i: 0 | 1) =>
    r.number + " · v" + r.edition + " · " + status[i] + " · " + r.paper.footer[i]
  const marker: Phrase = [status[0] + " · " + r.number, status[1] + " · " + r.number]
  return {
    ...r.paper,
    title: [name(0), name(1)],
    code: r.paper.code + " · v" + r.edition,
    sections: [
      {
        title: marker,
        facts: [
          [["核对时间", "Checked at"], r.created],
          [
            ["单据性质", "Document"],
            ["内部费用核对件", "Internal charge review"],
          ],
          [["摘要", "Digest"], r.digest.slice(0, 16)],
        ],
      },
      ...r.paper.sections,
    ],
    footer: [footer(0), footer(1)],
  }
}

function Withdraw({
  row,
  scope,
  endpoint,
  close,
  done,
}: {
  row: Saved
  scope: string
  endpoint: string
  close: () => void
  done: () => void
}) {
  const { api } = useApp(),
    { t } = useLang()
  const action = useSubmit(async (form, key) => {
    await api(endpoint + "/" + row.id + "/withdraw", {
      key,
      version: row.version,
      data: { scope, reason: form.get("reason") },
    })
    done()
  })
  return (
    <Modal title={t("撤回核对件", "Withdraw review")} close={close} locked={action.busy}>
      <form className="ac-withdraw stack" onSubmit={action.run}>
        <p>
          {row.number} · v{row.edition} ·{" "}
          {t(
            "保留原核对内容。历史版本不会自动恢复。",
            "The original review is retained. Earlier versions remain superseded.",
          )}
        </p>
        <label>
          {t("撤回原因", "Reason for withdrawal")}
          <textarea required maxLength={300} name="reason" />
        </label>
        {action.error && (
          <p role="alert" className="negative">
            {action.error}
          </p>
        )}
        <div className="actions">
          <button type="button" className="btn" disabled={action.busy} onClick={close}>
            {t("取消", "Cancel")}
          </button>
          <button className="btn destructive" disabled={action.busy}>
            {action.busy ? <Spinner /> : t("确认撤回", "Confirm withdrawal")}
          </button>
        </div>
      </form>
    </Modal>
  )
}

function Versions({ endpoint, desk: p, url }: { endpoint: string; desk: Page; url: string }) {
  const [page, go] = useState(1)
  const { t } = useLang()
  const { data, error, retry } = useQuery<Page>(
    page > 1 ? endpoint + "?scope=" + p.scope.key + "&page=" + page : null,
  )
  const current = page === 1 ? p : data
  if (!current) return <Load retry={retry} error={error} />
  return (
    <Card title={t("核对历史", "Review history")} flush actions={<History size={16} />}>
      {current.history.map((h) => (
        <Link
          key={h.id}
          to={url + "/" + h.id}
          aria-current={h.id === p.record?.id ? "page" : undefined}
          className="ac-version"
        >
          <b>
            {h.number} · v{h.edition}
          </b>
          <span>{h.actor}</span>
          <span>{timestamp(h.created)}</span>
          {h.withdrawn && <strong>{t("已撤回", "Withdrawn")}</strong>}
          <ChevronRight size={14} />
        </Link>
      ))}
      {current.total > 20 && <Pager total={current.total} page={current.page} limit={20} onPage={go} />}
    </Card>
  )
}

export default function WaybillCharges() {
  const { id, scope = "master", record } = useParams()
  const { api, notice } = useApp(),
    { t } = useLang()
  const go = useNavigate()
  const endpoint = "air-charges/" + id
  const url = "/" + endpoint + "/" + scope
  const {
    data: p,
    error,
    retry,
    loading,
  } = useQuery<Page>(
    endpoint +
      "?scope=" +
      encodeURIComponent(scope) +
      (record ? "&record=" + encodeURIComponent(record) : ""),
  )
  const [edit, change] = useState(false)
  const [printing, print] = useState<Saved>()
  const [previewing, wait] = useState(false)
  const [withdraw, show] = useState(false)
  if (!p) return <Load retry={retry} error={error} />
  const row = p.record
  const selected = row?.id === p.latest?.id
  const editing = p.editable && (!row || (edit && selected))
  const basis = p.basis
  async function open(r: Saved) {
    wait(true)
    try {
      const latest = await api<Page>(endpoint + "?scope=" + scope + "&record=" + r.id)
      if (latest.record) print(latest.record)
    } catch (e) {
      notice((e as Error).message, true)
    } finally {
      wait(false)
    }
  }
  function saved(v: Version) {
    notice(t("核对件已保存", "Review saved") + " · " + v.number)
    change(false)
    go(url + "/" + v.id)
    window.scrollTo(0, 0)
  }
  return (
    <div className="stack ac-desk" aria-busy={loading} inert={loading}>
      <div className="noprint">
        <Heading
          back={"/work/air-files/" + id}
          title={t("运单费用核对", "Waybill charges")}
          subtitle={p.file + " · MAWB " + p.mawb}
          actions={
            printing ? (
              <button
                className="btn"
                onClick={() => {
                  print(undefined)
                  retry()
                }}
              >
                {t("返回核对", "Back to review")}
              </button>
            ) : (
              <>
                {!editing && row && (
                  <button className="btn" disabled={previewing} onClick={() => open(row)}>
                    {previewing ? <Spinner /> : <FileText size={15} />}
                    {t("预览核对件", "View copy")}
                  </button>
                )}
                {!editing && p.editable && selected && (
                  <button className="btn primary" onClick={() => change(true)}>
                    <PenLine size={15} />
                    {t("重新核对", "Review again")}
                  </button>
                )}
                {!editing && !selected && p.latest && (
                  <Link to={url} className="btn primary">
                    {t("查看最新版本", "View latest")}
                  </Link>
                )}
                <button className="icon" aria-label={t("刷新", "Refresh")} onClick={retry}>
                  <RefreshCw size={16} />
                </button>
              </>
            )
          }
        />
      </div>
      {printing ? (
        <PrintCopies docs={[title(printing, p.scope)]} />
      ) : (
        <>
          <div className="ac-scope card noprint">
            <label>
              {t("核对运单与方向", "Waybill & side")}
              <select
                name="scope"
                value={scope}
                disabled={edit}
                onChange={(e) => go("/" + endpoint + "/" + e.target.value)}
              >
                {p.options.map((o) => (
                  <option key={o.key} value={o.key}>
                    {t(...side(o))} · {o.label}
                  </option>
                ))}
              </select>
            </label>
            {basis && (
              <div>
                <span>{basis.carrier}</span>
                <b>
                  {basis.cargo.pieces} pcs · {Number(basis.cargo.weight)} kg ·{" "}
                  {Number(basis.cargo.volume)} m³
                </b>
              </div>
            )}
          </div>
          {editing && basis ? (
            <Editor
              basis={basis}
              page={p}
              endpoint={endpoint}
              exit={() => change(false)}
              reload={retry}
              saved={saved}
            />
          ) : row ? (
            <div className="noprint stack">
              <section className="card ac-summary">
                <div className="ac-summary-title">
                  <h2>
                    {row.number} · v{row.edition}
                  </h2>
                  <strong className={row.status === "current" ? "ac-ok" : "ac-delta"}>
                    {t(...statusLabels[row.status])}
                  </strong>
                  <small>
                    {row.actor} · {timestamp(row.created)}
                  </small>
                  {row.can_withdraw && (
                    <button type="button" className="link negative" onClick={() => show(true)}>
                      {t("撤回核对件", "Withdraw review")}
                    </button>
                  )}
                </div>
                {!!row.changes.length && (
                  <p className="ac-alert">
                    {t(
                      "以下依据已变化，当前显示保存时的金额和原始依据。",
                      "Showing the saved amounts and sources. Changes detected in ",
                    )}{" "}
                    {row.changes.map((k) => t(...(changes[k] || [k, k]))).join(" · ")}
                  </p>
                )}
                <p>
                  {t("核对凭据", "Evidence")} · {row.evidence}
                </p>
                {row.explanation && (
                  <p>
                    {t("差异或更正", "Difference or revision")} · {row.explanation}
                  </p>
                )}
                {row.withdrawn && (
                  <p>
                    {t("撤回", "Withdrawn")} · {row.withdrawn_by} · {timestamp(row.withdrawn)} ·{" "}
                    {row.withdrawal}
                  </p>
                )}
              </section>
              <Comparison facts={row} />
              <Fees basis={row.basis} terms={row.terms} />
              <References basis={row.basis} />
              <Versions endpoint={endpoint} desk={p} url={url} />
              {withdraw && (
                <Withdraw
                  row={row}
                  endpoint={endpoint}
                  scope={scope}
                  close={() => show(false)}
                  done={() => {
                    show(false)
                    retry()
                    notice(t("核对件已撤回", "Review withdrawn"))
                  }}
                />
              )}
            </div>
          ) : (
            <div className="card ac-tip noprint">
              {t("此运单尚无费用核对记录", "No charge reviews for this waybill.")}
            </div>
          )}
        </>
      )}
    </div>
  )
}
