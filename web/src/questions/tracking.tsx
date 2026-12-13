// SPDX-FileCopyrightText: 2026 yangbobo2021
import { PackageSearch, X } from "lucide-react"
import { useLang } from "../api"

export type TrackingKey = { kind: string; value: string }

export function TrackingForm({
  current,
  busy,
  change,
  submit,
}: {
  current: TrackingKey
  busy: boolean
  change: (next?: TrackingKey) => void
  submit: (question: string, key: TrackingKey) => void
}) {
  const { t } = useLang()
  const options = [
    ["any", t("所有编号", "All references")],
    ["mawb", t("航空主单 MAWB", "MAWB")],
    ["hawb", t("航空分单 HAWB", "HAWB")],
    ["master", t("主提单 MBL", "Master bill")],
    ["house", t("分提单 HBL", "House bill")],
    ["container", t("箱号", "Container")],
    ["carrier", t("承运跟踪号", "Tracking number")],
    ["booking", t("订舱号", "Booking")],
    ["customer", t("客户参考号", "Client reference")],
    ["transport", t("运单号", "Waybill")],
    ["consol", t("集运号", "Consolidation")],
  ]
  const value = current.value.trim()
  return (
    <form
      className="tracking-form"
      onSubmit={(e) => {
        e.preventDefault()
        const caption = options.find((x) => x[0] === current.kind)?.[1]
        if (!busy && value) submit(caption + " · " + value, { kind: current.kind, value })
      }}
    >
      <div>
        <b>
          <PackageSearch size={16} />
          {t("按编号查件", "Track by reference")}
        </b>
        <button
          type="button"
          className="plain"
          disabled={busy}
          onClick={() => change()}
          aria-label={t("返回提问", "Back to questions")}
        >
          <X size={17} />
        </button>
      </div>
      <div className="tracking-fields">
        <select
          aria-label={t("编号类型", "Reference type")}
          disabled={busy}
          value={current.kind}
          onChange={(e) => change({ ...current, kind: e.target.value })}
        >
          {options.map(([id, label]) => (
            <option value={id} key={id}>
              {label}
            </option>
          ))}
        </select>
        <input
          autoFocus
          value={current.value}
          required
          maxLength={160}
          disabled={busy}
          autoComplete="off"
          placeholder={t("粘贴完整编号", "Full reference")}
          aria-label={t("运输编号", "Freight reference")}
          onChange={(e) => change({ ...current, value: e.target.value })}
        />
        <button type="submit" className="btn primary" disabled={busy || !value}>
          {t("查件", "Track")}
        </button>
      </div>
    </form>
  )
}
