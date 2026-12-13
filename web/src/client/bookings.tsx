// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import { Plus, ChevronRight, ClipboardCheck, ScanText, Pencil, ArrowRight } from "lucide-react"
import { useLang } from "../api"
import { type T, fields, timestamp, stages } from "../labels"
import {
  type Vocabulary,
  categories,
  modes,
  directions,
  unitOptions,
  equipmentList,
  nameOf,
  describe,
  stageName,
} from "../movement"
import { useSubmit, Load, Empty, FormFooter, DetailList, Flag } from "../ui"
import { useClientData, usePortal } from "./runtime"
import { Action } from "./actions"
import { PageTitle, Pages, SearchField, Views, Reset, useFilters, type Listing } from "./listing"
import { type OfferDetails } from "./quotes"
import "./bookings.css"

type Request = {
  id: number
  number: string
  version: number
  reference: string
  revision: number
  state: string
  mode: string
  origin: string
  destination: string
  ready_on: string
  deliver_by: string | null
  updated: string
}
type Values = Record<string, string>
type Edition = {
  revision: number
  created_at: string
  instructions: string
  cargo: Values
  checksum: string
  answer: string
  result: string
  answered_at: string | null
}
type Details = Request & {
  shipment: { id: number; number: string; stage: string } | null
  withdrawal: string
  special: boolean
  cancelled: boolean
  quoted: boolean
  release: { id: number; digest: string; number: string } | null
  editions: Edition[]
}
type Preview = {
  extracted: Values
  cargo: Values
  instructions: string
  checksum: string
  special: boolean
  offer: string
}
const states: Vocabulary = {
  submitted: ["待受理", "Submitted"],
  opened: ["已受理", "Opened"],
  declined: ["未受理", "Declined"],
  change: ["待我补正", "Correction requested"],
  withdrawn: ["已撤回", "Withdrawn"],
}
const views: Vocabulary = {
  all: ["全部", "All"],
  action: ["待我补正", "Corrections"],
  submitted: states.submitted,
  opened: states.opened,
  closed: ["已结束", "Closed"],
}
const words: Vocabulary = {
  ...fields,
  direction: ["业务方向", "Direction"],
  reference: ["客户参考号", "Client reference"],
}
const keys = [
  "reference",
  "mode",
  "direction",
  "origin",
  "destination",
  "ready_on",
  "deliver_by",
  "category",
  "goods",
  "equipment",
  "quantity",
  "packages",
  "weight",
  "volume",
  "incoterm",
  "shipper",
  "consignee",
]
const required = new Set([
  "reference",
  "mode",
  "direction",
  "origin",
  "destination",
  "ready_on",
  "category",
  "goods",
  "equipment",
  "quantity",
  "packages",
  "weight",
])
const numeric = new Set(["packages", "quantity", "weight", "volume"])
const sizes: Record<string, number> = {
  reference: 120,
  origin: 5,
  destination: 5,
  shipper: 180,
  consignee: 180,
  goods: 200,
}
const base = "/client/bookings"
function caption(t: T, key: string, value: string) {
  return numeric.has(key)
    ? Number(value).toLocaleString("en-US", { maximumFractionDigits: 3 })
    : describe(t, key, value)
}

