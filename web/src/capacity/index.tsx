// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { Check, ChevronLeft, History, Sparkles, RefreshCcw } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { Flag, Heading, Load, Spinner, useSubmit } from "../ui"
import { money } from "../labels"
import { selectJob, strategies, type Backlog, type Line, type Packet, type Plan } from "./data"
import { Overview, Slice } from "./review"
import { Entry, Pool } from "./pick"
import "./capacity.css"

function Confirm({ packet }: { packet: Packet }) {
  const { t } = useLang(),
    { api, refresh, notice } = useApp()
  const go = useNavigate()
  const { summary: s, currency: c } = packet.proposal
  const action = useSubmit(async (form, key) => {
    const response = await api<{ number: string; link: string }>("capacity", {
      key,
      data: { ticket: packet.ticket, evidence: form.get("evidence"), checked: form.has("checked") },
    })
    refresh()
    notice(t("已登记配额预留 ", "Capacity reserved ") + response.number)
    go(response.link, { replace: true })
  })
  return (
    <form onSubmit={action.run} className="card cp-confirm">
      <header>
        <b>
          {t("确认占用", "Confirm allocation")} · {s.count}
          {t(" 票", " jobs")}
        </b>
        <span>
          {t("采购估算 ", "Est. buy ")}
          {c} {money(s.buy, c)}
        </span>
      </header>
      <p className="hint">
        {t(
          "只登记内部合同占用。订舱回执、供应商应付和客户账单须另行核对。",
          "Records internal capacity only. Verify bookings, payables and customer bills separately.",
        )}{" "}
        {t("方案有效期 ", "Valid for ")}
        {packet.valid_seconds / 60}
        {t(" 分钟。", " minutes.")}
      </p>
      <label>
        {t("占用依据", "Reservation evidence")}
        <input
          name="evidence"
          maxLength={300}
          required
          pattern={".*\\S.*"}
          placeholder={t(
            "输入已核对的协议、客户指令或授权编号",
            "Reference the verified agreement or instruction",
          )}
        />
      </label>
      <label className="check">
        <input name="checked" type="checkbox" required />
        {t("已核对协议、日期和占用依据。", "I checked the agreements, dates and evidence.")}
        {s.requested > s.count &&
          t(
            "本批仍有 " + (s.requested - s.count) + " 票未分配。",
            s.requested - s.count + " jobs remain unallocated.",
          )}
      </label>
      {action.error && <Flag danger>{action.error}</Flag>}
      <div className="cp-end">
        <button className="btn primary" disabled={action.busy}>
          {action.busy ? <Spinner /> : <Check size={16} />}
          {t("确认预留", "Reserve capacity")}
        </button>
      </div>
    </form>
  )
}

