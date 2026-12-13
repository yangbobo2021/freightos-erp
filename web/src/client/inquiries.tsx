// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link, useLocation, useNavigate, useParams } from "react-router-dom"
import { Plus, ChevronRight, ListChecks, MessageSquare, Reply } from "lucide-react"
import { useLang } from "../api"
import { timestamp, fields } from "../labels"
import { nameOf, describe, type Vocabulary } from "../movement"
import { Empty, Load, FormFooter, Modal, useSubmit } from "../ui"
import { usePortal, useClientData } from "./runtime"
import { PageTitle, Pages, SearchField, Views, Reset, useFilters, type Listing } from "./listing"
import { ClientFile } from "./actions"
import { Service, type Price } from "./prices"
import { type ClientQuote, QuoteLink } from "./quotes"
import "./inquiries.css"

type Summary = {
  id: number
  number: string
  version: number
  subject: string
  created: string
  status: string
}
type Original = { id: number; name: string; checksum: string; reply: number | null; current: boolean }
type Detail = Summary & {
  offers: ClientQuote[]
  body: string
  price: string
  questions: { id: number; sent: string; message: string; answered: number | null }[]
  replies: { id: number; subject: string; body: string; created_at: string }[]
  files: Original[]
}
type Evidence = {
  fields: Record<string, string>
  missing: string[]
  conflicts: string[]
  candidates: Record<string, { value: string; source: string }[]>
}
const states: Vocabulary = {
  action: ["待我答复", "Reply requested"],
  received: ["已提交", "Submitted"],
  reviewed: ["已核对", "Reviewed"],
  won: ["已成交", "Booked"],
  archived: ["已结束", "Closed"],
}
const views: Vocabulary = {
  all: ["全部", "All"],
  action: ["待我答复", "Questions"],
  open: ["处理中", "Open"],
  done: ["已结束", "Finished"],
}

export function Inquiries() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Summary>>("inquiries" + query)
  return (
    <section className="portal-page">
      <PageTitle
        title={t("我的询价", "My enquiries")}
        actions={
          <Link className="btn primary" to="/client/inquiries/new">
            <Plus size={16} />
            {t("发起询价", "New enquiry")}
          </Link>
        }
      />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField
            label={t("按询价单号、主题或原文查找", "Search by enquiry reference, subject or text")}
          />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.results.length && (
              <Empty action={<Reset />}>
                {t(
                  "暂无匹配询价，可直接填写要求或从专属价发起。",
                  "No matching enquiries. Enter a request or start from one of your rates.",
                )}
              </Empty>
            )}
            {data.results.map((r) => (
              <Link key={r.id} className="cm-entry" to={"/client/inquiries/" + r.id + query}>
                <MessageSquare size={18} />
                <div>
                  <b>{r.subject}</b>
                  <small>
                    {r.number} · {timestamp(r.created)}
                  </small>
                </div>
                <div>
                  <span className="cm-result" data-wait={r.status === "action"}>
                    {nameOf(t, states, r.status)}
                  </span>
                </div>
                <ChevronRight size={16} />
              </Link>
            ))}
            <Pages data={data} />
          </>
        )}
      </div>
    </section>
  )
}

function EvidenceList({ value: v }: { value: Evidence }) {
  const { t } = useLang()
  return (
    <section className="ci-preview">
      <h3>{t("本次可识别的信息", "Recognized details")}</h3>
      {Object.keys(v.fields).map((k) => (
        <div key={k} className="ci-evidence">
          <b>{nameOf(t, fields, k)}</b>
          <div>
            {v.candidates[k]?.map((c, n) => (
              <div key={n}>
                <span>{describe(t, k, c.value)}</span>{" "}
                <small>
                  {c.source === "subject"
                    ? t("主题", "Subject")
                    : c.source === "body"
                      ? t("正文", "Body")
                      : c.source === "mail"
                        ? t("原文", "Request")
                        : c.source}
                </small>
              </div>
            ))}
            {v.conflicts.includes(k) && (
              <span className="negative">
                {t("不同来源不一致，请核实", "Conflicting values. Check your sources.")}
              </span>
            )}
          </div>
        </div>
      ))}
      {v.missing.length > 0 && (
        <p>
          {t("建议补充", "Consider adding")} ·{" "}
          {v.missing.map((k) => nameOf(t, fields, k)).join(t("、", ", "))}
        </p>
      )}
      <small>
        {t(
          "仅根据本次输入和可读取的附件核对，可继续修改或直接交给货代复核。",
          "Based on this submission and readable attachments. Edit your request or send it for review.",
        )}
      </small>
    </section>
  )
}

