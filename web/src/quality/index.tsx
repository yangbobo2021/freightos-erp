// SPDX-FileCopyrightText: 2026 yangbobo2021
import { Link, useSearchParams } from "react-router-dom"
import { ArrowUpRight, Activity, Timer, Sparkles, ChartNoAxesCombined } from "lucide-react"
import { useLang, useQuery } from "../api"
import { Heading, Load, Pager } from "../ui"
import { Card } from "../panels"
import { day, timestamp } from "../labels"
import type { Pair } from "../companion/types"
import "./quality.css"

type Fraction = { value: string | null; n: number; total: number }
type Timing = { manual: number; assisted: number; minutes: number }
type Usage = {
  requested: string
  served?: string
  status: Record<string, number>
  total: number
  latency: { n: number; p50_ms?: number; p95_ms?: number }
  tokens: { n: number; input?: number; output?: number }
  priced: number
  uncosted: number
  estimates: { currency: string; amount: string; edition: string }[]
}
type Report = {
  training: boolean
  zone: string
  as_of: string
  start: string
  end: string
  turns: number
  degraded: number
  expired: number
  usage: Usage[]
  outcomes: {
    proposed: number
    adoption: Fraction
    conversion: Fraction
    on_time: Fraction
    settled: Fraction
    completion: Fraction
    met: Fraction
  }
  actions: { channel: string; total: number; executed: number; cancelled: number; proposed: number }[]
  effort: Timing & {
    count: number
    mean_minutes?: string
    entries: number
    voided: number
    page: number
    steps: Array<Timing & { title: Pair }>
    rows: Array<Timing & { id: number; number: string; entries: number }>
  }
}
const measures: Record<Exclude<keyof Report["outcomes"], "proposed">, Pair> = {
  adoption: ["原建议采纳率", "Adoption"],
  conversion: ["报价成交率", "Conversion"],
  on_time: ["承诺到达达成率", "On-time arrival"],
  settled: ["费用全部核销", "Settled jobs"],
  completion: ["跟进任务办结率", "Task completion"],
  met: ["主管复盘达标率", "Met expectations"],
}
const channels: Record<string, Pair> = {
  ai: ["助手", "Assistant"],
  human: ["界面", "Interactive"],
  workflow: ["工作流", "Workflow"],
  api: ["外部接口", "API"],
}
function Outcomes({ data }: { data: Report }) {
  const { t } = useLang()
  const { outcomes } = data
  return (
    <Card
      title={
        <>
          <ChartNoAxesCombined size={16} /> {t("方案与实际结果", "Recommendations & outcomes")}
        </>
      }
      actions={
        <Link
          className="plain link"
          to={"/analytics?report=advice&from_on=" + data.start + "&through=" + data.end}
        >
          {t("逐版核对", "Review decisions")}
          <ArrowUpRight size={14} />
        </Link>
      }
    >
      <p>
        {t("按方案提出日，共 ", "By proposal date · ")}
        {outcomes.proposed}
        {t(
          " 版。仅计有明确推荐且已处理的版本，含改选、未采纳及撤回。",
          " versions. Adoption covers decided recommendations, including overrides, declines and withdrawals.",
        )}
      </p>
      <div className="q-measures">
        {(Object.keys(measures) as (keyof typeof measures)[]).map((k) => {
          const v = outcomes[k]
          return (
            <div key={k}>
              <span>{t(...measures[k])}</span>
              <strong>{v.value != null ? v.value + "%" : "—"}</strong>
              <div className="q-track">
                <i style={{ width: (v.value || 0) + "%" }} />
              </div>
              <small>{v.total ? v.n + " / " + v.total : t("暂无有效样本", "No eligible samples")}</small>
            </div>
          )
        })}
      </div>
      <small>
        {t(
          "成交、到达和核销追踪本版产生的报价。样本范围不同，不能由此推断助手的因果收益。",
          "Conversion, arrival and settlement follow each version’s own quote. Eligible samples differ. These are observed outcomes, without causal attribution.",
        )}
      </small>
    </Card>
  )
}
function Effort({ data, page }: { data: Report; page: (n: number) => void }) {
  const { t } = useLang(),
    e = data.effort
  return (
    <Card
      title={
        <>
          <Timer size={16} /> {t("每票人工投入", "Active time per shipment")}
        </>
      }
    >
      <p>
        {t(
          "按实际办理日计算，分母是期间有有效填报的单票。",
          "By work date, divided by shipments with active entries.",
        )}
      </p>
      <div className="q-measures">
        <div>
          <span>{t("票均分钟", "Minutes / job")}</span>
          <strong>{e.mean_minutes || "—"}</strong>
          <small>
            {e.count} {t("票有记录", "jobs covered")}
          </small>
        </div>
        <div>
          <span>{t("填报总分钟", "Minutes reported")}</span>
          <strong>{e.minutes ?? "—"}</strong>
          <small>
            {e.entries} {t("条有效", "valid")} · {e.voided} {t("条已作废", "voided")}
          </small>
        </div>
        <div>
          <span>{t("助手参与 / 纯人工", "Assisted / manual")}</span>
          <strong>
            {e.assisted ?? "—"} / {e.manual ?? "—"}
          </strong>
          <small>{t("均为实报人工分钟", "Reported active minutes")}</small>
        </div>
      </div>
      {!!e.count && (
        <>
          <div className="q-steps">
            {e.steps.map((row) => (
              <div key={row.title[0]}>
                <span>{t(...row.title)}</span>
                <div className="q-track">
                  <i style={{ width: (100 * row.assisted) / e.minutes + "%" }} />
                  <i style={{ width: (100 * row.manual) / e.minutes + "%" }} />
                </div>
                <b>
                  {row.assisted} / {row.manual} min
                </b>
              </div>
            ))}
          </div>
          <details open>
            <summary>{t("按单票核对", "Review job records")}</summary>
            {e.rows.map((row) => (
              <div className="q-line" key={row.id}>
                <Link className="link" to={"/shipments/" + row.id + "?tab=results"}>
                  {row.number}
                </Link>
                <span>
                  {t("助手参与", "Assisted")} {row.assisted}
                </span>
                <span>
                  {t("纯人工", "Manual")} {row.manual}
                </span>
                <strong>{row.minutes} min</strong>
              </div>
            ))}
            {e.count > 25 && <Pager page={e.page} total={e.count} limit={25} onPage={page} />}
          </details>
        </>
      )}
      <small>
        {t(
          "在单票的业务结果中填报。没有记录时不推算人工时间或节约金额。",
          "Log time under job results. Missing observations are not treated as zero time or savings.",
        )}
      </small>
    </Card>
  )
}
function Calls({ data }: { data: Report }) {
  const { t } = useLang()
  return (
    <Card
      title={
        <>
          <Sparkles size={16} /> {t("授权模型调用", "Authorized model calls")}
        </>
      }
      actions={
        <Link
          className="plain link"
          to={"/analytics?report=modeluse&from_on=" + data.start + "&through=" + data.end}
        >
          {t("调用凭据", "Call receipts")}
          <ArrowUpRight size={14} />
        </Link>
      }
    >
      <p>
        {t(
          "按调用发起日和实际返回模型核对。成本按记录的用量与费率估算，结算以供应商账单为准。",
          "By request date and served model. Estimates use recorded usage and prices. Reconcile charges with the provider invoice.",
        )}
      </p>
      {data.usage.length === 0 && (
        <div className="q-none">
          {t("期间无授权模型调用记录。", "No authorized model attempts in this period.")}
        </div>
      )}
      {data.usage.map((x, i) => (
        <div className="q-usage" key={i}>
          <strong>
            {x.requested} · {x.served || t("无返回型号", "Served model unknown")}
          </strong>
          <div className="q-line">
            <b>
              {x.total} {t("次请求", "requests")}
            </b>
            <span>
              {t("返回通过", "Validated")} {x.status.returned || 0}
            </span>
            <span>
              {t("失败", "Failed")} {x.status.failed || 0}
            </span>
            <span>
              {t("资料或授权变化", "Superseded")} {(x.status.stale || 0) + (x.status.restricted || 0)}
            </span>
            <span>
              {t("待核对", "Pending")} {x.status.pending || 0}
            </span>
          </div>
          <div className="q-line">
            <span>{t("耗时", "Elapsed")} P50 / P95</span>
            <strong>
              {x.latency.p50_ms ?? "—"} / {x.latency.p95_ms ?? "—"} ms
            </strong>
            <small>n = {x.latency.n}</small>
          </div>
          <div className="q-line">
            <span>{t("输入 / 输出 token", "Input / output tokens")}</span>
            <strong>
              {x.tokens.input ?? "—"} / {x.tokens.output ?? "—"}
            </strong>
            <small>n = {x.tokens.n}</small>
          </div>
          <div className="q-line">
            <span>{t("预估成本", "Estimated cost")}</span>
            {x.estimates.length
              ? x.estimates.map((m) => (
                  <strong key={m.currency + m.edition}>
                    {m.currency} {m.amount} · {m.edition}
                  </strong>
                ))
              : "—"}
            <small>
              {t("缺少计价依据", "Uncosted")} {x.uncosted} / {x.total}
            </small>
          </div>
        </div>
      ))}
      <small>
        {t("另计持久对话", "Persistent answers")} {data.turns} ·{" "}
        {t("模型失败后转回本地", "Fell back to local rules")} {data.degraded}
      </small>
    </Card>
  )
}
export default function Quality() {
  const { t } = useLang()
  const [params, set] = useSearchParams()
  const report = useQuery<Report>("quality?" + params)
  const data = report.data
  return (
    <div className="q-page">
      <Heading
        title={t("AI 质量与成效", "AI quality & outcomes")}
        back="/studio"
        subtitle={
          data && (
            <>
              {data.zone} · {timestamp(data.as_of)} ·{" "}
              {data.training
                ? t("训练空间", "Training workspace")
                : t("本机构业务记录", "Office records")}
            </>
          )
        }
        actions={
          <form
            className="q-form"
            key={params.toString()}
            onSubmit={(e) => {
              e.preventDefault()
              const f = new FormData(e.currentTarget)
              set({ start: String(f.get("start")), end: String(f.get("end")) })
            }}
          >
            <label>
              {t("从", "From")}
              <input
                name="start"
                type="date"
                defaultValue={params.get("start") || day(-29)}
                max={day()}
                required
              />
            </label>
            <label>
              {t("至", "To")}
              <input
                name="end"
                type="date"
                defaultValue={params.get("end") || day()}
                max={day()}
                required
              />
            </label>
            <button className="btn">{t("查看期间", "Apply dates")}</button>
          </form>
        }
      />
      {!data ? (
        <Load error={report.error} retry={report.retry} />
      ) : (
        <div className="stack">
          <Outcomes data={data} />
          <div className="q-split">
            <Effort
              data={data}
              page={(n) => {
                const next = new URLSearchParams(params)
                next.set("page", String(n))
                set(next)
              }}
            />
            <div className="stack">
              <Card
                title={
                  <>
                    <Activity size={16} /> {t("操作确认与执行", "Action confirmations")}
                  </>
                }
              >
                <p>
                  {t(
                    "按提交预览日统计当前状态。已执行表示业务事务已提交，误执行须结合凭据及复核判定。",
                    "Current status by preview date. A committed action needs independent review before judging correctness.",
                  )}
                </p>
                {!data.actions.length && (
                  <div className="q-none">
                    {t("期间没有操作预览。", "No action previews in this period.")}
                  </div>
                )}
                {data.actions.map((x) => (
                  <div className="q-line" key={x.channel}>
                    <b>
                      {channels[x.channel] ? t(...channels[x.channel]) : x.channel} · {x.total}
                    </b>
                    <span>
                      {t("已执行", "Executed")} {x.executed}
                    </span>
                    <span>
                      {t("已撤销预览", "Cancelled")} {x.cancelled}
                    </span>
                    <span>
                      {t("未执行", "Open")} {x.proposed}
                    </span>
                  </div>
                ))}
                {!!data.expired && (
                  <small>
                    {t("未执行中已过期", "Expired among open previews")} {data.expired}
                  </small>
                )}
              </Card>
              <Calls data={data} />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
