// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import {
  ArrowRight,
  Binary,
  BookOpenCheck,
  BriefcaseBusiness,
  CalendarCheck,
  ChevronRight,
  CircleCheck,
  ClipboardCheck,
  FileCheck2,
  FileSpreadsheet,
  Inbox,
  ListChecks,
  ReceiptText,
  Settings2,
  Users,
  type LucideIcon,
} from "lucide-react"
import { useApp, useLang, type FormRequest } from "./api"
import { desk, finance, ops, roles, sales } from "./labels"
import { directions, equipmentList, icons, modes, nameOf, unitOptions } from "./movement"
import type { Overview } from "./types"
import "./firstwork.css"

type Ready = NonNullable<Overview["first_job"]>
type Action = {
  label: string
  note: string
  icon: LucideIcon
  done?: boolean
  to?: string
  create?: FormRequest
}
type Start = "enquiry" | "import" | "direct"

function Cards({ items }: { items: Action[] }) {
  const { open } = useApp()
  return (
    <div className="starter-actions">
      {items.map(({ label, note, icon: Icon, done, to, create }) => {
        const content = (
          <>
            <b>{done ? <CircleCheck size={18} /> : <Icon size={17} />}</b>
            <div>
              <strong>{label}</strong>
              <small>{note}</small>
            </div>
            <ChevronRight size={16} />
          </>
        )
        return to ? (
          <Link key={label} to={to}>
            {content}
          </Link>
        ) : create ? (
          <button key={label} type="button" onClick={() => open(create)}>
            {content}
          </button>
        ) : null
      })}
    </div>
  )
}

function Reviewers({ ready }: { ready: Ready }) {
  const { workspace: ws } = useApp()
  const { t } = useLang()
  if (!finance.includes(ws.role)) return null
  return (
    <div className="start-checks">
      <span>
        {ws.base_currency} · {ws.time_zone}
      </span>
      {ready.reviewer ? (
        <span>{t("团队另有财务复核岗位", "Another finance reviewer is in the office")}</span>
      ) : (
        <span className="start-review">
          {t(
            "独立复核需另一名财务、会计或主管，请安排相应成员。",
            "Independent review needs another authorized finance, accounting or management member.",
          )}
        </span>
      )}
      {ws.role === "admin" && (
        <Link className="link" to="/settings">
          <Settings2 size={14} />
          {t("核对机构与岗位", "Office and roles")}
        </Link>
      )}
    </div>
  )
}

