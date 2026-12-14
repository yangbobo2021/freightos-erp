// SPDX-FileCopyrightText: 2026 yangbobo2021
import { CircleAlert, CircleCheck, History } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { useApp, useLang, useQuery } from "../api"
import { finance, leads } from "../labels"
import { Card, type Dispatch } from "../panels"
import { Flag, Load, Modal, Pager } from "../ui"
import {
  decisions,
  heading,
  phases,
  policies,
  type Declaration,
  type Decision,
  type File,
  type Side,
  type Summary,
} from "./basis"
import { Clues } from "./clues"
import { Evidence, Explain } from "./explain"
import "./feecheck.css"

export function Advisory({ fees }: { fees: Summary }) {
  const { t } = useLang()
  const missing = fees.missing.filter((key) => !fees.required.includes(key))
  if (!missing.length) return null
  return (
    <Link to="?tab=charges" className="fee-advice">
      <b>{missing.map((side) => heading(t, side)).join(" / ")}</b>
      <span>{t("请核实未录费用，当前仅提醒。", "Verify missing charges. Advisory only.")}</span>
    </Link>
  )
}
export function FinalCheck({ id }: { id: number }) {
  const { t } = useLang()
  const result = useQuery<{ fees?: Summary }>("shipments/" + id + "/closeout")
  if (!result.data) return <Load {...result} />
  const fees = result.data.fees
  if (!fees?.missing.length) return null
  return (
    <Flag danger={!!fees.required.length}>
      {fees.missing.map((side) => (
        <p key={side}>
          {heading(t, side)} · {phases(t)[fees.sides[side].state]} ·{" "}
          {fees.required.includes(side)
            ? t("结案前须核实", "Required before closeout")
            : t("建议先核实", "Check before proceeding")}
        </p>
      ))}
      {t(
        "可在费用页登记费用或提出说明。",
        "Record the charge or explain its absence on the Charges tab.",
      )}
    </Flag>
  )
}

function HistoryList({ file, close }: { file: File; close: () => void }) {
  const [page, set] = useState(1)
  const { t } = useLang()
  const result = useQuery<File>(page === 1 ? null : "fee-checks/" + file.shipment + "?page=" + page)
  const data = page === 1 ? file.history : result.data?.history
  return (
    <Modal title={t("计费依据记录", "Billing history") + " · " + file.number} close={close}>
      <div className="modal-body stack">
        {data ? (
          <>
            {data.results.map((x) => (
              <section key={x.id}>
                <small>{heading(t, x.direction)}</small>
                <Evidence x={x} />
              </section>
            ))}
            {data.count > 30 && <Pager page={page} total={data.count} onPage={set} />}
          </>
        ) : (
          <Load {...result} />
        )}
      </div>
    </Modal>
  )
}
export function FeeCheck({
  id,
  run,
  withoutDelivery,
}: {
  id: number
  run: Dispatch
  withoutDelivery?: boolean
}) {
  const { t } = useLang(),
    { workspace: ws } = useApp()
  const [explain, set] = useState<Side>(),
    [history, show] = useState(false)
  const path = "fee-checks/" + id
  const result = useQuery<File>(path)
  const data = result.data
  const writable = finance.includes(ws.role)
  if (!data || result.loading) return <Load {...result} />
  function resolve(x: Declaration, action: Decision) {
    run({
      title: decisions(t)[action] + " · " + heading(t, x.direction),
      path: path + "/review/" + x.id,
      version: x.version,
      values: { action },
      danger: action === "revoke",
      body: (
        <>
          <Evidence x={x} />
          {data && action === "approve" && <Clues file={data} only={x.direction} />}
          <Flag>
            {t(
              "只记录本票计费依据，原账、毛利和资金流水不变。",
              "Records the billing basis only. Bills, margin and cash remain unchanged.",
            )}
          </Flag>
        </>
      ),
      inputs: [{ key: "reason", label: t("处理意见", "Decision notes"), type: "area" }],
      submit: decisions(t)[action],
    })
  }
  return (
    <Card
      title={
        withoutDelivery
          ? t("未交付计费核对", "Billing without delivery")
          : t("签收后计费核对", "Billing after delivery")
      }
      actions={
        <>
          {" "}
          <small>{policies(t)[data.policy]}</small>
          {!!data.history.count && (
            <button type="button" className="btn tiny" onClick={() => show(true)}>
              <History size={14} />
              {t("依据记录", "History")} · {data.history.count}
            </button>
          )}
        </>
      }
    >
      <div className="fee-review">
        {(["AR", "AP"] as const).map((side) => {
          const check = data.sides[side],
            x = data.active.find((v) => v.id === check.basis)
          return (
            <section
              key={side}
              className={check.covered ? "verified" : "verify"}
              aria-label={heading(t, side)}
            >
              <div className="fee-state">
                {check.covered ? <CircleCheck size={17} /> : <CircleAlert size={17} />}
                <strong>{heading(t, side)}</strong>
                <span>{phases(t)[check.state]}</span>
              </div>
              {check.count > 0 ? (
                <small>
                  {t(
                    "费用 " + check.count + " 笔，其中预估 " + check.estimates + " 笔",
                    check.count + " charges · " + check.estimates + " estimated",
                  )}
                </small>
              ) : (
                !x && (
                  <small>
                    {t("核对报价、委托及结算约定。", "Check the quote, orders and billing terms.")}
                  </small>
                )
              )}
              {x && (
                <>
                  <Evidence x={x} />
                  {check.stale && (
                    <span className="fee-warn">
                      {check.count
                        ? t(
                            "已按实际费用核对，原说明不再适用。",
                            "Using recorded charges. Earlier basis no longer applies.",
                          )
                        : t(
                            "业务或关联费用已变化，请重新核对。",
                            "The file or linked charge changed. Check it again.",
                          )}
                    </span>
                  )}
                </>
              )}
              {writable && (
                <div className="actions">
                  {!x && !check.count && (
                    <button type="button" className="btn tiny" onClick={() => set(side)}>
                      {t("说明未录费用", "Explain absence")}
                    </button>
                  )}
                  {x?.state === "pending" &&
                    (x.mine ? (
                      <button className="plain" onClick={() => resolve(x, "withdraw")}>
                        {decisions(t).withdraw}
                      </button>
                    ) : (
                      <>
                        {!check.stale && (
                          <button className="btn tiny primary" onClick={() => resolve(x, "approve")}>
                            {decisions(t).approve}
                          </button>
                        )}
                        <button className="btn tiny" onClick={() => resolve(x, "return")}>
                          {decisions(t).return}
                        </button>
                      </>
                    ))}
                  {x?.state === "approved" && leads.includes(ws.role) && (
                    <button className="plain" onClick={() => resolve(x, "revoke")}>
                      {decisions(t).revoke}
                    </button>
                  )}
                </div>
              )}
            </section>
          )
        })}
      </div>
      <Clues file={data} />
      <small className="fee-foot">
        {t(
          "只核对本票是否留有服务费用或已核准依据，代收代付除外。请另核实金额和核销情况。",
          "Checks for service charges or an approved explanation. Excludes pass-throughs. Verify amounts and settlement separately.",
        )}
      </small>
      {explain && <Explain data={data} direction={explain} close={() => set(undefined)} />}
      {history && <HistoryList file={data} close={() => show(false)} />}
    </Card>
  )
}
