// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import {
  BarChart3,
  ChevronRight,
  Clock3,
  Hourglass,
  Inbox,
  Layers3,
  ListChecks,
  RefreshCw,
  Search,
  Settings2,
  SlidersHorizontal,
  Sparkles,
  UserRound,
  UserRoundSearch,
  X,
} from "lucide-react"
import { useApp, useDebounced, useLang, useQuery } from "../api"
import { owner } from "../ownership/data"
import { sections, useStepFocus } from "./locate"
import { useDesk } from "../companion/view"
import { leads, sales, timestamp } from "../labels"
import { directions, modes, nameOf } from "../movement"
import { losses } from "../sales/data"
import { Add, Empty, Heading, Load, Pager } from "../ui"
import { Deadline, Options, RouteLabel, Stage, useFresh } from "./common"
import { scopeWords, stages, channels, regions, type Entry, type Listing, type SetFilters } from "./data"
import { ReviewPanel } from "./review"
import { PolicyDialog } from "./policy"
import { RecordPage } from "./record"
import "./desk.css"

const counts = [
  ["all", Layers3],
  ["open", Inbox],
  ["mine", UserRound],
  ["unowned", UserRoundSearch],
  ["soon", Hourglass],
  ["late", Clock3],
] as const
const more = [
  "mode",
  "direction",
  "channel",
  "owner",
  "loss",
  "from_on",
  "through",
  "origin",
  "destination",
  "destination_region",
  "due_from",
  "due_through",
  "customer",
  "also",
  "segment",
  "pattern",
]

function Row({ r, params, focus }: { r: Entry; params: string; focus: string }) {
  const { t } = useLang()
  return (
    <Link
      to={"/rfqs/" + r.id + (focus ? "#" + focus : "")}
      state={{ filters: params }}
      className="rq-row"
      aria-label={r.number + " · " + r.subject}
    >
      <div className="rq-party">
        <strong>{r.customer_name || r.sender || r.subject}</strong>
        {(r.customer_name || r.sender) && <span>{r.subject}</span>}
        <small>
          {r.number} · {nameOf(t, channels, r.channel)} · {timestamp(r.received_at).slice(5)}
        </small>
      </div>
      <RouteLabel entry={r} />
      <div className="rq-phase">
        <Stage entry={r} />
        <small>{r.responsibility ? owner(t, r.responsibility) : r.owner_name || "—"}</small>
        {r.responsibility?.pending && (
          <small>
            {t("待接手", "Awaiting")} · {r.responsibility.pending.name}
          </small>
        )}
        {r.responsibility?.dispatch_by && (
          <small className={r.responsibility.late ? "rq-risk" : ""}>
            {t("分派至", "Assign by")} {timestamp(r.responsibility.dispatch_by).slice(5)}
          </small>
        )}
      </div>
      <Deadline entry={r} />
      <div className="rq-next">
        {t(...r.next_step) || r.shipment?.number || nameOf(t, losses, r.loss || "") || "—"}
      </div>
      <ChevronRight size={16} />
    </Link>
  )
}

function Filters({
  params: p,
  change,
  commercial,
}: {
  params: URLSearchParams
  change: SetFilters
  commercial: boolean
}) {
  const { t } = useLang(),
    { members } = useApp()
  const get = (k: string) => p.get(k) || ""
  const input = (k: string) => ({
    value: get(k),
    onChange: (e: { target: { value: string } }) => change({ [k]: e.target.value }),
  })
  return (
    <div className="rq-more">
      <label>
        {t("运输方式", "Mode")}
        <select {...input("mode")}>
          <option value="">{t("不限", "All")}</option>
          <Options words={modes} />
        </select>
      </label>
      <label>
        {t("方向", "Direction")}
        <select {...input("direction")}>
          <option value="">{t("不限", "All")}</option>
          <Options words={directions} />
        </select>
      </label>
      <label>
        {t("来件渠道", "Source")}
        <select {...input("channel")}>
          <option value="">{t("不限", "All")}</option>
          <Options words={channels} />
        </select>
      </label>
      <label>
        {t("负责人", "Owner")}
        <select {...input("owner")}>
          <option value="">{t("不限", "All")}</option>
          {members
            .filter((m) => m.active && sales.includes(m.role))
            .map((m) => (
              <option key={m.id} value={m.id}>
                {m.name || m.username}
              </option>
            ))}
        </select>
      </label>
      <label>
        {t("起点代码", "Origin code")}
        <input
          key={get("origin")}
          defaultValue={get("origin")}
          placeholder="CN / CNPVG"
          maxLength={8}
          onBlur={(e) => change({ origin: e.currentTarget.value.trim() })}
        />
      </label>
      <label>
        {t("终点代码", "Destination code")}
        <input
          key={get("destination")}
          defaultValue={get("destination")}
          placeholder="DE / DEFRA"
          maxLength={5}
          onBlur={(e) => change({ destination: e.currentTarget.value.trim() })}
        />
      </label>
      <label>
        {t("目的地区", "Destination region")}
        <select {...input("destination_region")}>
          <option value="">{t("不限", "All")}</option>
          <Options words={regions} />
        </select>
      </label>
      {commercial && (
        <label>
          {t("流失原因", "Loss reason")}
          <select {...input("loss")}>
            <option value="">{t("不限", "All")}</option>
            <Options words={losses} />
          </select>
        </label>
      )}
      {[
        ["from_on", t("收件自", "Received from")],
        ["through", t("收件至", "Received through")],
        ["due_from", t("最近时限自", "Deadline from")],
        ["due_through", t("最近时限至", "Deadline through")],
      ].map(([k, name]) => (
        <label key={k}>
          {name}
          <input type="date" {...input(k)} />
        </label>
      ))}
    </div>
  )
}