function Editor({
  close,
  item,
  price,
  seed,
  lock,
}: {
  close: () => void
  item?: Detail
  price?: Price
  seed?: string
  lock?: (flag: boolean) => void
}) {
  const { t } = useLang(),
    { api, refresh, notice } = usePortal(),
    go = useNavigate()
  const [preview, set] = useState<Evidence>()
  const [checking, check] = useState(false),
    [problem, show] = useState("")
  const pending = item?.questions.filter((q) => !q.answered) || []
  const originals = item?.files.filter((f) => f.current) || []
  function prepare(form: FormData) {
    if (price) form.set("price", String(price.id))
    if (!(form.get("file") as File)?.name) form.delete("file")
    return form
  }
  async function verify(form: HTMLFormElement) {
    if (!form.reportValidity()) return
    check(true)
    show("")
    try {
      const facts = await api<Evidence>("client/inquiries/preview", {
        data: prepare(new FormData(form)),
      })
      set(facts)
    } catch (e) {
      show((e as Error).message)
    } finally {
      check(false)
    }
  }
  const { busy, error, run } = useSubmit(async (form, key) => {
    const result = await api<{ id: number }>("client/inquiries" + (item ? "/" + item.id : ""), {
      data: prepare(form),
      key,
      version: item?.version,
    })
    refresh()
    notice(t("已交给货代核对", "Submitted for forwarder review"))
    if (item) close()
    else go("/client/inquiries/" + result.id, { replace: true })
  })
  const locked = busy || checking
  useEffect(() => {
    lock?.(locked)
  }, [lock, locked])
  return (
    <form
      onSubmit={run}
      onChange={() => {
        set(undefined)
        show("")
      }}
    >
      <div className="modal-body stack">
        {price && <Service item={price} />}
        <fieldset className="ci-fields stack" disabled={locked}>
          {pending.length > 0 && (
            <div className="ci-checks">
              <b>{t("本次答复哪些问题", "Questions addressed in this reply")}</b>
              {pending.map((q) => (
                <label key={q.id}>
                  <input name="answers" type="checkbox" value={q.id} />
                  {q.message}
                </label>
              ))}
            </div>
          )}
          <label>
            {t("主题", "Subject")}
            <input
              name="subject"
              required
              maxLength={250}
              defaultValue={
                item
                  ? "Re · " + item.subject.slice(0, 240)
                  : price
                    ? price.origin + " → " + price.destination + " · " + price.rate
                    : ""
              }
            />
          </label>
          <label>
            {t("运输要求", "Instructions")}
            <textarea
              name="body"
              rows={item ? 4 : 7}
              required
              maxLength={60000}
              defaultValue={seed}
              placeholder={t(
                "例如，上海浦东空运出口到法兰克福，普货图书 8 件，毛重 120 kg，体积 0.8 m³。请报机场到机场价格。",
                "For example, quote PVG to FRA by air for 8 cartons of books, 120 kg, 0.8 m³. Include your ready date and deadline.",
              )}
            />
          </label>
          <label>
            {t("随附资料（可选）", "Attachments (optional)")}
            <input type="file" name="file" multiple accept=".pdf,.txt,.csv,.xlsx,.jpg,.jpeg,.png" />
            <small>{t("最多 10 份，合计 8 MB", "Up to 10 files, 8 MB total")}</small>
          </label>
          {originals.length > 0 && (
            <div className="ci-checks">
              <b>{t("新附件替代哪些旧件（如适用）", "Attachments to replace, if any")}</b>
              {originals.map((f) => (
                <label key={f.id}>
                  <input type="checkbox" name="replaces" value={f.id} />
                  {f.name}
                </label>
              ))}
            </div>
          )}
          <div>
            <button type="button" className="btn" onClick={(e) => verify(e.currentTarget.form!)}>
              <ListChecks size={16} />
              {checking ? t("核对中", "Checking") : t("核对本次资料", "Check details")}
            </button>
          </div>
        </fieldset>
        {preview && <EvidenceList value={preview} />}
      </div>
      <FormFooter
        close={close}
        busy={locked}
        error={problem || error}
        submit={item ? t("提交回复", "Send reply") : t("提交询价", "Submit enquiry")}
      />
    </form>
  )
}

