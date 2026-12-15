// SPDX-FileCopyrightText: 2026 yangbobo2021
import { ReadingChoices, ReadingDetails, ModelEvidence, TableNotes } from "./reading"
import { WeightApplied } from "./prices"
import { Coverage, Evidence } from "./recall/scope"
import { useState } from "react"
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom"
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  CircleCheck,
  Clock3,
  FileSearch,
  Files,
  History,
  Layers,
  Mail,
  RotateCw,
  Scale,
  Sparkles,
  ThumbsUp,
  Undo2,
  X,
} from "lucide-react"
import { useApp, useLang, useQuery } from "./api"
import { Heading, Empty, Flag, FormFooter, Load, Modal, useSubmit, DetailList } from "./ui"
import { Card, Copy } from "./panels"
import { CustomerField, ReviewFields } from "./editor"
import { fields, money, sales, staff, stages, states, timestamp, type T } from "./labels"
import { nameOf, describe, fieldLabel, modeLabel, bases } from "./movement"
import { Confidence } from "./confidence"
import { ReviewOrigin } from "./metrics/followup-source"
import { OutcomeCard } from "./outcomes"
import { BillDecision } from "./outcomes/bills"
import { Prebill } from "./prebill"
import { ChangeCheck, useImpact } from "./outcomes/impact"
import { Handover } from "./outcomes/referrals"
import { MarginBridge } from "./margin"
import { BriefBadge } from "./studio"
import {
  blocks,
  strategies,
  origins,
  type Brief,
  type Choice,
  type Offer,
  type Strategy,
  planLink,
} from "./decisions"

function label(key: string, t: T, mode: string) {
  return fieldLabel(t, mode, key) || (fields[key] ? t(...fields[key]) : key)
}
function fieldValue(key: string, value: string, t: T) {
  return key === "stage" && stages[value] ? t(...stages[value]) : describe(t, key, value)
}

