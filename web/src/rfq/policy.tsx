// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowUp, Plus, Trash2 } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { directions, modes } from "../movement"
import { FormFooter, Load, Modal, useSubmit } from "../ui"
import { Options } from "./common"
import type { Policy, Route } from "./data"

export function PolicyDialog({ close }: { close: () => void }) {
  const { t } = useLang()
  const { data, error, retry } = useQuery<Policy>("rfqs/policy")
  return (
    <Modal size="large" title={t("询价时限与分派", "Enquiry targets and routing")} close={close}>
      {data ? <Routing policy={data} close={close} /> : <Load error={error} retry={retry} />}
    </Modal>
  )
}

function Routing({ policy, close }: { policy: Policy; close: () => void }) {
  const { t } = useLang()
  const { api, notice, refresh, workspace } = useApp()
  const [routes, set] = useState(policy.routes)
  const edit = (i: number, value: Partial<Route>) =>
    set(routes.map((r, k) => (k === i ? { ...r, ...value } : r)))
  const up = (i: number) => {
    const next = [...routes]
    next.splice(i - 1, 2, routes[i], routes[i - 1])
    set(next)
  }
  const attempt = useSubmit(async (form, key) => {
    await api("rfqs/configure", {
      key,
      data: { version: policy.version, ...Object.fromEntries(form.entries()), routes },
    })
    notice(t("已更新新询价的时限与分派。", "Targets and routing saved for new enquiries."))
    refresh()
    close()
  })
  return (
    <form onSubmit={attempt.run}>
      <div className="modal-body stack rq-form">
        <div>
          <b>{workspace.name}</b>
          <p className="hint">
            {t(
              "只对新收到的询价生效。按来件时刻连续计时，含夜间和周末，单位为分钟。",
              "Applies to new enquiries only. Enter elapsed minutes from receipt, including nights and weekends.",
            )}
          </p>
        </div>
        <div className="rq-three">
          {(["reply_minutes", "price_minutes", "warning_minutes"] as const).map((k, i) => (
            <label key={k}>
              {
                [
                  t("首次响应", "First response"),
                  t("首次报价", "First quote"),
                  t("提前预警", "Warn before"),
                ][i]
              }
              <input type="number" name={k} min="1" max="43200" required defaultValue={policy[k]} />
            </label>
          ))}
        </div>
        <div>
          <h3>{t("自动分派顺序", "Routing order")}</h3>
          <p className="hint">
            {t(
              "从上至下，第一条匹配规则生效。未匹配或原经办人失效时由机构值班人负责分派。",
              "First matching rule wins. The duty dispatcher covers unmatched enquiries and inactive handlers.",
            )}
          </p>
        </div>
        {routes.map((rule, i) => (
          <div className="rq-route-edit" key={i}>
            <b>{i + 1}</b>
            <label>
              {t("方式", "Mode")}
              <select value={rule.mode} onChange={(e) => edit(i, { mode: e.target.value })}>
                <option value="">{t("不限", "Any")}</option>
                <Options words={modes} />
              </select>
            </label>
            <label>
              {t("方向", "Direction")}
              <select value={rule.direction} onChange={(e) => edit(i, { direction: e.target.value })}>
                <option value="">{t("不限", "Any")}</option>
                <Options words={directions} />
              </select>
            </label>
            <label>
              {t("负责人", "Owner")}
              <select
                value={rule.owner || ""}
                onChange={(e) => edit(i, { owner: Number(e.target.value) })}
                required
              >
                <option value="">{t("选择负责人", "Choose owner")}</option>
                {rule.owner > 0 && !policy.staff.some((m) => m.id === rule.owner) && (
                  <option disabled value={rule.owner}>
                    {t("已失效", "Unavailable")} #{rule.owner}
                  </option>
                )}
                {policy.staff.map((m) => (
                  <option value={m.id} key={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="actions">
              <button
                type="button"
                className="icon"
                disabled={i === 0}
                onClick={() => up(i)}
                aria-label={t("上移规则", "Move rule up")}
              >
                <ArrowUp size={16} />
              </button>
              <button
                type="button"
                className="icon"
                onClick={() => set(routes.filter((_, k) => k !== i))}
                aria-label={t("删除规则", "Remove rule")}
              >
                <Trash2 size={15} />
              </button>
            </div>
          </div>
        ))}
        <div className="actions">
          <button
            type="button"
            className="btn"
            disabled={routes.length >= 60}
            onClick={() => set([...routes, { mode: "", direction: "", owner: 0 }])}
          >
            <Plus size={16} />
            {t("添加分派规则", "Add rule")}
          </button>
          {!routes.length && (
            <small>
              {t("全部新询价由值班人负责分派", "The duty dispatcher handles all new enquiries")}
            </small>
          )}
        </div>
        <label>
          {t("变更依据", "Reason for change")}
          <textarea name="reason" required maxLength={300} rows={2} />
        </label>
      </div>
      <FormFooter
        close={close}
        busy={attempt.busy}
        error={attempt.error}
        submit={t("保存新规则", "Save rules")}
      />
    </form>
  )
}
