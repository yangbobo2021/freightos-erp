// SPDX-FileCopyrightText: 2026 yangbobo2021
import { owner as dutyOwner } from "./ownership/data"
import { PriorAccount } from "./opening/prior"
import { RelatedPlans } from "./outcomes/related"
import { PaperLocale, usePaperLanguage } from "./paper-language"
import { lazy, Suspense, useState } from "react"
import { FlightPlan, airNext } from "./air/plan"
import { SeaProgress, seaNext } from "./sea/plan"
import { FeeCheck, FinalCheck } from "./billing/feecheck"
import { Closeout } from "./closeout"
import { Readiness } from "./readiness"
import { useStrip, moveOnStrip } from "./navigation"
import { Commitment } from "./sales/journey"
import { RelatedWork } from "./work/related"
import { Prepare } from "./studio"
import { Notices } from "./notices"
import { Brokerage, brokerNext } from "./brokerage"
import { carrierNext } from "./carriage"
import { FreightPanel } from "./freight"
import { icons, stageName, waterMode, modeLabel, equipmentList } from "./movement"
import { commercial, finance, sales, staff, terminalStage, desk } from "./labels"
import { Link, useSearchParams } from "react-router-dom"
import {
  ArrowRight,
  Check,
  Plus,
  Anchor,
  Boxes,
  Sparkles,
  ChevronDown,
  Clock3,
  ArrowUpRight,
  FileCheck2,
} from "lucide-react"
import { useApp, useLang, useQuery } from "./api"
import { CreditStatus } from "./credit/status"
import type { Check as CreditCheck } from "./credit/data"
import { day, ops, leads, stages, writers, port, timestamp, type T } from "./labels"
import { Sources } from "./directory/picker"
import { Heading, Lane, DetailList, ObjectDetails, Status, Flag, Load } from "./ui"
import {
  Card,
  EditButton,
  See,
  Difference,
  RelatedCard,
  Sheet,
  PrintButton,
  type PanelProps,
} from "./panels"
import { Followups } from "./followups"
import { BalanceTable } from "./overview"
import { Related } from "./collection"
import type { Job } from "./types"

function steps(t: T, job: Job) {
  const sailing = waterMode(job.mode),
    inbound = job.direction === "import"
  const departure =
    job.mode === "air"
      ? t("确认起飞", "Record takeoff")
      : sailing
        ? t("确认开船", "Record departure")
        : t("确认启运", "Record departure")
  return {
    released: [
      t("目的地放行", "Destination release"),
      t("登记目的地或出境核验凭据。", "Record destination release evidence."),
    ],
    booked: inbound
      ? [
          t("确认预报", "Confirm pre-alert"),
          t("核对上游预报、主运单及预计到达时间。", "Verify pre-alert, master document and ETA."),
        ]
      : [
          t("确认订舱", "Confirm booking"),
          t(
            "先关联集运，再登记承运人给出的订舱确认号。",
            "Link a consolidation and record the carrier booking reference.",
          ),
        ],
    loaded: !job.requires_boxes
      ? [
          t("登记装载", "Load cargo"),
          t("核对货物件重和装载凭据。", "Verify quantities, weight and loading evidence."),
        ]
      : [
          t("登记装箱", "Record loading"),
          t(
            "核对品名、件数、毛重和在用柜数。",
            "Check commodity, packages, weight and active containers.",
          ),
        ],
    cleared: [
      t("登记放行", "Record clearance"),
      t(
        "核对已收到的放行凭据。此操作只登记结果。",
        "Check the release notice. This step only records the outcome.",
      ),
    ],
    departed: [
      departure,
      t("核对货物、运输单号和实际启运日期。", "Verify cargo, documents and actual departure."),
    ],
    arrived: !sailing
      ? [
          t("确认到达", "Record arrival"),
          t("核对各段交接与实际到达时间。", "Verify handovers and actual arrival."),
        ]
      : [
          t("确认到港", "Record arrival"),
          t("请以实际到港通知为准。", "Confirm the actual date against the arrival notice."),
        ],
    delivered: [
      t("登记签收", "Confirm delivery"),
      t("核对签收日期和收货凭据。", "Check delivery date and proof of receipt."),
    ],
    closed: [
      t("结案", "Close shipment"),
      t(
        "确认已还柜、完成任务、复核单证与核销费用。结案后将锁定这票业务。",
        "Release containers, resolve tasks, verify documents and settle charges. Closing locks this job.",
      ),
    ],
    cancelled: [
      t("取消业务", "Cancel shipment"),
      t(
        "会作废预估费用、释放在用柜并结束相关任务。请填写原因。",
        "Estimates will be voided, containers released and tasks closed. Enter a reason.",
      ),
    ],
  } as Record<string, string[]>
}

