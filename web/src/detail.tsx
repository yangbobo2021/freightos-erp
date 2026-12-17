// SPDX-FileCopyrightText: 2026 yangbobo2021
import { DutyBadge } from "./ownership/badge"
import { ModelReceipt } from "./metrics/model"
import { RefreshingSource, RelatedPlans } from "./outcomes/related"
import { RelatedWork } from "./work/related"
import { BandList } from "./prices"
import { BatchButton } from "./ratefiles/link"
import { leads, staff, auditors } from "./labels"
import { commercial } from "./labels"
import { useState } from "react"
import { useParams, Link } from "react-router-dom"
import { ArrowRight, Check, Plus } from "lucide-react"
import { useApp, useLang, useQuery } from "./api"
import { day, labels, sales, ops, desk, stages, timestamp } from "./labels"
import { Heading, Lane, DetailList, ObjectDetails, Status, Flag, Load, Add } from "./ui"
import { ActionForm, rateDraft, type Operation } from "./editor"
import { Card, See, EditButton, RelatedCard, type PanelProps } from "./panels"
import { MoveSailing, MessageDraft, ScheduleHistory } from "./schedule"
import { PrepareNotice } from "./notices"
import { JobView } from "./job"
import { QuoteView, ChargeView } from "./trade"
import { ReviewView } from "./documents"
import type {
  AnyRow,
  Kind,
  Customer,
  Quote,
  Rate,
  Job,
  Charge,
  Consol,
  Box,
  Doc,
  Mail,
  Rule,
  Task,
  EventRow,
} from "./types"
import { Sources } from "./directory/picker"
import { Relations } from "./directory/relations"

