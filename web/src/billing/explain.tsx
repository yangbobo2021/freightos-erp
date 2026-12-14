// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link } from "react-router-dom"
import { queryString, useApp, useDebounced, useLang, useQuery } from "../api"
import { money, timestamp } from "../labels"
import type { Page } from "../types"
import { Flag, FormFooter, Load, Modal, Pager, useSubmit } from "../ui"
import {
  explanations,
  heading,
  reviews,
  type Anchor,
  type Choice,
  type Declaration,
  type File,
  type Reason,
  type Side,
} from "./basis"

function Reference({ x }: { x: Anchor }) {
  return (
    <>
      <b>
        {x.number} · {x.job}
      </b>
      {" · "}
      {x.party}
      <small>
        {x.reference !== x.number && x.reference + " · "}
        {x.issue_on} · {x.code} · {x.item} · {x.currency} {money(x.amount, x.currency)}
      </small>
    </>
  )
}
export function Evidence({ x }: { x: Declaration }) {
  const { t } = useLang()
  return (
    <div className="fee-evidence">
      <b>
        {x.number} · {explanations(t)[x.kind]} · {reviews(t)[x.state]}
      </b>
      <span>
        {x.reason} · {t("凭据", "Evidence")} {x.evidence}
      </span>
      {x.source && (
        <Link className="link" to={"/bills/" + x.source.bill}>
          <Reference x={x.source} />
        </Link>
      )}
      <small>
        {x.applicant} · {timestamp(x.created_at)}
      </small>
      {x.reviewed_at && (
        <small>
          {x.reviewer} · {timestamp(x.reviewed_at)} · {x.opinion}
        </small>
      )}
      {x.revoked_at && (
        <small>
          {x.revoked_by} · {timestamp(x.revoked_at)} · {x.revocation}
        </small>
      )}
    </div>
  )
}

function SelectCharge({
  path,
  direction,
  value,
  change,
}: {
  path: string
  direction: Side
  value?: Choice
  change: (v?: Choice) => void
}) {
  const { t } = useLang()
  const [q, search] = useState(""),
    [page, set] = useState(1)
  const limit = 5,
    term = useDebounced(q)
  const choices = useQuery<Page<Choice>>(
    value ? null : path + "/anchors?" + queryString({ direction, q: term, page, limit }),
  )
  if (value)
    return (
      <div className="fee-evidence">
        <Reference x={value} />
        <button type="button" className="plain" onClick={() => change()}>
          {t("重新选择", "Choose another")}
        </button>
      </div>
    )
  return (
    <div className="fee-sources">
      <label>
        {t("查找其他单票上的已核准费用", "Find an approved charge on another shipment")}
        <input
          type="search"
          value={q}
          maxLength={120}
          onChange={(e) => {
            search(e.currentTarget.value)
            set(1)
          }}
          placeholder={t("账单、单票、往来方或费用编号", "Bill, shipment, party or charge")}
        />
      </label>
      {choices.loading || !choices.data || term !== q ? (
        <Load {...choices} />
      ) : !choices.data.count ? (
        <p className="hint">
          {direction === "AR"
            ? t("未找到同一客户可关联的应收账单。", "No eligible receivable for this customer.")
            : t(
                "未找到同一客户或同一集运的应付账单。",
                "No eligible payable for this customer or consolidation.",
              )}
        </p>
      ) : (
        <>
          {choices.data.results.map((x) => (
            <button type="button" key={x.id} onClick={() => change(x)}>
              <Reference x={x} />
            </button>
          ))}
          {choices.data.count > limit && (
            <Pager page={page} total={choices.data.count} limit={limit} onPage={set} />
          )}
        </>
      )}
    </div>
  )
}
export function Explain({ data, direction, close }: { data: File; direction: Side; close: () => void }) {
  const { t } = useLang(),
    { api, notice, refresh } = useApp()
  const path = "fee-checks/" + data.shipment
  const options: Reason[] =
    direction === "AR" ? ["waived", "combined"] : ["direct", "internal", "combined"]
  const [kind, set] = useState<Reason | "">(""),
    [choice, choose] = useState<Choice>()
  const submit = useSubmit(async (form, key) => {
    if (!kind || (kind === "combined" && !choice))
      throw new Error(t("请完整选择计费依据。", "Complete the billing basis."))
    await api(path, {
      key,
      version: data.version,
      data: {
        direction,
        kind,
        anchor: choice?.id,
        stamp: choice?.stamp,
        reason: form.get("reason"),
        evidence: form.get("evidence"),
      },
    })
    notice(t("已提交，请由另一位财务或主管复核。", "Submitted for independent review."))
    refresh()
    close()
  })
  return (
    <Modal
      title={t("说明未录费用", "Explain missing charges") + " · " + heading(t, direction)}
      close={close}
      locked={submit.busy}
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <Flag>
            {data.number} ·{" "}
            {t(
              "确实需要收付时，请直接登记费用。本申请不产生账单或资金流水。",
              "Record any charges due on this shipment directly. This request creates no bill or payment.",
            )}
          </Flag>
          <label>
            {t("结算约定", "Arrangement")}
            <select
              required
              value={kind}
              onChange={(e) => {
                set(e.target.value as Reason | "")
                choose(undefined)
              }}
            >
              <option value="">{t("请选择约定", "Select an arrangement")}</option>
              {options.map((k) => (
                <option key={k} value={k}>
                  {explanations(t)[k]}
                </option>
              ))}
            </select>
          </label>
          {kind === "combined" && (
            <SelectCharge path={path} direction={direction} value={choice} change={choose} />
          )}
          <label>
            {t("原因及范围", "Reason and scope")}
            <textarea name="reason" required maxLength={300} />
          </label>
          <label>
            {t("合同或确认凭据", "Agreement or confirmation reference")}
            <input name="evidence" required maxLength={300} />
          </label>
        </div>
        <FormFooter
          busy={submit.busy}
          close={close}
          error={submit.error}
          submit={t("提交复核", "Submit for review")}
        />
      </form>
    </Modal>
  )
}