function Planner({ data, fromJob }: { data: Backlog; fromJob: boolean }) {
  const { t } = useLang()
  const { api, geography, workspace } = useApp()
  const [lines, setLines] = useState<Line[]>(() => (fromJob ? data.rows.map(selectJob) : []))
  const [policy, goal] = useState("cost")
  const [currency, setCurrency] = useState(data.currency)
  const currencies = [
    ...new Set([
      currency,
      ...data.currencies,
      workspace.base_currency,
      "USD",
      "EUR",
      "CNY",
      ...Object.keys(geography?.currencies || {}),
    ]),
  ]
  const [result, setResult] = useState<{ packet: Packet; key: string; prior?: Plan }>()
  const [review, setReview] = useState(false)
  const plan = result?.packet.proposal
  const payload = {
    currency,
    strategy: policy,
    jobs: lines.map((l) => ({
      shipment: l.job.id,
      version: l.job.version,
      priority: l.priority,
      deadline: l.deadline || null,
      skip: l.manual === "skip",
      pin: Number(l.manual) || null,
      reason: l.reason.trim(),
    })),
  }
  const signature = JSON.stringify(payload)
  const dirty = result?.key !== signature
  const action = useSubmit(async (_, key) => {
    const packet = await api<Packet>("capacity/preview", { data: payload, key })
    setResult({ packet, key: signature, prior: review ? plan : undefined })
    setReview(true)
    window.scrollTo(0, 0)
  })
  function edit(id: number, patch: Partial<Line>) {
    setLines((prev) => prev.map((l) => (l.job.id === id ? { ...l, ...patch } : l)))
  }
  function remove(id: number) {
    setLines((prev) => prev.filter((l) => l.job.id !== id))
  }
  const manual = lines.some((l) => l.manual)
  const submit = (
    <button className="btn primary" disabled={!lines.length || action.busy} type="submit">
      {action.busy ? <Spinner /> : review ? <RefreshCcw size={15} /> : <Sparkles size={15} />}
      {review ? t("重新计算", "Recalculate") : t("生成分配方案", "Compare contracts")}
    </button>
  )
  const back = () => {
    setReview(false)
    window.scrollTo(0, 0)
  }
  function clearOverrides() {
    setLines((rows) => rows.map((l) => ({ ...l, reason: "", manual: "" })))
  }
  return (
    <div className="cp-stack">
      <Heading
        back="/work/capacity-plans"
        title={
          review ? t("核对分配方案", "Check allocations") : t("智能承运分配", "Plan carrier capacity")
        }
        subtitle={
          review
            ? t(
                "展开承运人可查计费、班期与到达实绩。",
                "Expand a carrier to check pricing, dates and arrival history.",
              )
            : t(
                "合并考虑客户保障量、共享余量和每票交期。",
                "Allocate whole shipments across protected and shared space.",
              )
        }
        actions={
          <Link className="btn" to="/work/capacity-plans">
            <History size={15} />
            {t("分配记录", "History")}
          </Link>
        }
      />
      <form className="cp-stack" onSubmit={action.run} aria-busy={action.busy}>
        {review && result && plan ? (
          <>
            <div className="cp-top">
              <button type="button" className="plain" onClick={back} disabled={action.busy}>
                <ChevronLeft size={16} />
                {t("修改单票和目标", "Edit jobs and goal")}
              </button>
              {manual && (
                <button type="button" className="plain" disabled={action.busy} onClick={clearOverrides}>
                  {t("取消全部指定与暂缓", "Clear all overrides")}
                </button>
              )}
            </div>
            <div inert={action.busy} className="cp-stack">
              <Overview plan={plan} />
              {plan.rows.map((r) => (
                <Slice
                  key={r.id}
                  row={r}
                  prior={result.prior?.rows.find((x) => x.id === r.id)}
                  change={lines.find((l) => l.job.id === r.id)}
                  update={(v) => edit(r.id, v)}
                />
              ))}
            </div>
            <div className="cp-toolbar">
              <span role="status">
                {dirty
                  ? t("已调整，重新计算后才能预留。", "Choices changed. Recalculate to reserve.")
                  : t(
                      "指定协议或暂缓单票后，可重新计算其余分配。",
                      "Pin an agreement or defer a job and recalculate the rest.",
                    )}
              </span>
              {submit}
            </div>
          </>
        ) : (
          <>
            {fromJob && !data.rows.length && (
              <Flag>
                {t(
                  "原业务已占用配额或不在待分配范围，其他业务仍可选。",
                  "The original shipment is unavailable. Other shipments are still selectable.",
                )}
              </Flag>
            )}
            <section className="card cp-policy" inert={action.busy}>
              <label>
                {t("选路目标", "Goal")}
                <select value={policy} name="goal" onChange={(e) => goal(e.target.value)}>
                  {Object.entries(strategies).map(([key, label]) => (
                    <option key={key} value={key}>
                      {t(...label)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("采购币种", "Currency")}
                <select value={currency} name="currency" onChange={(e) => setCurrency(e.target.value)}>
                  {currencies.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </label>
              <div>
                <b>
                  {t(
                    "先保优先票，再尽量多分配整票。",
                    "Priority jobs first, then total shipment count.",
                  )}
                </b>
                <p className="hint">
                  {policy === "reliability"
                    ? t(
                        "先减少缺样本的方案，再比较历史到达风险。",
                        "Prefer documented services before minimising late risk.",
                      )
                    : policy === "cost"
                      ? t(
                          "含合同必收服务费，价格相同时比较时效。",
                          "Includes required fees. Faster delivery breaks cost ties.",
                        )
                      : t(
                          "缩短整批交付天数之和，同等时效比较采购额。",
                          "Minimise total lead days, then total buy.",
                        )}{" "}
                  {t("不同币种分开比较。", "Currencies stay separate.")}
                </p>
                {data.currencies.length > 0 && (
                  <p className="hint">
                    {t("有效协议价 ", "Active rates ")} · {data.currencies.join(" / ")}
                  </p>
                )}
              </div>
            </section>
            <div className="cp-select" inert={action.busy}>
              <Pool
                value={lines}
                limit={data.limit}
                toggle={(j) =>
                  lines.some((l) => l.job.id === j.id)
                    ? remove(j.id)
                    : setLines((old) => [...old, selectJob(j)])
                }
              />
              <div className="cp-selection card">
                <div className="cp-top">
                  <h3>
                    {t("本批单票", "Selected")} · {lines.length} / {data.limit}
                  </h3>
                  {lines.length > 0 && (
                    <button type="button" className="plain" onClick={() => setLines([])}>
                      {t("清空", "Clear")}
                    </button>
                  )}
                </div>
                {lines.length === 0 && (
                  <p>
                    {t(
                      "选择待订或已订且还没有配额的单票。可搜索不同客户并保留已选项。",
                      "Select jobs without a hold. Selections stay as you search for other customers.",
                    )}
                  </p>
                )}
                {lines.map((l) => (
                  <Entry
                    key={l.job.id}
                    value={l}
                    update={(patch) => edit(l.job.id, patch)}
                    remove={() => remove(l.job.id)}
                  />
                ))}
                {manual && (
                  <div className="cp-toolbar">
                    {t("保留了上次的人工选择。", "Previous overrides retained.")}
                    <button className="plain" type="button" onClick={clearOverrides}>
                      {t("清除限制", "Clear overrides")}
                    </button>
                  </div>
                )}
                <div className="cp-toolbar">
                  <span>{t("预览不占用配额。", "Previews hold no capacity.")}</span>
                  {submit}
                </div>
              </div>
            </div>
          </>
        )}
        {action.error && <Flag danger>{action.error}</Flag>}
      </form>
      {review && result && !dirty && !action.busy && !action.error && result.packet.ticket && (
        <Confirm key={result.packet.ticket} packet={result.packet} />
      )}
    </div>
  )
}

export default function Capacity() {
  const [params] = useSearchParams(),
    shipment = params.get("shipment")
  const initial = useQuery<Backlog>(
    shipment ? "capacity?shipment=" + encodeURIComponent(shipment) : "capacity",
  )
  if (!initial.data) return <Load error={initial.error} retry={initial.retry} />
  return <Planner data={initial.data} fromJob={!!shipment} />
}