function Progress({ job }: { job: Job }) {
  const { t } = useLang()
  const sequence = job.itinerary
  const current = sequence.indexOf(job.stage)
  const progress = useStrip<HTMLOListElement>(job.id + "-" + job.stage + "-" + sequence.join("-"))
  if (job.stage === "cancelled")
    return (
      <Flag danger>
        {t("已取消", "Cancelled")} · {job.milestones.at(-1)?.evidence}
      </Flag>
    )
  return (
    <ol
      ref={progress.ref}
      className="job-progress"
      aria-label={t("运输进度", "Shipment progress")}
      tabIndex={progress.overflow ? 0 : undefined}
    >
      {sequence.map((stage, index) => {
        const milestone = job.milestones.find((m) => m.stage === stage)
        return (
          <li
            className={index === current ? "now" : index < current ? "past" : ""}
            key={stage}
            aria-current={index === current ? "step" : undefined}
          >
            <i>{index <= current ? <Check size={13} /> : index + 1}</i>
            <span>{stageName(t, stage, job) || t(...stages[stage])}</span>
            <small>
              {index === 0 ? timestamp(job.created_at).slice(0, 10) : milestone?.occurred_on}
            </small>
          </li>
        )
      })}
    </ol>
  )
}

const Arrival = lazy(() => import("./sales/arrival"))
function ArrivalLink({ job }: { job: Job }) {
  const {
    workspace: { role },
  } = useApp()
  const { t } = useLang()
  const [shown, show] = useState(false)
  if (!desk.includes(role) && role !== "auditor") return null
  return (
    <>
      <button type="button" className="plain link" onClick={() => show(true)}>
        {job.commitment?.requested ? t("核对来源", "Review sources") : t("到达要求", "Arrival target")}
      </button>
      {shown && (
        <Suspense fallback={<Load />}>
          <Arrival key={job.id} id={job.id} close={() => show(false)} />
        </Suspense>
      )}
    </>
  )
}

const JobProof = lazy(() => import("./jobproof"))
const JobResults = lazy(() => import("./jobresults"))
const SpacePlanner = lazy(() => import("./work/space"))
function Sailing({ job, canEdit }: { job: Job; canEdit: boolean }) {
  const { t, lang } = useLang(),
    { open, ports } = useApp()
  const [pick, select] = useState(false)
  const water =
    waterMode(job.mode) || (job.mode === "multimodal" && equipmentList("ocean").includes(job.equipment))
  const s = job.sailing
  const Icon = icons[job.mode]
  const start = () =>
    open({
      kind: "consols",
      initial: {
        origin: job.origin,
        destination: job.destination,
        mode: job.mode,
        direction: job.direction,
      },
      stay: true,
      onSave: (row) => open({ kind: "shipments", edit: { ...job, consol: row.id }, stay: true }),
    })
  return (
    <Card
      title={
        <>
          <Icon size={18} />
          {t("运输安排", "Transport plan")}
        </>
      }
      actions={
        s ? (
          <See kind="consols" id={s.id}>
            {s.number}
          </See>
        ) : (
          canEdit && (
            <>
              {(job.mode === "air" || water) && job.stage === "draft" && (
                <button className="btn ai tiny" onClick={() => select(true)}>
                  <Sparkles size={15} />
                  {water ? t("从委托预配", "Plan from job") : t("智能配舱", "Plan space")}
                </button>
              )}
              <button className="plain link" onClick={start}>
                <Plus size={15} />
                {t("新建集运", "Create consolidation")}
              </button>
            </>
          )
        )
      }
    >
      {pick && (
        <Suspense fallback={<p>{t("正在读取航线", "Loading route")}</p>}>
          <SpacePlanner job={job} close={() => select(false)} />
        </Suspense>
      )}
      <div className="voyage-line">
        {[
          [job.origin, job.air_plan ? job.air_plan.etd : s?.etd, "ETD"],
          [job.destination, job.air_plan ? job.air_plan.eta : s?.eta, "ETA"],
        ].map(([code, date, label]) => (
          <div key={label}>
            <small>{code}</small>
            <b>{port(ports, lang, code!)}</b>
            <span>
              {label} · {date || "—"}
            </span>
          </div>
        ))}
        <div className="voyage-icon">
          {waterMode(job.mode) ? <Anchor size={18} /> : <Icon size={18} />}
        </div>
      </div>
      {!job.commitment?.requested && <ArrivalLink job={job} />}
      {s ? (
        <>
          <FlightPlan job={job} />
          <SeaProgress job={job} />
          <ObjectDetails
            data={s}
            keys={job.air_plan ? ["carrier", "mbl"] : ["carrier", "cutoff", "vessel", "voyage", "mbl"]}
          />
        </>
      ) : (
        <p className="hint">
          {t(
            "尚未关联集运。编辑单票即可选用相同航线的集运。",
            "Select a matching consolidation when editing this shipment.",
          )}
        </p>
      )}
    </Card>
  )
}
function History({ job }: { job: Job }) {
  const { workspace } = useApp()
  const { t } = useLang()
  return (
    <Card
      title={
        <>
          <Clock3 size={17} />
          {t("节点记录", "Milestones")}
        </>
      }
    >
      <div className="timeline">
        {[...job.milestones].reverse().map((m) => (
          <div key={m.id}>
            <h3>
              {stageName(t, m.stage, job) || t(...stages[m.stage])}
              <small>{m.occurred_on}</small>
            </h3>
            <p>{m.evidence}</p>
            <small>
              {m.actor_name} · {timestamp(m.created_at)}
            </small>
          </div>
        ))}
        <div>
          <h3>
            {t("建立单票", "Created")}
            <small>{timestamp(job.created_at)}</small>
          </h3>
          {commercial.includes(workspace.role) && job.quote && (
            <See kind="quotes" id={job.quote}>
              {t("原始报价", "Source quote")}
            </See>
          )}
        </div>
      </div>
    </Card>
  )
}