function CustomerView({ row }: PanelProps<Customer>) {
  const { open, workspace } = useApp(),
    { t } = useLang()
  const filter = { customer: row.id }
  return (
    <>
      <Heading
        back="/customers"
        title={
          <>
            {row.name}
            <Status value={row.active ? "active" : "off"} />
          </>
        }
        subtitle={row.number}
        actions={
          <>
            {!row.duplicate_of && <EditButton kind="customers" row={row} />}
            {leads.includes(workspace.role) && (
              <Link className="btn" to={"/client-access/" + row.id}>
                {t("客户门户授权", "Client access")}
              </Link>
            )}
            {commercial.includes(workspace.role) && (
              <Link className="btn" to={"/credit?customer=" + row.id}>
                {t("客户授信", "Credit")}
              </Link>
            )}
            {row.active && sales.includes(workspace.role) && (
              <Add onClick={() => open({ kind: "quotes", initial: filter })}>
                {t("新建报价", "New quote")}
              </Add>
            )}
          </>
        }
      />
      <div className="stack">
        <Card title={t("客户资料", "Customer information")}>
          <ObjectDetails
            data={row}
            keys={["contact", "email", "phone", "terms_days", "address", "notes"]}
          />
        </Card>
        <Relations row={row} />
        {(staff.includes(workspace.role) || workspace.role === "auditor") && (
          <div className="actions">
            <Link className="btn" to={"/work/service-cases?customer=" + row.id}>
              {t("服务工单", "Service requests")}
            </Link>
            {commercial.includes(workspace.role) && (
              <Link className="btn" to={"/pipeline?phase=all&customer=" + row.id}>
                {t("销售机会", "Opportunities")}
              </Link>
            )}
            {row.active && sales.includes(workspace.role) && (
              <Link className="btn" to={"/pipeline?new=1&customer=" + row.id}>
                {t("新建销售机会", "New opportunity")}
              </Link>
            )}
          </div>
        )}
        <RelatedWork scope="customers" id={row.id} />
        <RelatedCard kind="shipments" filters={filter} allow={row.active} />
        {commercial.includes(workspace.role) && (
          <RelatedCard kind="quotes" filters={filter} allow={false} />
        )}
        <RelatedCard kind="inbox" filters={filter} allow={false} />
      </div>
    </>
  )
}
function RateView({ row }: PanelProps<Rate>) {
  const { open, workspace } = useApp(),
    { t } = useLang()
  const status = !row.active
    ? "off"
    : row.valid_until < day()
      ? "expired"
      : row.valid_from > day()
        ? "pending"
        : "active"
  return (
    <>
      <Heading
        back="/rates"
        title={
          <>
            {row.number}
            <Status value={status} />
          </>
        }
        subtitle={<Lane from={row.origin} to={row.destination} />}
        actions={
          <>
            {!row.contract && <EditButton kind="rates" row={row} />}
            {sales.includes(workspace.role) && status === "active" && (
              <button
                className="btn primary"
                onClick={() => open({ kind: "quotes", initial: rateDraft(row) })}
              >
                {t("按此运价报价", "Quote this rate")}
                <ArrowRight size={16} />
              </button>
            )}
          </>
        }
      />
      <div className="stack">
        <Sources data={row.directory} />
        {row.imported_from && <BatchButton source={row.imported_from} />}
        {row.contract && (
          <Card title={t("客户协议", "Agreement")}>
            <DetailList
              items={[
                [
                  t("协议", "Quota"),
                  <Link className="link" to={"/work/quotas/" + row.contract.id}>
                    {row.contract.number} · v{row.contract.revision}
                  </Link>,
                ],
                [t("适用客户", "Customer"), row.contract.customer_name || t("共享", "Shared")],
                [t("可用余额", "Remaining"), row.contract.remaining + " · " + row.contract.measure],
                [
                  t("约定附加费", "Included services"),
                  row.contract.extras.map((x) => x.item).join(" · ") || "—",
                ],
              ]}
            />
          </Card>
        )}
        <Card title={t("运价详情", "Rate details")}>
          <ObjectDetails
            data={row}
            keys={[
              "origin",
              "destination",
              "carrier",
              "mode",
              "direction",
              "category",
              "equipment",
              "basis",
              "divisor",
              "increment",
              "minimum_buy",
              "minimum_sell",
              "currency",
              "transit_days",
              "buy",
              "sell",
              "valid_from",
              "valid_until",
              "notes",
            ]}
          />
        </Card>
        {!!row.breaks.length && (
          <Card title={t("重量档", "Weight breaks")}>
            <BandList bands={row.breaks} currency={row.currency} />
          </Card>
        )}
        <RelatedCard
          title={t("引用该运价的报价", "Quotes using this rate")}
          kind="quotes"
          filters={{ rate: row.id }}
          allow={false}
        />
      </div>
    </>
  )
}
function ConsolView({ row }: PanelProps<Consol>) {
  const {
      open,
      workspace: { role },
    } = useApp(),
    { t } = useLang()
  return (
    <>
      <Heading
        back="/consols"
        title={row.vessel + " " + row.voyage}
        subtitle={
          <>
            {row.number} · <Lane from={row.origin} to={row.destination} />
          </>
        }
        actions={
          <>
            <EditButton kind="consols" row={row} />
            {row.mode === "air" && (
              <Link
                className="btn"
                to={
                  row.air_file ? "/work/air-files/" + row.air_file : "/work/air-files?consol=" + row.id
                }
              >
                {t("航空档案", "Air files")}
                <ArrowRight size={15} />
              </Link>
            )}
            {row.sea_booking && (
              <Link className="btn" to={"/work/ocean-bookings/" + row.sea_booking}>
                {t("海运订舱", "Sea booking")}
                <ArrowRight size={15} />
              </Link>
            )}
            {row.shipment_count > 0 && !row.air_file && ops.includes(role) && <MoveSailing row={row} />}
            {desk.includes(role) && !row.air_file && !row.sea_booking && (
              <button
                className="btn primary"
                onClick={() =>
                  open({
                    kind: "shipments",
                    initial: {
                      consol: row.id,
                      origin: row.origin,
                      destination: row.destination,
                      mode: row.mode,
                      direction: row.direction,
                      equipment: row.mode === "ocean" ? "40HQ" : row.mode === "air" ? "LOOSE" : "",
                    },
                  })
                }
              >
                <Plus size={16} />
                {t("新建关联单票", "Create linked shipment")}
              </button>
            )}
          </>
        }
      />
      <div className="stack">
        <Sources data={row.directory} />
        <Card title={t("班次资料", "Service information")}>
          <ObjectDetails
            data={row}
            keys={[
              "origin",
              "destination",
              "carrier",
              "mode",
              "direction",
              "mbl",
              "vessel",
              "voyage",
              "etd",
              "eta",
              "cutoff",
              "notes",
            ]}
          />
        </Card>
        <RelatedWork scope="consols" id={row.id} />
        <ScheduleHistory id={row.id} />
        <RelatedCard
          kind="shipments"
          filters={{ consol: row.id }}
          allow={false}
          title={t("已关联单票", "Linked shipments")}
        />
      </div>
    </>
  )
}
function ContainerView({ row, run }: PanelProps<Box>) {
  const { t } = useLang(),
    {
      workspace: { role },
    } = useApp()
  const job = useQuery<Job>("shipments/" + row.shipment)
  const early = !!job.data && ["booked", "draft"].includes(job.data.stage)
  const release = early || job.data?.stage === "delivered"
  return (
    <>
      <Heading
        back="/containers"
        title={
          <>
            {row.code}
            <Status value={row.returned ? "returned" : "assigned"} />
          </>
        }
        subtitle={
          <See kind="shipments" id={row.shipment} tab="containers">
            {row.shipment_number}
          </See>
        }
        actions={
          !row.returned &&
          ops.includes(role) && (
            <>
              {early && <EditButton kind="containers" row={row} />}
              {release && (
                <button
                  className="btn primary"
                  onClick={() =>
                    run({
                      title: t("释放货柜", "Release container"),
                      path: "containers/" + row.id + "/release",
                      version: row.version,
                      inputs: [
                        {
                          key: "reason",
                          label: t("还柜凭据或释放说明", "Return reference or reason"),
                          type: "area",
                        },
                      ],
                    })
                  }
                >
                  {t("释放货柜", "Release container")}
                </button>
              )}
            </>
          )
        }
      />
      <RelatedWork scope="containers" id={row.id} />
      <Card title={t("集装箱详情", "Container details")}>
        <div className="stack">
          <ObjectDetails data={row} keys={["code", "equipment", "seal"]} />
          {job.data && !release && !row.returned && (
            <Flag>
              {t("签收后即可登记还柜。", "Release the container after delivery is confirmed.")}
            </Flag>
          )}
        </div>
      </Card>
    </>
  )
}
function WorkView({ row, run }: PanelProps<Task | Rule>) {
  const { t } = useLang(),
    { workspace, members, user } = useApp()
  const task = "source" in row,
    kind = task ? "tasks" : "rules"
  const status = task
    ? row.completed_at
      ? "done"
      : (row.target_at ? Date.parse(row.target_at) < Date.now() : row.due_on < day())
        ? "overdue"
        : "todo"
    : row.active
      ? "active"
      : "off"
  const owner = members.find((m) => m.id === row.owner)?.name
  const automatic = task && row.source.startsWith("rule-")
  const mine = !!row.owner && members.some((m) => m.id === row.owner && m.user === user.id)
  const manager = leads.includes(workspace.role)
  return (
    <>
      <Heading
        back={"/" + kind}
        title={
          <>
            {row.title}
            <Status value={status} />
          </>
        }
        subtitle={task ? row.number : t("节点触发规则", "Milestone rule")}
        actions={
          <>
            {(!task || !row.completed_at) && <EditButton kind={kind} row={row} />}
            {manager && (!task || !row.completed_at) && (
              <Link
                to={
                  "/teamwork?" +
                  new URLSearchParams({
                    ...(row.team ? { team: String(row.team) } : {}),
                    ...(task ? { q: row.number, scope: "any" } : {}),
                  })
                }
                className="btn"
              >
                {t("团队分派", "Team assignments")}
              </Link>
            )}
            {task &&
              row.team &&
              mine &&
              !row.accepted_at &&
              !row.completed_at &&
              staff.includes(workspace.role) && (
                <button
                  className="btn"
                  onClick={() =>
                    run({
                      title: t("接手任务", "Accept assignment"),
                      path: "tasks/" + row.id + "/accept",
                      version: row.version,
                      body: row.title,
                      submit: t("确认接手", "Accept"),
                    })
                  }
                >
                  {t("接手任务", "Accept assignment")}
                </button>
              )}
            {task &&
              row.shipment &&
              !row.completed_at &&
              (row.source.startsWith("sailing-") || row.source.startsWith("flight-")) && (
                <PrepareNotice id={row.shipment} change />
              )}
            {task && row.work_link && (
              <Link className="btn primary" to={row.work_link}>
                {t("处理关联业务", "Review linked work")} <ArrowRight size={15} />
              </Link>
            )}
            {task &&
              !row.managed &&
              !row.completed_at &&
              (!row.team || manager || mine) &&
              staff.includes(workspace.role) && (
                <button
                  className="btn primary"
                  onClick={() =>
                    run({
                      title: t("完成任务", "Complete task"),
                      path: "tasks/" + row.id + "/complete",
                      version: row.version,
                      inputs: [{ key: "resolution", type: "area" }],
                    })
                  }
                >
                  <Check size={16} />
                  {t("完成任务", "Complete task")}
                </button>
              )}
          </>
        }
      />
      <div className="stack">
        {task && <RelatedPlans kind="tasks" row={row} />}
        {task && <MessageDraft task={row} />}
        <Card title={t(...labels[kind])}>
          {task ? (
            <DetailList
              items={[
                [
                  row.responsibility?.pending?.channel === "team"
                    ? t("拟接手人", "Proposed handler")
                    : t("经办人", "Handler"),
                  owner || (row.responsibility ? t("待分派", "To assign") : "—"),
                ],
                [t("到期日", "Due date"), row.due_on],
                [t("经办团队", "Handling team"), row.team_name],
                [t("最迟处理时间", "Resolve by"), row.target_at && timestamp(row.target_at)],
                [t("接手时间", "Accepted at"), row.accepted_at && timestamp(row.accepted_at)],
                [
                  t("优先级", "Priority"),
                  row.priority === "high" ? t("紧急", "High") : t("普通", "Normal"),
                ],
                [
                  t("关联单票", "Shipment"),
                  <See id={row.shipment} kind="shipments" tab="tasks">
                    {row.shipment_number}
                  </See>,
                ],
                [
                  t("来源", "Source"),
                  row.work_link ? (
                    <Link className="link" to={row.work_link}>
                      {t("关联业务", "Linked workflow")}
                    </Link>
                  ) : automatic ? (
                    <See id={Number(row.source.split("-")[1])} kind="rules" />
                  ) : row.source.startsWith("sailing-") ? (
                    <See kind="consols" id={Number(row.source.split("-")[1])}>
                      {t("班期变更", "Schedule change")}
                    </See>
                  ) : row.source.startsWith("issue-") ? (
                    t("单票跟进建议", "Suggested follow-up")
                  ) : (
                    t("手动", "Manual")
                  ),
                ],
                [t("备注", "Notes"), row.notes],
                [t("完成时间", "Completed"), row.completed_at && timestamp(row.completed_at)],
                [t("处理结果", "Resolution"), row.resolution],
              ]}
            />
          ) : (
            <div className="stack">
              <DetailList
                items={[
                  [t("触发节点", "Milestone"), t(...stages[row.stage])],
                  [
                    t("负责人", "Assignee"),
                    row.team_name
                      ? row.team_name +
                        (row.auto_assign
                          ? t(" · 自动分派", " · Automatic")
                          : t(" · 主管分派", " · Manual"))
                      : owner || t("单票负责人", "Shipment owner"),
                  ],
                  [t("偏移天数", "Offset (days)"), row.offset_days],
                ]}
              />
              <Flag>
                {t(
                  "规则启用后，新进入该节点的业务会自动创建待办。偏移量以实际节点日期为准。",
                  "When enabled, new milestone entries create tasks based on the recorded event date.",
                )}
              </Flag>
            </div>
          )}
        </Card>
      </div>
    </>
  )
}
function AuditView({ row }: PanelProps<EventRow>) {
  const { t } = useLang()
  const kinds: Record<string, Kind> = {
    shipment: "shipments",
    quote: "quotes",
    enquiry: "inbox",
    rate: "rates",
    document: "documents",
    customer: "customers",
    task: "tasks",
    rule: "rules",
    container: "containers",
    charge: "charges",
    consol: "consols",
  }
  const kind = kinds[row.resource]
  if (row.model_call) return <ModelReceipt entry={row.model_call} event={row} />
  return (
    <>
      <Heading back="/audit" title={row.action} subtitle={timestamp(row.created_at)} />
      <div className="stack">
        <Card title={t("操作详情", "Event details")}>
          <DetailList
            items={[
              [t("操作人", "Actor"), row.actor],
              [
                t("记录", "Record"),
                kind ? (
                  <See kind={kind} id={row.target}>
                    {row.label || row.resource + " #" + row.target}
                  </See>
                ) : (
                  row.label || row.resource
                ),
              ],
              [t("对象", "Object"), row.resource],
              [t("事件", "Event"), row.action],
            ]}
          />
        </Card>
        <Card title={t("事件数据", "Event data")}>
          <pre className="raw-text">{JSON.stringify(row.changes, null, 2)}</pre>
        </Card>
      </div>
    </>
  )
}
function RecordView({ kind, row, run }: PanelProps<AnyRow> & { kind: Kind }) {
  switch (kind) {
    case "shipments":
      return <JobView row={row as Job} run={run} />
    case "quotes":
      return <QuoteView row={row as Quote} run={run} />
    case "charges":
      return <ChargeView row={row as Charge} run={run} />
    case "consols":
      return <ConsolView row={row as Consol} run={run} />
    case "containers":
      return <ContainerView row={row as Box} run={run} />
    case "customers":
      return <CustomerView row={row as Customer} run={run} />
    case "rates":
      return <RateView row={row as Rate} run={run} />
    case "tasks":
    case "rules":
      return <WorkView row={row as Rule | Task} run={run} />
    case "documents":
    case "inbox":
      return <ReviewView row={row as Doc | Mail} run={run} />
    case "audit":
      return <AuditView row={row as EventRow} run={run} />
  }
}
export function Details({ kind }: { kind: Kind }) {
  const { id } = useParams(),
    { t } = useLang(),
    { workspace } = useApp()
  const result = useQuery<AnyRow>(kind + "/" + id)
  const [action, run] = useState<Operation>()
  const [expanded, expand] = useState(false)
  if (!result.data)
    return (
      <>
        <Heading title={t(...labels[kind])} back={"/" + kind} />
        <Load {...result} />
      </>
    )
  const resources: Partial<Record<Kind, string>> = {
    shipments: "shipment",
    quotes: "quote",
    charges: "charge",
    inbox: "enquiry",
    consols: "consol",
    documents: "document",
    tasks: "task",
    customers: "customer",
    rates: "rate",
    rules: "rule",
    containers: "container",
  }
  return (
    <>
      <div aria-busy={result.loading} inert={result.loading}>
        <RefreshingSource.Provider value={result.loading}>
          {result.data.responsibility && (
            <div className="card duty-strip noprint">
              <DutyBadge value={result.data.responsibility} />
            </div>
          )}
          <RecordView kind={kind} row={result.data} run={run} />
        </RefreshingSource.Provider>
      </div>
      {auditors.includes(workspace.role) && kind !== "audit" && (
        <details className="log-box noprint" onToggle={(e) => expand(e.currentTarget.open)}>
          <summary>{t("操作日志", "Activity history")}</summary>
          {expanded && (
            <RelatedCard
              kind="audit"
              filters={{ resource: resources[kind], target: result.data.id }}
              allow={false}
            />
          )}
        </details>
      )}
      {action && <ActionForm action={action} close={() => run(undefined)} />}
    </>
  )
}