function Preparation({ ready }: { ready: Ready }) {
  const { t } = useLang()
  const { workspace: ws } = useApp()
  const read = ws.role === "viewer" || ws.role === "auditor"
  const accounting = finance.includes(ws.role) || ws.role === "auditor"
  const documents = {
    label: t("查阅单证", "Documents"),
    icon: FileCheck2,
    to: "/documents",
    note: t("按正本、核对状态和单票查找", "Inspect documents and review status by job"),
  }
  const tasks = {
    label: t("我的任务", "My tasks"),
    icon: ListChecks,
    to: "/decisions?scope=mine",
    note: t("跟进交接时限及实际回执", "Review handover due dates and receipts"),
  }
  const files = {
    label: t("单票业务", "Shipments"),
    icon: BriefcaseBusiness,
    to: "/shipments",
    note: t("查阅路线、节点及交付记录", "Check routes, milestones and delivery"),
  }
  const rows: Action[] = accounting
    ? [
        {
          label: t("费用与账单", "Charges and bills"),
          icon: ReceiptText,
          to: "/bills",
          note: t("从单票费用归集应收与应付", "Review customer and supplier billing"),
        },
        {
          label: t("核对对账单", "Statements"),
          icon: FileSpreadsheet,
          to: "/statements",
          note: t("按往来方和原币核对余额", "Reconcile by party and original currency"),
        },
        {
          label: t("业务账与账期", "Register and periods"),
          icon: BookOpenCheck,
          to: "/periods",
          note: t("核实入账凭据与待复核事项", "Check posting sources and review status"),
        },
      ]
    : ws.role === "customs"
      ? [
          {
            label: t("报关行协作", "Broker coordination"),
            icon: ClipboardCheck,
            to: "/work/broker-cases",
            note: t("跟进交单、补件与放行凭据", "Review filings, corrections and releases"),
          },
          documents,
          tasks,
        ]
      : ws.role === "dispatch"
        ? [
            {
              label: t("承运委托", "Carrier orders"),
              icon: CalendarCheck,
              to: "/work/carrier-orders",
              note: t("核对提货时限和签收回单", "Check collection windows and delivery receipts"),
            },
            files,
            tasks,
          ]
        : ws.role === "warehouse"
          ? [
              {
                label: t("航空交接", "Air handover"),
                icon: icons.air,
                to: "/work/air-files",
                note: t("核对航空分单和交接件数", "Check air houses and handover quantities"),
              },
              {
                label: t("海运装载", "Ocean loading"),
                icon: icons.ocean,
                to: "/work/sea-units",
                note: t("查阅实装和点收差异", "Review packed pieces and discrepancies"),
              },
              tasks,
            ]
          : [
              files,
              documents,
              {
                label: t("运营分析", "Operational analytics"),
                icon: Binary,
                to: "/performance",
                note: t("按业务日期核对货量与表现", "Check volumes and performance by business date"),
              },
            ]
  return (
    <section className="card first-job">
      <h2>
        {nameOf(t, roles, ws.role)} ·{" "}
        {read ? t("查阅业务", "Review records") : t("准备接手业务", "Prepare for the first shipment")}
      </h2>
      <p>
        {t(
          "本机构尚无单票。操作团队建票后，可从这里核对相关业务。",
          "No shipments in this office yet. Use these records as soon as operations creates a job.",
        )}
      </p>
      <Cards items={rows} />
      <Reviewers ready={ready} />
    </section>
  )
}