function ReliabilityBasis({ offers }: { offers: Offer[] }) {
  const { t } = useLang()
  const eligible = offers.filter((o) => o.eligible)
  if (!eligible.length) return null
  const known = eligible.filter((o) => o.performance.risk !== null).length
  return (
    <p className="hint risk-basis">
      {known === 0 ? (
        t(
          "可选方案都缺少历史样本，暂按时效、采购成本排序。无法判断哪家更准时。",
          "No comparable risk estimates. Sorted by transit time, then cost. Punctuality is unknown.",
        )
      ) : (
        <>
          {t(
            `${eligible.length} 项可选方案中 ${known} 项有风险估计。先按晚到风险由低到高排序，同等风险再比时效和采购成本。`,
            `Risk estimates for ${known} of ${eligible.length} eligible options. Lowest estimated late risk first, then transit time and cost.`,
          )}
          {known < eligible.length &&
            t("样本不足的方案单列在后，风险未知。", " Options with unknown risk follow.")}
        </>
      )}
    </p>
  )
}
function ProposalEvidence({ row }: { row: Brief }) {
  const { t } = useLang(),
    data = row.brief
  const facts = data.facts
  const src = data.source
  const target = row.kind === "job" ? "shipments" : "inbox"
  return (
    <div className="stack">
      <Card
        title={
          <>
            <FileSearch size={17} />
            {t("事实依据", "Evidence")}
          </>
        }
        actions={
          src && (
            <Link className="link" to={"/" + target + "/" + src.id}>
              {src.number} · v{src.version}
              <ArrowUpRight size={15} />
            </Link>
          )
        }
      >
        {data.customer && (
          <div className="brief-customer">
            <Link className="link" to={"/customers/" + data.customer.id}>
              {data.customer.name}
            </Link>
            <small>{data.customer.method && nameOf(t, origins, data.customer.method)}</small>
          </div>
        )}
        <TableNotes rows={data.table_notes} />
        {data.history_scope && <Coverage scope={data.history_scope} />}
        <dl className="evidence-fields">
          {Object.entries(facts).map(([key, value]) =>
            value != null && value !== "" ? (
              <div key={key}>
                <dt>{label(key, t, facts.mode)}</dt>
                <dd>
                  {key === "stage" && data.stage_label
                    ? t(...data.stage_label)
                    : fieldValue(key, String(value), t)}
                  <small>
                    {nameOf(t, origins, data.sources?.[key] || "source")}
                    {data.source &&
                      data.sheet_sources?.[key]?.map((entry) => (
                        <Link className="link" key={entry.digest} to={"/inbox/" + data.source?.id}>
                          {" "}
                          · {entry.source}
                        </Link>
                      ))}
                  </small>
                  {data.sources?.[key] === "memory" && data.memory?.suggestions[key] && (
                    <Evidence row={data.memory.suggestions[key]} />
                  )}
                  <ReadingDetails options={data.source_values?.[key]} />
                </dd>
              </div>
            ) : null,
          )}
        </dl>
        <ModelEvidence checks={data.model_checks} values={facts} />
        {data.changes && Object.keys(data.changes).length > 0 && (
          <div className="change-summary">
            <b>{t("核对后的变更", "Changes")}</b>
            {Object.entries(data.changes).map(([key, [before, after]]) => (
              <span key={key}>
                {label(key, t, facts.mode)} · {before ? fieldValue(key, before, t) : "—"} →{" "}
                {after ? fieldValue(key, after, t) : "—"}
              </span>
            ))}
          </div>
        )}
      </Card>
      {(row.instruction || src?.excerpt) && (
        <Card
          title={
            <>
              <Files size={17} />
              {t("原始内容", "Source")}
            </>
          }
        >
          {src?.latest && (
            <div className="change-summary">
              <b>
                {t("最新补件", "Latest reply")} · {src.latest.edition} · {src.latest.subject}
              </b>
              {src.latest.sender && <small>{src.latest.sender}</small>}
              <div className="prose source-excerpt">{src.latest.body}</div>
            </div>
          )}
          {src?.subject && <h3>{src.subject}</h3>}
          {src?.sender && <p className="hint">{src.sender}</p>}
          <div className="prose source-excerpt">
            {src?.excerpt}
            {src?.excerpt && row.instruction ? "\n\n" : ""}
            {row.instruction}
          </div>
          {data.reading && (
            <p className="hint">
              {t("模型解析", "Extracted by")} · {data.reading}
            </p>
          )}
        </Card>
      )}
      <Card
        title={
          <>
            <History size={17} />
            {t("决策记录", "Trace")}
          </>
        }
      >
        <DetailList
          items={[
            [t("提出", "Prepared"), row.author + " · " + timestamp(row.created_at)],
            [t("版本", "Engine"), data.engine],
            ...(row.reviewer && row.selected_at
              ? [
                  [t("处理", "Reviewed"), row.reviewer + " · " + timestamp(row.selected_at)] as [
                    string,
                    string,
                  ],
                ]
              : []),
            ...(row.rationale ? [[t("理由", "Reason"), row.rationale] as [string, string]] : []),
            ...(row.feedback ? [[t("反馈", "Notes"), row.feedback] as [string, string]] : []),
          ]}
        />
        <div className="actions">
          {row.previous && (
            <Link className="link" to={"/studio/" + row.previous}>
              {t("查看原方案", "Original")}
            </Link>
          )}
          {row.replacement_id && (
            <Link className="link" to={"/studio/" + row.replacement_id}>
              {row.state === "done" ? t("查看后续方案", "Next plan") : t("查看修订版", "Revision")}
              <ArrowRight size={14} />
            </Link>
          )}
        </div>
      </Card>
    </div>
  )
}
function Offers({
  row,
  selected,
  choose,
  edit,
}: {
  row: Brief
  selected: string
  choose: (key: string) => void
  edit: boolean
}) {
  const { t, lang } = useLang()
  const data = row.brief
  const questions = data.questions?.[lang]
  const options = data.offers || []
  const objective = data.objective!
  const currency = [...new Set(options.map((v) => v.currency))]
  const learning = objective.learning
  return (
    <>
      <Card
        title={
          <>
            <Scale size={18} />
            {t("服务方案", "Compare options")}
          </>
        }
        actions={<span className="policy-tag">{nameOf(t, strategies, objective.strategy)}</span>}
      >
        <div className="stack">
          <div className="selection-logic">
            <div>
              {t("选择依据", "Selection")} · {nameOf(t, origins, objective.source)}{" "}
              {objective.signals.join(" / ")}{" "}
              {objective.source === "history" && !learning && objective.history?.examples.join(" / ")}
            </div>
            {objective.source === "ambiguous" && (
              <Flag danger>
                {t(
                  "识别到否定或冲突的要求，未套用历史偏好。请明确策略后重算，或填写核实依据。",
                  "Conflicting or negative instructions. Prior preferences were skipped. Set a strategy and replan or explain your verification.",
                )}
              </Flag>
            )}
            {row.inputs.use_history === false && (
              <small>{t("本次未参考客户历史。", "Customer history was skipped.")}</small>
            )}
            {learning && (
              <details className="plan-learning">
                <summary>
                  {learning.strategy
                    ? nameOf(t, strategies, learning.strategy)
                    : t("偏好依据不足", "Inconclusive history")}{" "}
                  ·{" "}
                  {learning.samples
                    ? `${learning.support}/${learning.samples}`
                    : t("无可比样本", "No comparable cases")}{" "}
                  ·{" "}
                  {learning.basis === "arrival"
                    ? t("实际到达", "Recorded arrivals")
                    : learning.basis === "mixed"
                      ? t("到达与反馈", "Arrivals and feedback")
                      : t("反馈", "Feedback")}
                </summary>
                <p>
                  {t(
                    `近 ${learning.window} 天最多核对 ${learning.limit} 条明确选择的同类案例。至少 ${learning.minimum} 票支持、占比达到 ${learning.threshold}% 才引用。达到两票实际到达后，只看有到达凭据的案例。`,
                    `Up to ${learning.limit} comparable explicit choices in ${learning.window} days. Requires ${learning.minimum}+ supporting jobs and ${learning.threshold}% agreement. From two actual arrivals, only cases with arrival records count.`,
                  )}
                </p>
                <div>
                  {learning.votes && Object.keys(learning.votes).length > 0 && (
                    <div>
                      {t("支持票", "Support")} ·{" "}
                      {Object.entries(learning.votes)
                        .map(([key, n]) => nameOf(t, strategies, key) + " " + n)
                        .join(" · ")}
                    </div>
                  )}
                  {t("实际到达", "Arrivals")} {learning.observed} · {t("其中迟到", "Late")}{" "}
                  {learning.late}
                  {learning.withheld !== undefined && (
                    <>
                      {" "}
                      · {t("准时但未支持", "On time without support")} {learning.withheld}
                    </>
                  )}
                </div>
                <div>
                  {t("仅据反馈支持", "Supported by feedback only")} {learning.confirmed}
                  {learning.adverse !== undefined && (
                    <>
                      {" "}
                      · {t("反馈不支持", "Not supported by feedback")} {learning.adverse}
                    </>
                  )}
                  {" · "}
                  {t("未纳入", "Excluded")} {learning.excluded}
                </div>
                {learning.adverse !== undefined && (
                  <p>
                    {t(
                      "迟到和准时但被否定的案例都计入分母。没有可比到达记录的反馈，只在到达样本不足时参与计算。",
                      "Late jobs and rejected on-time cases stay in the denominator. Feedback without comparable arrival evidence counts only when fewer than two arrivals are available.",
                    )}
                  </p>
                )}
                <div className="actions">
                  {learning.references.map((r) => (
                    <Link key={r.id} to={"/studio/" + r.id} className="link">
                      {r.number} <ArrowUpRight size={12} />
                    </Link>
                  ))}
                </div>
              </details>
            )}
            {data.start && (
              <div>
                {t("估算起点", "Plan from")} {data.start}{" "}
                {data.deadline && (
                  <>
                    · {t("最迟到达", "Arrive by")} {data.deadline}
                  </>
                )}
              </div>
            )}
            {objective.strategy === "balanced" && (
              <small>
                {t(
                  "在每个币种内，选择与最低成本和最短运输时间综合差距较小的方案。",
                  "Compare cost and transit against the best of each within a currency.",
                )}
              </small>
            )}
          </div>
          {!!data.block && (
            <Flag danger={!!data.conflicts?.length}>
              {data.block === "conflict" && !row.enquiry ? (
                <>
                  {t(
                    "原文有不同取值。打开「修订并重算」，逐项选择或填写核实值后再比价。",
                    "The text contains conflicting values. Use Revise plan to choose or enter verified values before pricing.",
                  )}
                  <ReadingChoices keys={data.conflicts} proof={data.source_values} values={data.facts} />
                </>
              ) : (
                nameOf(t, blocks, data.block)
              )}
              {data.missing?.length ? (
                <div className="needs">
                  {data.missing.map((k) => (
                    <b key={k}>{label(k, t, data.facts.mode)}</b>
                  ))}
                </div>
              ) : null}
              {(data.conflicts?.length || data.block === "amendment" || data.block === "loadsheet") &&
              row.enquiry ? (
                <Link className="link" to={"/inbox/" + row.enquiry}>
                  {" "}
                  {t("去复核", "Review")}
                </Link>
              ) : null}
              {data.block === "existing" && row.enquiry && (
                <Link className="link" to={"/inbox/" + row.enquiry}>
                  {" "}
                  {t("查看委托", "Enquiry")}
                </Link>
              )}
              {data.block === "rates" && (
                <Link to="/rates" className="link">
                  {" "}
                  {t("运价中心", "Rates")}
                </Link>
              )}
              {data.task && (
                <Link className="link" to={"/tasks/" + data.task.id}>
                  {" "}
                  {data.task.number}
                </Link>
              )}
            </Flag>
          )}
          {questions && (
            <div className="question-draft">
              <div>
                <strong>{t("补件询问草稿 · 未发送", "Request for details · Unsent")}</strong>
                <Copy value={questions} />
              </div>
              <p className="prose">{questions}</p>
            </div>
          )}
          {edit && options.filter((o) => o.recommended).length > 1 && (
            <Flag>
              {t(
                "各币种分别推荐，未按汇率换算。请先选择客户接受的币种和承运方案。",
                "Suggestions are ranked within each currency. No exchange rate was applied. Choose a currency and service agreed with the customer.",
              )}
            </Flag>
          )}
          {currency.map((code) => (
            <div className="offer-list" key={code}>
              <h3>
                {code} ·{" "}
                {options.some((o) => o.currency === code && o.services?.length)
                  ? t("运费及约定服务", "Freight and required services")
                  : t("基础运费", "Base freight")}
              </h3>
              {objective.strategy === "reliability" && (
                <ReliabilityBasis offers={options.filter((o) => o.currency === code)} />
              )}
              {options
                .filter((opt) => opt.currency === code)
                .map((opt) => {
                  const active = selected === opt.key
                  return (
                    <div
                      key={opt.key}
                      className={
                        "offer-option" + (active ? " picked" : "") + (opt.eligible ? "" : " excluded")
                      }
                    >
                      <button
                        disabled={!opt.eligible || !edit}
                        onClick={() => choose(opt.key)}
                        aria-pressed={active}
                      >
                        <span className="offer-pick">{active && <Check size={13} />}</span>
                        <span>
                          <strong>{opt.carrier}</strong>
                          <small>
                            {opt.days} {t("天", "days")} · {opt.arrival}
                            {objective.strategy === "reliability" && (
                              <>
                                <br />
                                {opt.performance.risk === null
                                  ? t("风险未知", "Unknown risk")
                                  : t("晚到风险 ", "Late risk ") + opt.performance.risk + "%"}
                              </>
                            )}
                            {opt.contract && (
                              <>
                                <br />
                                {opt.contract.number} · {t("余", "Free")} {opt.contract.remaining} /{" "}
                                {t("需", "Need")} {opt.contract.amount}
                              </>
                            )}
                          </small>
                        </span>
                        <span>
                          <small>{t("采购成本", "Buy")}</small>
                          <b>{money(opt.buy, opt.currency)}</b>
                        </span>
                        <span>
                          <small>{t("拟报价", "Sell")}</small>
                          <b>{money(opt.sell, opt.currency)}</b>
                        </span>
                        <span>
                          <small>{t("预计毛利", "Margin")}</small>
                          <b>{money(opt.margin, opt.currency)}</b>
                        </span>
                        <span className="offer-flag">
                          {opt.recommended
                            ? t("建议", "Suggested")
                            : !opt.eligible
                              ? opt.contract && !opt.contract.capacity_ok
                                ? t("余量不足", "No space")
                                : opt.contract && !opt.contract.within
                                  ? t("期外", "Outside window")
                                  : t("超时", "Too late")
                              : opt.frontier
                                ? t("可选", "Viable")
                                : t("备选", "Alternate")}
                        </span>
                      </button>
                      {active && <OfferDetail value={opt} />}
                    </div>
                  )
                })}
            </div>
          ))}
          {(data.unrated || 0) > 0 && (
            <p className="hint">
              {t("未计入的费率", "Rates without a calculation")} · {data.unrated}{" "}
              {data.alternatives_missing?.map((k) => label(k, t, data.facts.mode)).join(" / ")}
            </p>
          )}
          {!!options.length && (
            <p className="hint">
              {t(
                "按已登记价表、所列附加费和班次推算。成交时复核并占用合同配额，实际舱位和交期以承运回执为准。",
                "Includes listed services. Contract space is rechecked at conversion. Confirm actual schedules and space with the carrier.",
              )}
            </p>
          )}
        </div>
      </Card>
    </>
  )
}
function OfferDetail({ value: o }: { value: Offer }) {
  const { t } = useLang()
  return (
    <div className="offer-evidence">
      <div>
        <Link className="link" to={"/rates/" + o.rate_id}>
          {o.number} · v{o.version} <ArrowUpRight size={13} />
        </Link>{" "}
        · {t("有效至", "Valid through")} {o.valid_until}
      </div>
      <div>
        {nameOf(t, bases, o.basis)} × {Number(o.units)} · {o.rated && t("基础价", "Base")} {o.currency}{" "}
        {o.unit_buy} / {o.unit_sell}
        {o.basis === "chargeable" && (
          <>
            {" "}
            · {t("折重除数", "Divisor")} {o.divisor}
          </>
        )}
        {["chargeable", "kg", "wm", "cbm"].includes(o.basis) && (
          <>
            {" "}
            · {t("进位", "Increment")} {Number(o.increment)}
          </>
        )}
        {Number(o.minimum_buy) + Number(o.minimum_sell) > 0 && (
          <>
            {" "}
            · {t("最低收费", "Minimum")} {o.minimum_buy} / {o.minimum_sell}
          </>
        )}
      </div>
      <WeightApplied data={o.rated} currency={o.currency} />
      {o.services?.map((s, i) => (
        <div key={i}>
          {s.item} × {Number(s.units)} · {o.currency} {s.buy} / {s.sell}
        </div>
      ))}
      {o.contract && (
        <>
          <div>
            <Link className="link" to={"/work/quotas/" + o.contract.quota}>
              {o.contract.number} · v{o.contract.revision}
            </Link>
            {" · "}
            {nameOf(t, bases, o.contract.measure)} · {t("占用后预计剩余", "Projected free")}{" "}
            {o.contract.after}
            {o.contract.latest && (
              <>
                {" · "}
                {t("最晚备货", "Latest ready")} {o.contract.latest}
              </>
            )}
          </div>
          {o.contract.schedule.map((s, i) => (
            <div key={i}>
              {s.service} · {s.origin} {s.depart} → {s.destination} {s.arrive} · {s.calendar}
            </div>
          ))}
        </>
      )}
      <div>
        {t("与最低成本相差", "Above cheapest")} {o.currency} {o.extra_cost} ·{" "}
        {t("比最快慢", "Beyond fastest")} {o.extra_days} {t("天", "days")}
      </div>
      <Confidence value={o.performance} />
    </div>
  )
}

