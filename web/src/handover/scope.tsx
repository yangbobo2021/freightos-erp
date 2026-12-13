// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useLang } from "../api"
import { modes, type Vocabulary } from "../movement"
import { DetailList } from "../ui"
import { timestamp } from "../labels"

export const fields: Vocabulary = {
  parties: ["收发货人名称", "Shipper and consignee names"],
  references: ["客户参考号", "Client reference"],
  master: ["主单和订舱计划", "Master and booking plan"],
  documents: ["审核通过的交接文件", "Reviewed handover files"],
  progress: ["目的地进展回传", "Progress from destination"],
}
export const states: Vocabulary = {
  invited: ["等待接收", "Invited"],
  review: ["待发方核准", "Pending confirmation"],
  active: ["已生效", "Active"],
  closed: ["已终止", "Closed"],
  expired: ["已到期", "Expired"],
  changed: ["身份有变", "Identity changed"],
}
export type Scope = { modes: string[]; fields: string[] }
export type Offer = {
  kind: string
  version: number
  scope: Scope
  peer: { name: string; code: string; country: string }
  until: string
  zone: string
  claim_by: string | null
  state: string
}
export type Connection = Offer & {
  id: number
  number: string
  code: string
  agent: { id: number; name: string; number: string; registration: string }
  offer: Scope
  direction: "out" | "in"
}
export function names(value: Pick<Offer, "peer">) {
  return [value.peer.name, value.peer.code, value.peer.country].filter(Boolean).join(" · ")
}
export function summary(scope: Scope, t: (a: string, b: string) => string) {
  return scope.modes.map((m) => t(...modes[m])).join(" / ")
}
export function Terms({ scope, confirm = false }: { scope: Scope; confirm?: boolean }) {
  const { t } = useLang()
  return (
    <div className="xl-scope">
      <div>
        <b>{summary(scope, t)}</b>
        {confirm && <small>{t("本次选择", "Chosen")}</small>}
      </div>
      <p>{[t("基础资料", "Core fields"), ...scope.fields.map((v) => t(...fields[v]))].join(" · ")}</p>
    </div>
  )
}
export function Profile({ link }: { link: Offer }) {
  const { t } = useLang()
  return (
    <DetailList
      items={[
        [t("对方机构", "Counterparty"), names(link)],
        [
          t("关系", "Relationship"),
          link.kind === "group" ? t("集团内部", "Same group") : t("合作代理", "Agency"),
        ],
        [t("有效至", "Valid through"), link.until + " · " + link.zone],
        ...(link.claim_by
          ? [[t("最晚接收时间", "Accept by"), timestamp(link.claim_by)] as [string, string]]
          : []),
      ]}
    />
  )
}
export function SelectScope({
  scope,
  select,
  modesFixed = false,
}: {
  scope?: Scope
  select?: Scope
  modesFixed?: boolean
}) {
  const { t } = useLang()
  return (
    <>
      {!modesFixed && (
        <fieldset className="xl-choice">
          <legend>{t("运输方式 · 至少一项", "Modes · choose at least one")}</legend>
          {(scope?.modes || Object.keys(modes)).map((k) => (
            <label key={k}>
              <input
                name="modes"
                type="checkbox"
                value={k}
                defaultChecked={!!select?.modes.includes(k)}
              />
              {t(...modes[k])}
            </label>
          ))}
        </fieldset>
      )}
      <p className="xl-caption">
        {t(
          "基础资料含业务号、运输路线、分单号、货物及数量。按需另选以下字段，每次交接可再缩小范围。",
          "Core fields include job, route, house, cargo and quantities. Each transfer may narrow this selection.",
        )}
      </p>
      {(scope?.fields.length ?? 1) > 0 && (
        <fieldset className="xl-choice">
          <legend>{t("可选内容", "Optional fields")}</legend>
          {(scope?.fields || Object.keys(fields)).map((k) => (
            <label key={k}>
              <input
                name="fields"
                type="checkbox"
                value={k}
                defaultChecked={!!select?.fields.includes(k)}
              />
              {t(...fields[k])}
            </label>
          ))}
        </fieldset>
      )}
    </>
  )
}