export function JobView({ row: job, run }: PanelProps<Job>) {
  const paper = usePaperLanguage(job.number)
  const { t } = useLang(),
    {
      members,
      workspace: { role },
      ask,
    } = useApp()
  const [params, setParams] = useSearchParams()
  const next = job.itinerary[job.itinerary.indexOf(job.stage) + 1]
  const options = steps(t, job)
  const open = !terminalStage(job.stage)
  const scope = job.delivery_variance
  const absent = scope?.maximum === 0 && ["arrived", "cleared", "released"].includes(job.stage)
  const pendingWork = absent
    ? { title: t("核对未交付处置", "Review non-delivery"), to: scope.link }
    : brokerNext(t, job, next) || airNext(t, job, next) || seaNext(t, job) || carrierNext(t, job, next)
  const credit = useQuery<CreditCheck>(open ? "shipments/" + job.id + "/credit" : null)
  const held =
    next === "booked"
      ? credit.data?.blocked.includes("booking")
      : next === "delivered" && credit.data?.blocked.includes("release")
  const edit = open && ops.includes(role),
    manager = leads.includes(role)
  const allowed =
    open &&
    ((edit && (next !== "closed" || manager)) ||
      (role === "warehouse" && next === "loaded") ||
      (role === "customs" && ["cleared", "released"].includes(next)) ||
      (role === "dispatch" && ["loaded", "departed", "arrived", "delivered"].includes(next)))
  const link = { shipment: job.id }
  const checks = params.get("checks") === "1" && open && next !== "closed"
  function toggleChecks() {
    const updated = new URLSearchParams(params)
    if (checks) updated.delete("checks")
    else updated.set("checks", "1")
    setParams(updated, { replace: true })
  }
  const advance = (stage: string, occurred = day()) =>
    run({
      title: options[stage][0],
      path: "shipments/" + job.id + "/advance",
      version: job.version,
      values: { stage },
      danger: stage === "cancelled",
      inputs: [
        { key: "occurred_on", type: "date", initial: occurred, max: day() },
        { key: "evidence", type: "area" },
      ],
      body: (
        <>
          <Flag danger={stage === "cancelled"}>{options[stage][1]}</Flag>
          {stage === "closed" && <FinalCheck id={job.id} />}
        </>
      ),
    })
  const tabs = [
    ["overview", t("业务概览", "Overview")],
    [
      "results",
      commercial.includes(role) ? t("业务结果", "Job results") : t("履约结果", "Service results"),
    ],
    ["proof", t("凭据回查", "Evidence")],
    ["cargo", t("货物明细", "Cargo") + " · " + job.cargo_summary.lines],
    ["legs", t("运输分段", "Legs") + " · " + job.legs.filter((l) => !l.void_reason).length],
    ...(job.requires_boxes
      ? [["containers", t("货柜", "Containers") + " · " + job.boxes.length + "/" + job.quantity]]
      : []),
    ["documents", t("单证", "Documents") + " · " + job.documents_count],
    ...(ops.includes(role) || ["auditor", "service", "sales"].includes(role)
      ? [["notices", t("通知", "Notices")]]
      : []),
    ...(commercial.includes(role) ? [["charges", t("费用", "Charges")]] : []),
    ["tasks", t("待办", "Tasks") + " · " + job.pending_tasks],
  ]
  const current = tabs.find(([key]) => params.get("tab") === key)?.[0] || "overview"
  const sections = useStrip<HTMLElement>(
    job.id + "-" + current + "-" + tabs.map(([, title]) => title).join("|"),
  )
  const change = (tab: string) => setParams({ tab })
  const currency = params.get("currency")
  const filterCurrency =
    currency && Object.prototype.hasOwnProperty.call(job.totals, currency) ? currency : ""
  const owner = members.find((m) => m.id === job.owner)?.name
  return (
    <>
      <div className="stack noprint">
        <div className="job-head">
          <Heading
            title={
              <>
                {job.number}
                <Status value={job.stage} stage text={stageName(t, job.stage, job)} />
              </>
            }
            back="/shipments"
            subtitle={
              <>
                <See kind="customers" id={job.customer}>
                  {job.customer_name}
                </See>
                <span>·</span>
                {modeLabel(t, job)} <span>·</span> <Lane from={job.origin} to={job.destination} />
                <span>·</span>
                {job.quantity} × {job.equipment}
                {job.continuation && (
                  <>
                    <span>·</span>
                    {t("原建单", "Opened")} {job.continuation.opened_on} · {t("交接", "Cutover")}{" "}
                    {job.continuation.cutoff}
                    {job.continuation.link && (
                      <Link className="link" to={job.continuation.link}>
                        {job.continuation.number} · {job.continuation.source}
                      </Link>
                    )}
                  </>
                )}
              </>
            }
            actions={
              <>
                <button className="btn ai" onClick={() => ask({ shipment: job.id, number: job.number })}>
                  <Sparkles size={15} />
                  {t("分析此票", "Ask about job")}
                </button>
                {job.mode === "air" && (
                  <Link
                    className="btn"
                    to={
                      job.air_plan
                        ? "/work/air-files/" + job.air_plan.file
                        : "/work/air-files?shipment=" +
                          job.id +
                          (job.consol ? "&consol=" + job.consol : "")
                    }
                  >
                    {t("航空档案", "Air files")}
                    <ArrowUpRight size={15} />
                  </Link>
                )}
                {(staff.includes(role) || role === "auditor") && (
                  <Link className="btn" to={"/work/service-cases?shipment=" + job.id}>
                    {t("服务工单", "Service requests")}
                  </Link>
                )}
                {job.capacity ? (
                  <Link
                    className="btn"
                    to={
                      job.capacity.plan
                        ? "/work/capacity-plans/" + job.capacity.plan
                        : "/work/draws/" + job.capacity.id
                    }
                  >
                    {t("运力占用", "Capacity")} · {job.capacity.number}
                  </Link>
                ) : (
                  sales.includes(role) &&
                  ["draft", "booked"].includes(job.stage) && (
                    <Link className="btn" to={"/capacity?shipment=" + job.id}>
                      <Sparkles size={15} />
                      {t("智能分配", "Plan capacity")}
                    </Link>
                  )
                )}
                {open && <Prepare input={{ shipment: job.id }} />}
                {edit && <EditButton kind="shipments" row={job} />}
                {allowed &&
                  (pendingWork ? (
                    <Link className="btn primary" to={pendingWork.to}>
                      {pendingWork.title}
                      <ArrowRight size={16} />
                    </Link>
                  ) : (
                    <button className="btn primary" disabled={held} onClick={() => advance(next)}>
                      {options[next][0]}
                      <ArrowRight size={16} />
                    </button>
                  ))}
              </>
            }
          />
        </div>
        <section className="card">
          <CreditStatus check={credit.data} job={job.id} customer={job.customer} />
          <Progress job={job} />
          {next === "closed" && manager && current === "overview" ? (
            <Closeout id={job.id} version={job.version} />
          ) : (
            open && (
              <div className="guidance">
                <span>
                  <FileCheck2 size={16} />
                  {absent
                    ? t(
                        "整票无货可交。按短少交付核实处置依据和未结事项。",
                        "Zero outturn. Review the evidence and outstanding items in Short deliveries.",
                      )
                    : options[next][1]}
                </span>
                {next !== "closed" && (
                  <button
                    className="plain link"
                    type="button"
                    aria-expanded={checks}
                    onClick={toggleChecks}
                  >
                    {checks ? t("收起核对", "Hide checks") : t("核对下一节点", "Check next milestone")}
                  </button>
                )}
                {job.discrepancies.length > 0 && (
                  <button className="plain negative" onClick={() => change("documents")}>
                    {t("单证差异", "Discrepancies")} · {job.discrepancies.length}
                    <ArrowUpRight size={15} />
                  </button>
                )}
              </div>
            )
          )}
          {checks && (
            <Readiness
              key={job.id + ":" + next}
              job={job}
              next={next}
              title={options[next][0]}
              record={(on) => advance(next, on)}
              pending={pendingWork}
            />
          )}
        </section>
        {job.commitment && (
          <Commitment info={job.commitment} job>
            {job.commitment.requested && <ArrivalLink job={job} />}
          </Commitment>
        )}
        <div className="job-sections">
          <nav
            className="job-tabs"
            aria-label={t("单票栏目", "Shipment sections")}
            ref={sections.ref}
            onKeyDown={moveOnStrip}
          >
            {tabs.map(([key, title]) => (
              <button
                key={key}
                onClick={() => change(key)}
                aria-current={key === current ? "page" : undefined}
              >
                {title}
                {key === "documents" && job.discrepancies.length > 0 && <i />}
              </button>
            ))}
          </nav>
          {sections.overflow && (
            <label className="job-jump" title={t("选择单票栏目", "Choose section")}>
              <ChevronDown size={17} aria-hidden="true" />
              <select
                aria-label={t("选择单票栏目", "Choose section")}
                value={current}
                onChange={(e) => change(e.target.value)}
              >
                {tabs.map(([key, title]) => (
                  <option key={key} value={key}>
                    {title}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        {(current === "results" || current === "overview") && (
          <RelatedPlans kind="shipments" row={job} />
        )}
        {current === "proof" && (
          <Suspense fallback={<Load />}>
            <JobProof key={job.id} job={job} />
          </Suspense>
        )}
        {current === "results" && (
          <Suspense fallback={<Load />}>
            <JobResults job={job} />
          </Suspense>
        )}
        {current === "overview" && (
          <>
            <RelatedWork scope="shipments" id={job.id} />
            <div className="duo">
              <div className="stack">
                <Card
                  title={
                    <>
                      <Boxes size={18} />
                      {t("货物与委托", "Cargo & instructions")}
                    </>
                  }
                  actions={
                    <>
                      {paper.selector}
                      <PrintButton text={t("打印托运草单", "Print instructions")} />
                    </>
                  }
                >
                  <div className="stack">
                    <DetailList
                      items={[
                        [
                          t("当前负责人", "Current owner"),
                          job.responsibility ? dutyOwner(t, job.responsibility) : owner,
                        ],
                        commercial.includes(role)
                          ? [t("来源报价", "Source"), <See kind="quotes" id={job.quote} />]
                          : [t("业务编号", "Shipment"), job.number],
                      ]}
                    />
                    <Sources data={job.directory} />
                    <ObjectDetails
                      data={job}
                      keys={[
                        "category",
                        "booking",
                        "hbl",
                        "shipper",
                        "consignee",
                        "goods",
                        "incoterm",
                        "packages",
                        "weight",
                        "volume",
                        "ready_on",
                        "reference",
                        "notes",
                      ]}
                    />
                  </div>
                </Card>
                <Card
                  title={t("尚未完成的任务", "Open tasks")}
                  actions={
                    <Link className="link" to="?tab=tasks">
                      {t("管理任务", "Manage tasks")}
                    </Link>
                  }
                  flush
                >
                  <Related kind="tasks" filters={{ ...link, open: true }} limit={5} />
                </Card>
              </div>
              <div className="stack">
                <Sailing job={job} canEdit={edit} />
                <Followups items={job.followups} />
                <History job={job} />
              </div>
            </div>
            <div className="section-header">
              <small>
                {t("最后更新", "Updated")} · {timestamp(job.updated_at)} · v{job.version}
              </small>
              {manager && ["draft", "booked"].includes(job.stage) && (
                <button className="plain negative" onClick={() => advance("cancelled")}>
                  {options.cancelled[0]}
                </button>
              )}
            </div>
          </>
        )}
        {(current === "cargo" || current === "legs") && (
          <FreightPanel key={current} tab={current} job={job} />
        )}
        {current === "containers" && (
          <RelatedCard
            kind="containers"
            filters={link}
            allow={edit && ["draft", "booked"].includes(job.stage) && job.boxes.length < job.quantity}
          />
        )}
        {current === "documents" && (
          <>
            <Difference items={job.discrepancies} />
            <RelatedCard
              kind="documents"
              filters={link}
              allow={open && writers.documents.includes(role)}
            />
            <Brokerage job={job} canEdit={edit || role === "customs"} />
          </>
        )}
        {current === "notices" && <Notices job={job} open={open} />}
        {current === "tasks" && (
          <RelatedCard
            kind="tasks"
            filters={link}
            initial={{ ...link, owner: job.owner }}
            allow={open}
          />
        )}
        {current === "charges" && (
          <>
            {(finance.includes(role) || role === "auditor") &&
              (absent || ["delivered", "closed", "undelivered"].includes(job.stage)) && (
                <FeeCheck
                  key={job.id}
                  id={job.id}
                  run={run}
                  withoutDelivery={absent || job.stage === "undelivered"}
                />
              )}
            <div className="actions">
              <Link className="btn" to={"/bills?shipment=" + job.id}>
                {t("关联账单", "Related bills")}
              </Link>
              <Link className="btn" to={"/accruals?state=all&shipment=" + job.id}>
                {t("成本预提", "Accruals")}
              </Link>
              {(finance.includes(role) || role === "auditor") && (
                <Link className="btn" to={"/funds?shipment=" + job.id}>
                  {t("资金申请", "Funding")}
                </Link>
              )}
              {open && finance.includes(role) && (
                <Link className="btn" to={"/bills/new?shipment=" + job.id}>
                  <Plus size={16} />
                  {t("从本票制单", "Bill this shipment")}
                </Link>
              )}
            </div>
            <Card
              title={t("预计含税收支", "Projected gross amounts")}
              actions={
                <Link className="link" to="?tab=results">
                  {t("核对业务毛利", "Review job profit")}
                  <ArrowUpRight size={14} />
                </Link>
              }
              flush
            >
              <BalanceTable totals={job.totals} />
            </Card>
            {job.continuation && (finance.includes(role) || role === "auditor") && (
              <PriorAccount key={job.id} job={job} />
            )}
            {filterCurrency && (
              <div className="actions">
                <b>
                  {t("费用币种", "Charge currency")} · {filterCurrency}
                </b>
                <Link to="?tab=charges" className="link">
                  {t("查看所有币种", "All currencies")}
                </Link>
              </div>
            )}
            <RelatedCard
              key={filterCurrency}
              kind="charges"
              filters={filterCurrency ? { ...link, currency: filterCurrency } : link}
              initial={{ ...link, party: job.customer_name }}
              allow={open}
            />
          </>
        )}
      </div>
      <PaperLocale language={paper.language}>
        <Sheet title={paper.text("托运指示 · 核对稿", "Shipping instructions · For review")} row={job}>
          <DetailList
            items={[
              [paper.text("客户", "Customer"), job.customer_name],
              [paper.text("装载单元", "Equipment"), job.quantity + " × " + job.equipment],
            ]}
          />
          <ObjectDetails
            data={job}
            keys={[
              "origin",
              "destination",
              "shipper",
              "consignee",
              "booking",
              "hbl",
              "goods",
              "incoterm",
              "packages",
              "weight",
              "volume",
              "ready_on",
            ]}
          />
          {job.sailing &&
            (job.air_plan ? (
              <ObjectDetails
                data={{ ...job.sailing, etd: job.air_plan.etd, eta: job.air_plan.eta }}
                keys={["mbl", "carrier", "etd", "eta"]}
              />
            ) : (
              <ObjectDetails data={job.sailing} keys={["vessel", "voyage", "etd", "eta"]} />
            ))}
          {job.requires_boxes && (
            <DetailList items={[[paper.text("在用箱号", "Active containers"), job.boxes.join(", ")]]} />
          )}
          <p>
            {paper.text(
              "供双方核对托运资料使用。请另行确认正本和订舱结果。",
              "For checking shipment particulars only. Confirm official documents and booking separately.",
            )}
          </p>
        </Sheet>
      </PaperLocale>
    </>
  )
}