function New() {
  const go = useNavigate(),
    { t } = useLang(),
    { params } = useFilters()
  const { state } = useLocation()
  const ident = params.get("price")
  const { data: r, error, retry } = useClientData<Price>(ident ? "prices/" + Number(ident) : null)
  if (ident && !r) return <Load error={error} retry={retry} />
  const seed = ident && typeof state?.seed === "string" ? state.seed : ""
  return (
    <section className="portal-page ci-new">
      <PageTitle
        title={t("发起询价", "New enquiry")}
        back={["/client/inquiries", t("我的询价", "My enquiries")]}
      />
      <div className="portal-sheet">
        <Editor key={ident} close={() => go("/client/inquiries")} price={r} seed={seed} />
      </div>
    </section>
  )
}

function Files({ files, path }: { files: Original[]; path: string }) {
  const { t } = useLang()
  return (
    <>
      {files.map((f) => (
        <div className="portal-line" key={f.id}>
          <span>
            {f.name} {!f.current && t("（已替代）", "(Replaced)")}
          </span>
          <ClientFile path={path + "/files/" + f.id} name={f.name} checksum={f.checksum} />
        </div>
      ))}
    </>
  )
}

function History({ id }: { id: number }) {
  const { t } = useLang(),
    path = "inquiries/" + id
  const { data: r, error, retry } = useClientData<Detail>(path)
  const [open, set] = useState(false),
    [locked, lock] = useState(false)
  if (!r) return <Load error={error} retry={retry} />
  const close = () => set(false),
    active = !["archived", "won"].includes(r.status)
  return (
    <section className="portal-page">
      <PageTitle
        title={r.number}
        back={["/client/inquiries", t("我的询价", "My enquiries")]}
        actions={
          active && (
            <button className="btn primary" onClick={() => set(true)}>
              <Reply size={16} />
              {t("回复或补充", "Reply or update")}
            </button>
          )
        }
      />
      {!!r.offers.length && (
        <div className="portal-sheet">
          {r.offers.map((v) => (
            <QuoteLink item={v} key={v.id} />
          ))}
        </div>
      )}
      {active &&
        r.questions
          .filter((q) => !q.answered)
          .map((q) => (
            <section key={q.id} className="portal-sheet ct-box ci-open">
              <h3>
                {t("货代提问", "Forwarder question")} · {timestamp(q.sent)}
              </h3>
              <p className="client-help">{q.message}</p>
            </section>
          ))}
      <article className="portal-sheet cm-body">
        <div className="portal-line">
          <div>
            <h2>{r.subject}</h2>
            <p>
              {timestamp(r.created)} {r.price}
            </p>
          </div>
          <span className="cm-result" data-wait={r.status === "action"}>
            {nameOf(t, states, r.status)}
          </span>
        </div>
        <div className="cm-text">{r.body}</div>
        <Files path={path} files={r.files.filter((f) => !f.reply)} />
      </article>
      {r.replies.map((v) => (
        <article className="portal-sheet cm-body" key={v.id}>
          <div className="portal-line">
            <h2>{v.subject}</h2>
            <small>{timestamp(v.created_at)}</small>
          </div>
          {r.questions
            .filter((q) => q.answered === v.id)
            .map((q) => (
              <div key={q.id} className="portal-line">
                <span>
                  {t("货代提问", "Forwarder question")} · {q.message}
                </span>
              </div>
            ))}
          <div className="cm-text">{v.body}</div>
          <Files path={path} files={r.files.filter((f) => f.reply === v.id)} />
        </article>
      ))}
      {open && (
        <Modal title={t("回复或补充", "Reply or update")} close={close} locked={locked}>
          <Editor item={r} close={close} lock={lock} />
        </Modal>
      )}
    </section>
  )
}
export function InquiryDetail() {
  const { id } = useParams()
  return id === "new" ? <New /> : <History id={Number(id)} key={id} />
}