function JobActions({
  row,
  selected,
  choose,
  edit,
}: {
  row: Brief
  selected: string
  choose: (key: string) => void
  edit: boolean
}) {
  const { t, lang } = useLang()
  const { members } = useApp()
  const data = row.brief
  return (
    <>
      <Card
        title={
          <>
            <RouteSummary />
            {row.inputs.profit_currency
              ? t("毛利复核", "Margin review")
              : t("单票评估", "Job assessment")}
          </>
        }
        actions={
          <Link
            className="link"
            to={
              "/shipments/" +
              row.shipment +
              (row.inputs.profit_currency ? "?tab=results&currency=" + row.inputs.profit_currency : "")
            }
          >
            {row.inputs.profit_currency
              ? t("核对当前毛利", "Check current profit")
              : t("打开单票", "Open job")}
            <ArrowUpRight size={14} />
          </Link>
        }
      >
        {row.inputs.followup_origin && <ReviewOrigin value={row.inputs.followup_origin} />}
        <div className="prose">{data.summary}</div>
        {data.margin && <MarginBridge value={data.margin} snapshot />}
        {data.performance && <Confidence value={data.performance} job />}
      </Card>
      <Card
        title={
          <>
            <Layers size={17} />
            {t("下一步", "Suggested actions")}
          </>
        }
      >
        <div className="plan-action-list">
          {!data.actions.length && <Empty>{nameOf(t, blocks, data.block)}</Empty>}
          {data.actions.map((choice) =>
            choice.task ? (
              <Link key={choice.key} className="link" to={"/tasks/" + choice.task}>
                {choice.title && t(...choice.title)} · {t("查看已有任务", "Existing task")}
                <ArrowUpRight size={14} />
              </Link>
            ) : (
              <button
                key={choice.key}
                className={selected === choice.key ? "chosen" : ""}
                aria-pressed={selected === choice.key}
                onClick={() => choose(choice.key)}
                disabled={!edit}
              >
                <span>
                  <strong>{choice.title?.[lang === "zh" ? 0 : 1]}</strong>
                  <small>{choice.notes}</small>
                </span>
                <span>
                  {members.find((m) => m.id === choice.owner)?.name || t("执行人", "Reviewer")} ·{" "}
                  {choice.due_on}
                </span>
              </button>
            ),
          )}
        </div>
      </Card>
      {data.draft && (
        <Card
          title={
            <>
              <Mail size={16} />
              {t("进度草稿 · 未发送", "Update · Unsent")}
            </>
          }
          actions={<Copy value={data.draft} />}
        >
          <div className="prose">{data.draft}</div>
        </Card>
      )}
    </>
  )
}