function Intake({ ready }: { ready: Ready }) {
  const { t } = useLang()
  const { workspace: ws, open } = useApp()
  const [start, choose] = useState<Start>("enquiry")
  const isImport = start === "import"
  const [mode, setMode] = useState("ocean")
  const [direction, setDirection] = useState("export")
  const [equipment, setUnit] = useState("40HQ")
  const [units, setUnits] = useState<Record<string, string>>({})
  const initial = { mode, direction: isImport ? "import" : direction, equipment }
  const canPrice = sales.includes(ws.role)
  const eligible = canPrice
    ? (["customers", "inbox", "quotes"] as const)
    : (["customers", "inbox"] as const)
  function show(key: "customers" | "inbox" | "quotes") {
    const item = ready.single[key]
    const path = key === "inbox" ? "/rfqs" : "/" + key
    return item ? path + "/" + item.id : path
  }
  const records: Action[] = [
    {
      label: ready.customers
        ? t("查看客户档案", "Review customers")
        : t("建立客户档案", "Add a customer"),
      icon: Users,
      done: ready.customers,
      note: ready.single.customers?.number || t("维护联系人和账期", "Contacts and payment terms"),
      to: ready.customers ? show("customers") : undefined,
      create: { kind: "customers" },
    },
    {
      label: ready.inbox
        ? t("跟进已有询价", "Follow up enquiries")
        : t("新建客户询价", "New customer enquiry"),
      icon: Inbox,
      done: ready.inbox,
      note:
        ready.single.inbox?.number ||
        (ready.inbox
          ? t("从询价工作台选择来件", "Choose a request in the enquiry desk")
          : t("粘贴原文或导入邮件和文件", "Paste text or import mail and files")),
      to: ready.inbox ? show("inbox") : undefined,
      create: { kind: "inbox", rfq: true },
    },
  ]
  if (canPrice)
    records.push({
      label: ready.quotes ? t("查看已有报价", "Review quotes") : t("准备第一份报价", "Prepare a quote"),
      icon: FileSpreadsheet,
      done: ready.quotes,
      note:
        ready.single.quotes?.number ||
        (ready.quotes
          ? t("选择需核对的报价", "Select a quote")
          : ready.inbox
            ? t("从来件核对并比选方案", "Check the enquiry and compare options")
            : t("也可直接填写报价", "Enter a quote directly")),
      to: ready.quotes ? show("quotes") : ready.inbox ? show("inbox") : undefined,
      create: { kind: "quotes" },
    })
  const paths: [Start, string][] = [
    ["enquiry", t("客户询价", "Enquiry")],
    ["import", t("进口预报", "Import pre-alert")],
    ["direct", t("已有运输委托", "Confirmed instructions")],
  ]
  return (
    <section className="card first-job">
      <div className="starter-head">
        <h2>{t("开始第一票业务", "Your first shipment")}</h2>
        <div className="start-choices" role="group" aria-label={t("业务起点", "Starting point")}>
          {paths.map(([key, label]) => (
            <button type="button" key={key} aria-pressed={key === start} onClick={() => choose(key)}>
              {label}
            </button>
          ))}
        </div>
      </div>
      {start === "enquiry" ? (
        <>
          <div className="start-progress">
            <span>
              {t("本机构已有资料", "Office records available")} ·{" "}
              {eligible.filter((k) => ready[k]).length} / {eligible.length}
            </span>
            {canPrice &&
              (ready.rates ? (
                <Link to="/rates" className="link">
                  {t("查看现行运价", "View current rates")}
                </Link>
              ) : (
                <button className="plain link" type="button" onClick={() => open({ kind: "rates" })}>
                  {t("比价前录入运价", "Add rates to compare")}
                </button>
              ))}
          </div>
          <Cards items={records} />
        </>
      ) : (
        <>
          <p>
            {isImport
              ? t(
                  "根据始发地代理预报建票。核实主分单、到达和进口放行后再交货。",
                  "Start with the origin agent’s pre-alert. Verify transport documents, arrival and import clearance before delivery.",
                )
              : t(
                  "按客户确认的委托建票，已有订舱可在单票中关联集运。",
                  "Start from the confirmed instructions. Link existing capacity on the shipment.",
                )}
          </p>
          <div className="start-route">
            <label>
              {t("运输方式", "Mode")}
              <select
                value={mode}
                onChange={(e) => {
                  const target = e.target.value
                  setUnits({ ...units, [mode]: equipment })
                  setMode(target)
                  setUnit(units[target] ?? equipmentList(target)[0])
                }}
              >
                {Object.keys(modes).map((code) => (
                  <option key={code} value={code}>
                    {nameOf(t, modes, code)}
                  </option>
                ))}
              </select>
            </label>
            {!isImport && (
              <label>
                {t("业务方向", "Direction")}
                <select value={direction} onChange={(e) => setDirection(e.target.value)}>
                  {Object.keys(directions).map((code) => (
                    <option key={code} value={code}>
                      {nameOf(t, directions, code)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              {t("装载单元", "Equipment")}
              <select value={equipment} onChange={(e) => setUnit(e.target.value)}>
                {unitOptions(t, mode).map(([k, name]) => (
                  <option key={k} value={k}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="btn primary"
              type="button"
              onClick={() => open({ kind: "shipments", initial })}
            >
              {isImport ? t("按预报建票", "Use pre-alert") : t("填写运输委托", "Enter shipment")}{" "}
              <ArrowRight size={15} />
            </button>
          </div>
          <div className="start-progress">
            <span>
              {ready.customers
                ? t("建票时选择实际客户", "Select the customer on the shipment")
                : t("可在建票时添加客户", "Add a customer when creating the shipment")}
            </span>
            {ops.includes(ws.role) && (
              <button
                type="button"
                className="plain link"
                onClick={() =>
                  open({ kind: "consols", initial: { mode, direction: initial.direction } })
                }
              >
                {t("先建集运", "Create consolidation first")}
              </button>
            )}
          </div>
        </>
      )}
      <Reviewers ready={ready} />
    </section>
  )
}

export function FirstShipment() {
  const { overview, workspace } = useApp()
  const ready = overview?.first_job
  if (!ready) return null
  return desk.includes(workspace.role) ? (
    <Intake key={workspace.id} ready={ready} />
  ) : (
    <Preparation ready={ready} />
  )
}
