// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useApp, useLang } from "../api"
import { costStages, money, stages, states, type T } from "../labels"
import { categories, directions, modes } from "../movement"
import { events as enquiryEvents, statuses as bidStates } from "../rfq/data"
import type { Pair, Statement } from "./types"

const captions: Record<string, Pair> = {
  buy: ["预计成本", "Estimated cost"],
  sell: ["客户报价", "Quoted revenue"],
  margin: ["预计毛利", "Expected gross profit"],
  amount: ["本次账单", "Bill total"],
  tax: ["其中税额", "Tax included"],
  net: ["未税金额", "Before tax"],
  variance: ["与预估差额", "Variance to estimate"],
  paid: ["办理后已核销", "Settled after approval"],
  balance: ["办理后未结", "Balance after approval"],
  outstanding: ["办理后未结", "Remaining after posting"],
}

function Lines({
  code,
  row,
  charge,
}: {
  code: string
  row: Statement | Record<string, string>
  charge?: boolean
}) {
  const { t } = useLang()
  return (
    <dl>
      {Object.entries(captions).map(([name, title]) => {
        const raw = row[name as keyof typeof row]
        if (typeof raw !== "string") return null
        return (
          <div key={name}>
            <dt>{charge && name === "amount" ? t("费用金额", "Charge amount") : t(...title)}</dt>
            <dd>
              {code} {money(raw, code)}
            </dd>
          </div>
        )
      })}
    </dl>
  )
}

export function Amounts({ statement: s }: { statement?: Statement }) {
  const { t } = useLang()
  if (!s || (!s.totals && !s.currency)) return null
  return (
    <div className="pf-statement" aria-label={t("办理金额核对", "Review amounts")}>
      {s.totals ? (
        <>
          <strong>
            {s.origin} → {s.destination}
          </strong>
          {Object.entries(s.totals).map(([code, row]) => (
            <Lines key={code} row={row} code={code} />
          ))}
        </>
      ) : (
        s.currency && (
          <>
            <strong>
              {s.direction === "AR" ? t("应收", "Receivable") : t("应付", "Payable")} · {s.party}
            </strong>
            <span>{[s.shipment_number, s.item, s.reference].filter(Boolean).join(" · ")}</span>
            <Lines row={s} code={s.currency} charge={s.outstanding != null} />
          </>
        )
      )}
    </div>
  )
}

const options: Record<string, Record<string, Pair>> = {
  mode: modes,
  category: categories,
  direction: { ...directions, AR: ["应收", "Receivable"], AP: ["应付", "Payable"] },
  cost_stage: costStages,
  stage: stages,
  priority: { high: ["紧急", "Urgent"], normal: ["普通", "Normal"] },
  decision: { approved: ["同意", "Approve"], rejected: ["退回", "Reject"] },
}
const stagesByKind: Record<string, Record<string, Pair>> = {
  bills: {
    draft: ["草稿", "Draft"],
    review: ["待审核", "In review"],
    returned: ["已退回", "Returned"],
    issued: ["已开立", "Issued"],
    held: ["已暂停", "On hold"],
    adjusting: ["调整中", "Under adjustment"],
    cancelled: ["已取消", "Cancelled"],
    void: ["已作废", "Voided"],
  },
  inbox: states,
  quotes: states,
  charges: states,
}
export function choice(t: T, key: string, raw: string, kind?: string) {
  if (kind === "rfq-events" && key === "kind" && Object.hasOwn(enquiryEvents, raw))
    return t(...enquiryEvents[raw])
  if (kind === "rfq-bids" && key === "status" && Object.hasOwn(bidStates, raw))
    return t(...bidStates[raw])
  const list =
    key === "state" && kind && Object.hasOwn(stagesByKind, kind)
      ? stagesByKind[kind]
      : Object.hasOwn(options, key)
        ? options[key]
        : null
  return list && Object.hasOwn(list, raw) ? t(...list[raw]) : raw
}
export function useDisplay() {
  const { t } = useLang()
  const { members } = useApp()
  return (key: string, raw: unknown, kind?: string, s?: Statement): string | undefined => {
    if (raw == null || raw === "") return undefined
    if (typeof raw === "boolean") return raw ? t("是", "Yes") : t("否", "No")
    if (
      (key === "owner" && ["tasks", "shipments", "rfq-files", "rfqs"].includes(kind || "")) ||
      (key === "actor" && ["payments", "remittances", "postings", "rfq-events"].includes(kind || "")) ||
      (key === "approved_by" && kind === "quotes") ||
      (["preparer", "reviewer"].includes(key) && kind === "bills")
    ) {
      const name = raw === s?.owner ? s?.owner_name : members.find((m) => m.id === Number(raw))?.name
      return name ? name + " · #" + raw : "#" + raw
    }
    if (key === "shipment" && raw === s?.shipment && s?.shipment_number)
      return s.shipment_number + (s.shipment_version ? " · v" + s.shipment_version : "")
    if (key === "charge" && s?.charge_number && raw === s.charge) return s.charge_number
    if (
      ["payment", "charge", "bill", "remittance", "shipment", "task", "quote"].includes(key) &&
      typeof raw === "string"
    ) {
      const pending = raw.match(/^\+[a-z_]+\.(\d+)$/)
      if (pending) return t("本次新增 · 第 " + pending[1] + " 项", "New in this action · " + pending[1])
    }
    if (
      s?.currency &&
      ["amount", "delta", "tax_delta", "tax", "estimate"].includes(key) &&
      (typeof raw === "number" || typeof raw === "string") &&
      /^-?\d+(\.\d+)?$/.test(String(raw))
    )
      return s.currency + " " + money(raw, s.currency)
    if (typeof raw === "string") return choice(t, key, raw, kind)
    return undefined
  }
}