type Review = "reuse" | "execute" | "decline" | "replan" | "withdraw" | "useful" | "change"
function ReviewModal({
  row,
  op,
  choice,
  close,
}: {
  row: Brief
  op: Review
  choice?: Choice
  close: () => void
}) {
  const { t, lang } = useLang()
  const { api, refresh, notice } = useApp()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const b = row.brief
  const [values, change] = useState(b.facts || {})
  const [checked, record] = useState<Record<string, string>>({})
  const [customer, select] = useState<number | null>(row.customer)
  const [strategy, setPolicy] = useState<Strategy | "">(row.inputs.strategy || "")
  const [deadline, setDue] = useState(b.deadline || "")
  const title = {
    reuse: row.reuse_preference
      ? t("停止引用此案例", "Exclude example")
      : t("恢复引用此案例", "Allow example"),
    execute: t("确认行动", "Confirm action"),
    decline: t("不采纳", "Decline"),
    withdraw: t("撤回行动", "Withdraw"),
    replan: t("修订并重算", "Revise plan"),
    useful: t("确认建议有效", "Mark as useful"),
    change: t("说明改进意见", "Request changes"),
  }[op]
  const rating = ["change", "useful"].includes(op)
  const submit = useSubmit(async (form, key) => {
    const reason = String(form.get("reason") || "")
    const delta = Object.fromEntries(
      Object.entries(values).filter(([k, v]) => v !== b.facts?.[k] || checked[k] === v),
    )
    if (op === "replan" && row.kind === "quote") {
      const pending = Object.entries(b.model_checks ?? {}).find(
        ([k, v]) => v.decision === "review" && !(k in delta),
      )
      if (pending)
        throw Error(
          t("请先核实模型建议", "Resolve this suggestion first") +
            " · " +
            label(pending[0], t, values.mode),
        )
      if (!row.enquiry && b.conflicts?.some((k) => !values[k]?.trim()))
        throw Error(t("请逐项核对原文中的不同取值。", "Resolve each source difference."))
    }
    const payload =
      op === "replan"
        ? {
            ...row.inputs,
            lang,
            reason,
            ...(row.kind === "quote"
              ? {
                  fields: { ...row.inputs.fields, ...delta },
                  strategy,
                  use_history: form.get("use_history") === "on",
                  ...(customer !== row.customer ? { customer } : {}),
                  ...(deadline !== (b.deadline || "") ? { deadline: deadline || null } : {}),
                }
              : {}),
          }
        : op === "reuse"
          ? { allow: !row.reuse_preference, reason }
          : rating
            ? { outcome: op, feedback: reason }
            : { choice: choice?.key, reason }
    const next = await api<Brief>("briefs/" + row.id + "/" + (rating ? "feedback" : op), {
      data: payload,
      key,
      version: row.version,
    })
    refresh()
    notice(t("处理结果已记录", "Recorded"))
    close()
    if (next.id !== row.id)
      navigate(planLink("/studio/" + next.id, row.kind === "job" ? params.get("follow") : null))
  })
  const required =
    op === "execute"
      ? !choice?.recommended || (choice.type === "quote" && b.objective?.source === "ambiguous")
      : op !== "useful" && op !== "replan"
  const offer = b.offers?.find((o) => o.key === choice?.key)
  return (
    <Modal title={title} close={close} size={op === "replan" ? "large" : ""} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <p className="hint">
            {row.number} · {row.title}
          </p>
          {op === "execute" && (
            <>
              <Flag>
                {row.inputs.profit_currency
                  ? t(
                      "确认后会给你建立内部核对任务。原费用、账单及客户沟通均保持不变。",
                      "Create an internal review task for yourself. No changes to charges, bills or client messages.",
                    )
                  : choice?.type === "quote"
                    ? t(
                        "核实当前委托并生成一份待审批报价，不会发送或订舱。",
                        "Verify this enquiry and create a draft for review. No booking or delivery to the customer.",
                      )
                    : choice?.type === "collect"
                      ? t(
                          "保留来件并建立内部跟进任务。",
                          "Save the enquiry and create an internal follow-up.",
                        )
                      : t(
                          "建立一条内部任务，不会改变运输节点或发信。",
                          "Create a follow-up. No milestone updates or outgoing mail.",
                        )}
              </Flag>
              {offer && (
                <DetailList
                  items={[
                    [t("承运人", "Carrier"), offer.carrier],
                    [t("预计到达", "Expected arrival"), offer.arrival],
                    [t("采购成本", "Buy"), offer.currency + " " + money(offer.buy, offer.currency)],
                    [t("报价", "Quote"), offer.currency + " " + money(offer.sell, offer.currency)],
                    [
                      t("预计毛利", "Margin"),
                      offer.currency + " " + money(offer.margin, offer.currency),
                    ],
                    [t("运价", "Rate"), offer.number],
                  ]}
                />
              )}
              {choice?.title && <b>{t(...choice.title)}</b>}
            </>
          )}
          {op === "withdraw" && (
            <Flag danger>
              {t(
                "原始委托和处理历史将保留。只能作废未变更的报价草稿或关闭未变更的跟进任务。",
                "Retain the source and history. Only an untouched draft or follow-up may be withdrawn.",
              )}
            </Flag>
          )}
          {op === "replan" && (
            <>
              <Flag>
                {t(
                  "重查最新依据并保存新版本。原方案保留供复核。",
                  "Refresh the evidence and keep the previous version.",
                )}
              </Flag>
              {row.kind === "quote" && (
                <>
                  <div className="form-grid">
                    <label>
                      {t("选择策略", "Strategy")}
                      <select
                        value={strategy}
                        onChange={(e) => setPolicy(e.target.value as Strategy | "")}
                      >
                        <option value="">{t("按业务目标", "Infer objective")}</option>
                        {Object.keys(strategies).map((k) => (
                          <option value={k} key={k}>
                            {nameOf(t, strategies, k)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      {t("最迟到达", "Arrival deadline")}
                      <input
                        type="date"
                        name="deadline"
                        value={deadline}
                        onChange={(e) => setDue(e.target.value)}
                      />
                    </label>
                  </div>
                  <label className="check">
                    <input
                      type="checkbox"
                      name="use_history"
                      defaultChecked={row.inputs.use_history !== false}
                    />
                    {t("参考客户历史", "Use customer history")}
                  </label>
                  <CustomerField value={customer} update={select} />
                  {!row.enquiry && !!b.conflicts?.length && (
                    <>
                      <h3>{t("核对原文取值", "Resolve source values")}</h3>
                      <p className="hint">
                        {t(
                          "可点选原文中的候选，或在下方填写核实后的值。",
                          "Pick a value below or enter your verified value in the fields. Continue when every conflict is resolved.",
                        )}
                      </p>
                      <ReadingChoices
                        keys={b.conflicts}
                        proof={b.source_values}
                        values={values}
                        change={change}
                      />
                    </>
                  )}
                  <ModelEvidence
                    checks={b.model_checks}
                    values={values}
                    selected={checked}
                    pick={(k, v) => {
                      record({ ...checked, [k]: v })
                      change({ ...values, [k]: v })
                    }}
                  />
                  <ReviewFields mail data={values} change={change} />
                </>
              )}
            </>
          )}
          {op === "reuse" && (
            <p>
              {t(
                "仅影响后续客户偏好计算。原有业务和历史建议均保留。",
                "Affects future preference calculations. Existing business records and earlier plans are preserved.",
              )}
            </p>
          )}
          {op === "useful" && row.quote && row.inputs.strategy && (
            <p>
              {t(
                "经验证的明确偏好可用于同客户、同线路和同货类的后续排序。",
                "Explicit preferences inform similar future enquiries for this customer.",
              )}
            </p>
          )}
          <label>
            {required ? t("请填写理由", "Reason required") : t("补充说明（可选）", "Note (optional)")}
            <textarea
              name="reason"
              required={required}
              rows={2}
              maxLength={op === "withdraw" ? 300 : 600}
            />
          </label>
        </div>
        <FormFooter
          close={close}
          busy={submit.busy}
          error={submit.error}
          submit={t("确认", "Confirm")}
          danger={op === "withdraw" || op === "decline"}
        />
      </form>
    </Modal>
  )
}

function Decision({ row, focus }: { row: Brief; focus?: string | null }) {
  const { workspace } = useApp()
  const { t } = useLang()
  const [review, show] = useState<Review>()
  const data = row.brief
  const target = row.kind === "job" && row.state === "review" ? focus : null
  const proposed = data.actions.filter((r) => (target ? r.code === target : r.recommended))
  const requested = proposed.length === 1 ? proposed[0] : undefined
  const [selected, choose] = useState(row.action || requested?.key || "")
  const choice = data.actions.find((r) => r.key === selected)
  const can = staff.includes(workspace.role),
    edit = row.state === "review" && can && row.assignment.can_act
  const check = useImpact(row, can && row.kind !== "bill")
  const live = check.data?.status === "current" && check.data.version === row.version && !check.loading
  const hasOutput = !!row.quote || !!row.task
  return (
    <>
      <Heading
        back="/studio"
        title={
          <>
            {row.number} <BriefBadge row={row} />
          </>
        }
        subtitle={row.title}
        actions={
          edit && (
            <>
              <button className="btn" onClick={() => show("decline")}>
                <X size={15} />
                {t("不采纳", "Decline")}
              </button>
              {row.kind !== "bill" && row.kind !== "prebill" && row.assignment.can_revise && (
                <button className="btn" onClick={() => show("replan")}>
                  <RotateCw size={15} />
                  {t("修订并重算", "Revise plan")}
                </button>
              )}
            </>
          )
        }
      />
      {row.kind === "prebill" ? (
        <Prebill row={row} check={check} review={show} />
      ) : row.kind === "bill" ? (
        <BillDecision row={row} review={show} />
      ) : (
        <div className="workbench brief-inspect">
          <div className="stack">
            <section className="plan-result">
              <div className="plan-mark">
                <Sparkles size={17} />
                {row.kind === "job" ? t("运输跟进", "Follow-up") : t("委托研判", "Freight enquiry")}
              </div>
              <div className="plan-goal">
                <h2>
                  {data.facts.origin || "—"} <ArrowRight size={19} /> {data.facts.destination || "—"}
                </h2>
                <span>
                  {modeLabel(t, {
                    mode: data.facts.mode || "—",
                    direction: data.facts.direction || "—",
                  })}
                </span>
              </div>
              <p>
                {[
                  data.facts.goods,
                  data.facts.quantity && data.facts.equipment
                    ? data.facts.quantity + " × " + data.facts.equipment
                    : "",
                  data.facts.weight ? Number(data.facts.weight) + " kg" : "",
                  data.facts.volume ? Number(data.facts.volume) + " m³" : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </section>
            <ChangeCheck row={row} check={check} />
            <Handover row={row} />
            {hasOutput && (
              <Card
                title={
                  <>
                    <CircleCheck size={18} />
                    {t("执行结果", "Result")}
                  </>
                }
              >
                <div className="stack">
                  <div className="actions">
                    {row.enquiry && (
                      <Link className="btn" to={"/inbox/" + row.enquiry}>
                        {t("查看委托", "Enquiry")}
                      </Link>
                    )}
                    {row.quote && (
                      <Link className="btn primary" to={"/quotes/" + row.quote}>
                        {row.quote_number} · {t(...states[row.quote_state])}
                        <ArrowRight size={15} />
                      </Link>
                    )}
                    {row.task && (
                      <Link className="btn primary" to={"/tasks/" + row.task}>
                        {row.task_number} ·{" "}
                        {row.state === "withdrawn"
                          ? t("已撤回", "Withdrawn")
                          : row.task_complete
                            ? t("已完成", "Done")
                            : t("跟进中", "Open")}
                        <ArrowRight size={15} />
                      </Link>
                    )}
                  </div>
                  {row.state === "done" && !row.outcome && can && (
                    <div className="actions">
                      <button className="btn" onClick={() => show("useful")}>
                        <ThumbsUp size={15} />
                        {t("建议有效", "Useful")}
                      </button>
                      <button className="btn" onClick={() => show("change")}>
                        {t("需要改进", "Needs work")}
                      </button>
                      {!row.replacement_id &&
                        !row.assessed &&
                        (row.quote_state === "draft" || (row.task && !row.task_complete)) && (
                          <button className="plain negative" onClick={() => show("withdraw")}>
                            <Undo2 size={14} />
                            {t("撤回行动", "Withdraw")}
                          </button>
                        )}
                    </div>
                  )}
                  {row.state === "done" &&
                    row.quote &&
                    row.inputs.strategy &&
                    sales.includes(workspace.role) && (
                      <button className="plain link" onClick={() => show("reuse")}>
                        {row.reuse_preference
                          ? t("停止引用此案例", "Exclude example")
                          : t("恢复引用此案例", "Allow example")}
                      </button>
                    )}
                  {row.outcome && (
                    <p className="hint">
                      {row.outcome === "useful"
                        ? t("已标为有效", "Marked useful")
                        : t("已记录改进意见", "Feedback noted")}
                    </p>
                  )}
                </div>
              </Card>
            )}
            {hasOutput && <OutcomeCard id={row.id} version={row.version} />}
            {target && !requested && !choice && (
              <Flag danger>
                {t(
                  "该批次的跟进条件已变化，请核对当前凭据。未替你选择其他行动。",
                  "The check for this batch has changed. Verify the latest evidence before choosing another action.",
                )}
              </Flag>
            )}
            {row.kind === "quote" ? (
              <Offers row={row} selected={selected} choose={choose} edit={edit} />
            ) : (
              <JobActions row={row} selected={selected} choose={choose} edit={edit} />
            )}
            {edit && live && choice && !choice.task && (
              <div className="plan-execute">
                <div>
                  <b>
                    {choice.type === "quote"
                      ? t("核实委托 → 报价草稿", "Verify → Draft quote")
                      : t("创建内部跟进", "Create internal task")}
                  </b>
                  <small>{t("待你确认 · 不自动外发", "Review required · No automatic sending")}</small>
                </div>
                <button className="btn primary" onClick={() => show("execute")}>
                  {choice.type === "quote"
                    ? t("生成待审报价", "Prepare quote")
                    : t("建立跟进任务", "Create follow-up")}
                  <ArrowRight size={16} />
                </button>
              </div>
            )}
          </div>
          <ProposalEvidence row={row} />
        </div>
      )}
      {review && <ReviewModal op={review} row={row} choice={choice} close={() => show(undefined)} />}
    </>
  )
}
function RouteSummary() {
  return <Clock3 size={18} />
}
export default function BriefView() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const focus = params.get("follow")
  const result = useQuery<Brief>("briefs/" + id)
  return result.data ? (
    <Decision
      row={result.data}
      focus={focus}
      key={result.data.id + "-" + result.data.version + "-" + focus}
    />
  ) : (
    <Load {...result} />
  )
}