export function Bookings() {
  const { t } = useLang(),
    { query } = useFilters()
  const { data, error, retry } = useClientData<Listing<Request>>("bookings" + query)
  return (
    <section className="portal-page">
      <PageTitle
        title={t("我的订舱", "My bookings")}
        actions={
          <Link className="btn primary" to={base + "/new"}>
            <Plus size={16} />
            {t("提交订舱委托", "Request booking")}
          </Link>
        }
      />
      <div className="portal-sheet">
        <div className="client-filters">
          <SearchField
            label={t("按参考号、委托号或线路查找", "Your reference, booking request or lane")}
          />
        </div>
        <Views views={views} counts={data?.counts} />
        {!data ? (
          <Load error={error} retry={retry} />
        ) : (
          <>
            {!data.results.length && (
              <Empty action={<Reset />}>{t("没有匹配的订舱委托。", "No matching requests.")}</Empty>
            )}
            {data.results.map((r) => (
              <Link key={r.id} className="cm-entry" to={base + "/" + r.id + query}>
                <ClipboardCheck size={18} />
                <div>
                  <b>
                    {r.reference} · {r.origin} → {r.destination}
                  </b>
                  <small>
                    {r.number} · {nameOf(t, modes, r.mode)} · {t("货好", "Ready")} {r.ready_on}
                  </small>
                </div>
                <div>
                  <span className="cm-result" data-wait={r.state === "change"}>
                    {nameOf(t, states, r.state)}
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

function CargoData({ value }: { value: Values }) {
  const { t } = useLang()
  return (
    <DetailList
      items={keys.filter((k) => value[k]).map((k) => [nameOf(t, words, k), caption(t, k, value[k])])}
    />
  )
}

function original(offer?: OfferDetails) {
  const c = offer?.copy
  if (!c) return {}
  const raw = { ...c, ready_on: c.ready, deliver_by: c.requested }
  return Object.fromEntries(
    Object.entries(raw)
      .filter(([k, v]) => keys.includes(k) && v != null && v !== "")
      .map(([k, v]) => [k, String(v)]),
  )
}
function strings(data: Values) {
  return Object.fromEntries(
    Object.entries(data)
      .filter(([, v]) => v != null && v !== "")
      .map(([k, v]) => [k, String(v)]),
  )
}

function Compose({ item, offer, cancel }: { item?: Details; offer?: OfferDetails; cancel: () => void }) {
  const { t } = useLang(),
    { api, refresh, notice } = usePortal(),
    go = useNavigate()
  const last = item?.editions[0]
  const initial = original(offer)
  const link = offer || item?.release
  const [cargo, update] = useState<Values>(() => (last ? strings(last.cargo) : initial))
  const [message, write] = useState(last?.instructions || "")
  const [proof, set] = useState<Preview>()
  const [pending, scan] = useState(false),
    [issue, tell] = useState("")
  const [sources, suggest] = useState<Values>({})
  const locked = (k: string) => !!initial[k] || (!!item && k === "reference")
  const send = useSubmit(async (_, key) => {
    const values = {
      cargo: strings(cargo),
      instructions: message,
      request: item?.id,
      release: link?.id,
      offer_digest: link?.digest,
    }
    if (!proof) {
      const p = await api<Preview>("client/bookings/preview", { data: values, version: item?.version })
      set(p)
    } else {
      const destination = await api<Request>("client/bookings" + (item ? "/" + item.id : ""), {
        data: { ...values, action: item ? "amend" : "submit", checksum: proof.checksum },
        key,
        version: item?.version,
      })
      refresh()
      notice(t("委托已交货代复核", "Sent to forwarder for review"))
      if (item) cancel()
      else go(base + "/" + destination.id, { replace: true })
    }
    window.scrollTo({ top: 0 })
  })
  const busy = send.busy || pending
  const menus: Record<string, [string, string][]> = {
    mode: Object.entries(modes).map(([k, v]) => [k, t(...v)]),
    direction: Object.entries(directions).map(([k, v]) => [k, t(...v)]),
    category: Object.entries(categories).map(([k, v]) => [k, t(...v)]),
    equipment: cargo.mode ? unitOptions(t, cargo.mode) : [],
    incoterm: "EXW FCA FAS FOB CFR CIF CPT CIP DAP DPU DDP".split(" ").map((k) => [k, k]),
  }
  function change(k: string, v: string) {
    const next = { ...cargo, [k]: v }
    if (k === "mode" && !equipmentList(v).includes(cargo.equipment)) delete next.equipment
    update(next)
  }
  async function identify() {
    scan(true)
    tell("")
    try {
      const { fields: found } = await api<{ fields: Values }>("client/bookings/preview", {
        data: { action: "extract", instructions: message },
      })
      const additions = strings(found)
      suggest(additions)
      if (!Object.keys(additions).length) {
        tell(t("未识别到可用内容，可直接填写。", "No details recognized. Enter the fields below."))
        return
      }
      const next = { ...cargo }
      for (const k of keys)
        if (additions[k] && !next[k] && !locked(k)) {
          if (k === "equipment" && (!next.mode || !equipmentList(next.mode).includes(additions[k])))
            continue
          next[k] = additions[k]
        }
      update(next)
    } catch (e) {
      tell((e as Error).message)
    } finally {
      scan(false)
    }
  }
  function input(k: string) {
    const label = nameOf(t, words, k),
      v = cargo[k] || "",
      options = menus[k],
      choice = options !== undefined
    const date = ["ready_on", "deliver_by"].includes(k),
      mass = ["weight", "volume"].includes(k)
    const props = { name: k, value: v, required: required.has(k) }
    const origin = k === "origin",
      place = origin || k === "destination"
    return (
      <label key={k} className={["reference", "goods"].includes(k) ? "cb-wide" : ""}>
        <span>
          {label}
          {props.required && <em> *</em>}
        </span>
        {choice ? (
          <select
            {...props}
            disabled={locked(k) || (k === "equipment" && !cargo.mode)}
            onChange={(e) => change(k, e.target.value)}
          >
            <option value="">
              {k === "equipment" && !cargo.mode
                ? t("先选择运输方式", "Select mode first")
                : props.required
                  ? t("请选择", "Select")
                  : t("未指定", "Not specified")}
            </option>
            {options.map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        ) : (
          <input
            {...props}
            type={date ? "date" : numeric.has(k) ? "number" : "text"}
            min={numeric.has(k) ? (mass ? "0.001" : "1") : undefined}
            step={numeric.has(k) ? (mass ? "0.001" : "1") : undefined}
            max={k === "quantity" ? 999 : undefined}
            maxLength={sizes[k]}
            readOnly={locked(k)}
            placeholder={
              place
                ? cargo.mode === "air"
                  ? origin
                    ? "PVG"
                    : "FRA"
                  : origin
                    ? "CNSHA"
                    : "DEHAM"
                : k === "reference"
                  ? t("采购单号或本次发运编号", "Purchase order or shipping reference")
                  : undefined
            }
            onChange={(e) => change(k, place ? e.target.value.toUpperCase() : e.target.value)}
          />
        )}
        {sources[k] && (
          <small>
            {t("提取值", "Source")} · {caption(t, k, sources[k])}
          </small>
        )}
      </label>
    )
  }
  return (
    <form onSubmit={send.run} className="portal-sheet cb-composer">
      <div className="cb-intro">
        <h2>
          {proof
            ? t("最后核对", "Review instructions")
            : item
              ? t("补正委托", "Update instructions")
              : t("运输委托", "Shipping instructions")}
        </h2>
        {link && (
          <b>
            {t("关联报价", "Offer")} · {link.number}
          </b>
        )}
      </div>
      {last?.answer && <div className="cb-response">{last.answer}</div>}
      {!proof ? (
        <fieldset className="ci-fields" disabled={busy}>
          <div className="cb-input">
            <label>
              {t("运输要求原文", "Original instructions")}
              <textarea
                value={message}
                maxLength={4000}
                name="instructions"
                rows={5}
                onChange={(e) => {
                  write(e.target.value)
                  suggest({})
                  tell("")
                }}
                placeholder={t(
                  "粘贴邮件或说明，例如空运出口 PVG - FRA，15 件，毛重 125 kg。也可直接填写下方资料。",
                  "Paste an email or description, or enter the details below.",
                )}
              />
            </label>
            <div className="actions">
              <button
                className="btn"
                type="button"
                disabled={!message.trim() || busy}
                onClick={identify}
              >
                <ScanText size={16} />
                {t("提取并填入空白项", "Fill empty fields")}
              </button>
              <small>{t("请逐项核实提取结果。", "Verify all recognized values.")}</small>
            </div>
            {issue && <Flag danger>{issue}</Flag>}
          </div>
          <section>
            <h3>{t("线路与日期", "Route and dates")}</h3>
            <small>
              {t(
                "地点使用五位代码，空运可输入三字机场码。星号为必填项。",
                "Use five-character location codes or three-letter airport codes for air freight. * Required.",
              )}
            </small>
            <div className="cb-grid">{keys.slice(0, 7).map(input)}</div>
          </section>
          <section>
            <h3>{t("货物与交接", "Cargo and parties")}</h3>
            <div className="cb-grid">{keys.slice(7).map(input)}</div>
          </section>
        </fieldset>
      ) : (
        <div className="cb-summary stack">
          <CargoData value={proof.cargo} />
          {proof.instructions && <p>{proof.instructions}</p>}
          {proof.special && (
            <Flag danger>
              {t("本票需另行核实特殊运输要求。", "Special handling needs a separate review.")}
            </Flag>
          )}
          <Flag>
            {t(
              "提交后由货代复核，承运人订舱及实际出运仍需确认。",
              "The forwarder will review this request. Carrier booking and departure are confirmed separately.",
            )}
          </Flag>
          <button disabled={busy} type="button" className="link" onClick={() => set(undefined)}>
            <Pencil size={14} />
            {t("返回修改", "Edit details")}
          </button>
        </div>
      )}
      <FormFooter
        close={cancel}
        busy={busy}
        error={send.error}
        submit={proof ? t("确认提交委托", "Submit request") : t("核对委托", "Review request")}
      />
    </form>
  )
}

function NewRequest() {
  const { t } = useLang(),
    [params] = useSearchParams(),
    go = useNavigate()
  const ref = params.get("offer")
  const { data, error, retry } = useClientData<OfferDetails>(ref ? "quotes/" + ref : null)
  if (ref && !data) return <Load error={error} retry={retry} />
  const cancel = () => go(ref ? "/client/quotes/" + ref : base)
  return (
    <section className="portal-page">
      <PageTitle title={t("提交订舱委托", "Request booking")} context={data?.number} />
      {data && !data.can_book ? (
        <section className="portal-sheet portal-line">
          <p>
            {t(
              "当前报价已关联委托或不再符合条件，请先核对。",
              "This offer already has a request or needs review.",
            )}
          </p>
          <button className="btn" onClick={cancel}>
            {t("返回报价", "Back to quote")}
          </button>
        </section>
      ) : (
        <Compose key={ref || "new"} offer={data} cancel={cancel} />
      )}
    </section>
  )
}

function RequestDetail({ id }: { id: string }) {
  const { t } = useLang(),
    { data: r, error, retry } = useClientData<Details>("bookings/" + id)
  const [edit, set] = useState(false)
  if (!r) return <Load error={error} retry={retry} />
  const active = ["submitted", "change"].includes(r.state)
  const canEdit = r.state === "change" && (!r.quoted || !!r.release)
  const c = r.editions[0].cargo
  return (
    <section className="portal-page">
      <PageTitle
        title={r.number}
        back={[base, t("我的订舱", "My bookings")]}
        actions={
          !edit &&
          active && (
            <>
              {canEdit && (
                <button className="btn primary" onClick={() => set(true)}>
                  <Pencil size={15} />
                  {t("补正委托", "Correct request")}
                </button>
              )}
              <Action
                path={"bookings/" + id}
                title={t("撤回委托", "Withdraw request")}
                values={{ action: "withdraw" }}
                danger
                label={t("撤回原因", "Reason")}
                version={r.version}
              />
            </>
          )
        }
      />
      {edit && canEdit ? (
        <Compose key={r.version} item={r} cancel={() => set(false)} />
      ) : (
        <>
          <article className="portal-sheet cb-record">
            <div className="portal-line">
              <div>
                <b>
                  {r.reference} · {r.origin} <ArrowRight size={16} /> {r.destination}
                </b>
                <small>
                  {nameOf(t, modes, r.mode)} · {timestamp(r.updated)}
                </small>
              </div>
              <span className="cm-result" data-wait={r.state === "change"}>
                {nameOf(t, states, r.state)}
              </span>
            </div>
            {r.release && (
              <Link className="portal-line link" to={"/client/quotes/" + r.release.id}>
                {t("关联报价", "Offer")} · {r.release.number} ↗
              </Link>
            )}
            {r.withdrawal && <div className="cb-response">{r.withdrawal}</div>}
            {r.state === "change" && !canEdit && (
              <Flag danger>
                {t(
                  "原报价已不可访问，请先联系货代。",
                  "Contact the forwarder about the original offer.",
                )}
              </Flag>
            )}
            {r.cancelled ? (
              <div className="portal-line">
                <Flag danger>{t("关联运输已取消。", "The shipment was cancelled.")}</Flag>
              </div>
            ) : r.shipment ? (
              <Link className="portal-line link" to={"/client/jobs/" + r.shipment.id}>
                <b>
                  {r.shipment.number} ·{" "}
                  {stageName(t, r.shipment.stage, {
                    mode: r.mode,
                    direction: c.direction,
                    requires_boxes: /^\d{2}/.test(c.equipment),
                  }) || nameOf(t, stages, r.shipment.stage)}
                </b>
                {t("查看运输进度", "Track shipment")} ↗
              </Link>
            ) : (
              r.state === "opened" && (
                <div className="portal-line">
                  <p>
                    {t(
                      "货代已建单，承运人确认请以运输通知为准。",
                      "Shipment opened. Check transport notices for carrier confirmation.",
                    )}
                  </p>
                </div>
              )
            )}
          </article>
          {r.editions.map((v, i) => (
            <article key={v.revision} className="portal-sheet cb-record">
              <div className="portal-line">
                <h2>
                  {t("委托资料", "Instructions")} · V{v.revision}
                </h2>
                <small>{timestamp(v.created_at)}</small>
              </div>
              {v.answer && (
                <div className="cb-response">
                  <b>
                    {nameOf(t, states, v.result)} · {v.answered_at && timestamp(v.answered_at)}
                  </b>
                  <p>{v.answer}</p>
                </div>
              )}
              <details open={!i} className="cb-summary">
                <summary>{t("核对详情", "Request details")}</summary>
                <CargoData value={v.cargo} />
                <p>{v.instructions}</p>
                <small className="file-hash">SHA-256 · {v.checksum}</small>
              </details>
            </article>
          ))}
        </>
      )}
    </section>
  )
}
export function BookingDetail() {
  const { id } = useParams()
  return id === "new" ? <NewRequest /> : <RequestDetail key={id} id={id!} />
}