function ListPage() {
  const { workspace, ask, open } = useApp(),
    { t } = useLang()
  const { showRows } = useDesk()
  const [p, set] = useSearchParams(),
    get = (key: string) => p.get(key) || ""
  const [term, edit] = useState(get("q"))
  const [advanced, setAdvanced] = useState(() => more.some((k) => p.has(k)))
  const [policy, setPolicy] = useState(false)
  const search = useDebounced(term)
  const scope = get("scope") || "all"
  const commercial = sales.includes(workspace.role)
  const review = !!get("by")
  const focus = commercial && sections.includes(get("focus")) ? get("focus") : ""
  useStepFocus(focus)
  const request = new URLSearchParams(p)
  request.delete("focus")
  request.delete("q")
  if (search.trim()) request.set("q", search.trim())
  const { data, error, retry, loading } = useQuery<Listing>("rfqs?" + request)
  useFresh(retry, policy)
  useEffect(() => {
    edit(p.get("q") || "")
  }, [p])
  useEffect(() => {
    if (data)
      showRows(
        "inbox",
        data.results.map((r) => ({ kind: "inbox", id: r.id, version: r.version })),
      )
  }, [data, showRows])
  const change: SetFilters = (values) => {
    const next = new URLSearchParams(p)
    if (!("page" in values || "group_page" in values)) {
      next.delete("page")
      next.delete("group_page")
    }
    for (const [key, v] of Object.entries(values)) v ? next.set(key, v) : next.delete(key)
    if (next.toString() !== p.toString()) set(next, { replace: true })
  }
  const clear = () => {
    set(review ? { by: get("by") } : {}, { replace: true })
    edit("")
    setAdvanced(false)
  }
  function create() {
    open({ kind: "inbox", rfq: true })
  }
  const any = Array.from(p.keys()).some((k) => k !== "by" && k !== "group_page" && k !== "focus")
  const extra = more.filter((k) => p.has(k)).length
  const heading = t("客户询价", "Customer enquiries")
  return (
    <div className="rq-desk">
      <Heading
        title={heading}
        subtitle={t("分派、跟进、核价与成交转单", "Assign, follow up, price and convert requests")}
        actions={
          <>
            {leads.includes(workspace.role) && (
              <button className="btn" onClick={() => setPolicy(true)}>
                <Settings2 size={16} />
                {t("时限与分派", "Targets & routing")}
              </button>
            )}
            <button
              className="btn ai"
              onClick={() =>
                ask(
                  review
                    ? { question: t("询价转化率是多少？", "What is the enquiry win rate?") }
                    : {
                        enquiryDraft: true,
                        question: t("登记客户询价：", "Register customer enquiry: "),
                      },
                )
              }
            >
              <Sparkles size={15} />
              {review ? t("询问转化率", "Ask about conversion") : t("用助手收件", "Draft from text")}
            </button>
            <Add onClick={create}>{t("新建询价", "New enquiry")}</Add>
          </>
        }
      />
      <section className="card rq-board" aria-label={t("询价工作台", "Enquiry desk")}>
        <div className="rq-bar">
          <div className="rq-tabs">
            <button
              onClick={() => change({ by: "", segment: "", group_page: "", pattern: "" })}
              aria-pressed={!review}
            >
              <ListChecks size={16} />
              {t("询价清单", "Enquiry list")}
            </button>
            {commercial && (
              <button onClick={() => change({ by: get("by") || "owner" })} aria-pressed={review}>
                <BarChart3 size={16} />
                {t("成交复盘", "Conversion review")}
              </button>
            )}
          </div>
          <button
            type="button"
            className="plain rq-refresh"
            title={t("刷新", "Refresh")}
            onClick={retry}
          >
            <RefreshCw size={13} className={loading ? "spin" : ""} />
            {data ? timestamp(data.as_of).slice(11) : ""} {workspace.time_zone}
          </button>
        </div>
        {focus && (
          <div id="rq-select-step" className="rq-focus" role="status" tabIndex={-1}>
            <span>
              {t("选择一份询价后定位到", "Select an enquiry to locate")}{" "}
              <strong>
                {focus === "suppliers"
                  ? t("采购询价与比选", "Supplier requests & bids")
                  : t("对客报价", "Customer offers")}
              </strong>
            </span>
            <button className="plain link" onClick={() => change({ focus: "" })}>
              {t("取消定位", "Cancel focus")}
            </button>
          </div>
        )}
        <div className="rq-shortcuts">
          {counts.map(([k, Icon]) => (
            <button
              key={k}
              className={"rq-view u-" + k}
              onClick={() => change({ scope: k === "all" ? "" : k, also: "" })}
              aria-pressed={scope === k}
            >
              <span>
                <Icon size={15} />
                {nameOf(t, scopeWords, k)}
              </span>
              <b>{data?.counts[k] ?? "—"}</b>
            </button>
          ))}
        </div>
        <div className="rq-controls rq-filters">
          <div className="rq-search">
            <Search size={16} />
            <input
              type="search"
              aria-label={t("搜索询价", "Search enquiries")}
              maxLength={120}
              placeholder={t("编号、客户、主题或来件原文", "Number, client, subject or text")}
              value={term}
              onChange={(e) => {
                edit(e.target.value)
                change({ q: e.target.value })
              }}
            />
          </div>
          <select
            aria-label={t("询价范围", "Enquiry scope")}
            value={scope}
            onChange={(e) => change({ scope: e.target.value, also: "" })}
          >
            <Options words={scopeWords} counts={data?.counts} />
          </select>
          <select
            aria-label={t("询价阶段", "Stage")}
            value={get("stage")}
            onChange={(e) => change({ stage: e.target.value })}
          >
            <option value="">{t("全部阶段", "Any stage")}</option>
            <Options words={stages} counts={data?.stages} />
          </select>
          <button className="btn" onClick={() => setAdvanced(!advanced)} aria-expanded={advanced}>
            <SlidersHorizontal size={15} />
            {t("更多筛选", "Filters")}
            {extra ? " · " + extra : ""}
          </button>
          {any && (
            <button onClick={clear} className="link plain">
              {t("重置", "Reset")}
            </button>
          )}
        </div>
        {advanced && <Filters params={p} change={change} commercial={commercial} />}
        {(get("also") || get("customer") || get("segment")) && (
          <div className="actions rq-tags">
            {["also", "customer", "segment"]
              .filter((k) => get(k))
              .map((k) => (
                <button className="btn tiny" key={k} onClick={() => change({ [k]: "" })}>
                  {k === "also"
                    ? get(k)
                        .split(",")
                        .map((key) => nameOf(t, scopeWords, key))
                        .join(" · ")
                    : k === "customer"
                      ? t("客户", "Customer") + " #" + get(k)
                      : t("当前分组", "Group") + " · " + (data?.review?.groups[0]?.title || get(k))}
                  <X size={13} />
                </button>
              ))}
          </div>
        )}
        {data?.review && <ReviewPanel data={data.review} params={p} change={change} />}
        {data ? (
          <div className="rq-results">
            <div className="rq-list-head">
              <b>
                {review ? t("组成询价", "Underlying enquiries") : nameOf(t, scopeWords, scope)} ·{" "}
                {data.count}
              </b>
              <select
                aria-label={t("排序", "Sort")}
                value={get("order") || "due"}
                onChange={(e) => change({ order: e.target.value })}
              >
                <option value="due">{t("最近到期优先", "Earliest deadline")}</option>
                <option value="recent">{t("最新收件优先", "Newest first")}</option>
                <option value="oldest">{t("最早收件优先", "Oldest first")}</option>
              </select>
            </div>
            {data.results.length > 0 ? (
              <>
                <div className="rq-row rq-cols">
                  <span>{t("客户与来件", "Customer & request")}</span>
                  <span>{t("路线", "Route")}</span>
                  <span>{t("进度与负责人", "Stage & owner")}</span>
                  <span>{t("最近时限", "Next deadline")}</span>
                  <span>{t("建议下一步", "Next action")}</span>
                </div>
                {data.results.map((r) => (
                  <Row key={r.id} r={r} params={p.toString()} focus={focus} />
                ))}
              </>
            ) : (
              <Empty
                action={
                  any ? (
                    <button className="btn" onClick={clear}>
                      {t("清除筛选", "Clear filters")}
                    </button>
                  ) : (
                    <Add onClick={create}>{t("录入客户需求", "Capture a request")}</Add>
                  )
                }
              >
                {any
                  ? t("当前范围没有匹配的询价。", "No enquiries matched.")
                  : t(
                      "收到客户询价后，可直接粘贴原文、上传邮件与装箱单，或由客户从门户提交。",
                      "Paste a request, upload the email and packing list, or have clients submit via the portal.",
                    )}
              </Empty>
            )}
            {data.count > data.size && (
              <Pager
                page={data.page}
                limit={data.size}
                total={data.count}
                onPage={(n) => change({ page: String(n) })}
              />
            )}
          </div>
        ) : (
          <Load error={error} retry={retry} />
        )}
      </section>
      {policy && <PolicyDialog close={() => setPolicy(false)} />}
    </div>
  )
}

export default function Enquiries() {
  const { id } = useParams()
  return id ? <RecordPage id={id} /> : <ListPage />
}
