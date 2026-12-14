// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useApp, useLang, useQuery } from "../api"
import { AirBatches, OceanUnits, ServiceReview } from "./prealert"
import { CustomerField, ShipmentField } from "../editor"
import { directions, stageName, type Vocabulary } from "../movement"
import { fields, stages } from "../labels"
import { Load, Modal, FormFooter, Flag, Pager, useSubmit } from "../ui"
import type { Packet, Decision, Review, Hint, Mapping, House } from "./transfer"

const actions: Vocabulary = {
  create: ["新建待订舱单票", "Create draft job"],
  link: ["关联原单", "Link existing job"],
  complete: ["补全缺失项", "Fill missing fields"],
  compare: ["仅登记更正，保留原单", "Record correction only"],
}
const reasons: Vocabulary = {
  previous: ["原接收单", "Previous receipt"],
  house: ["分单号", "House number"],
  reference: ["客户参考", "Client reference"],
  quantity: ["件重尺", "Quantities"],
  goods: ["品名", "Goods"],
}
export function Result({ plan }: { plan: Decision }) {
  const { t } = useLang()
  function label(k: string) {
    return fields[k] ? t(...fields[k]) : k
  }
  return (
    <div className="stack">
      <b>
        {t("本地方向", "Local flow")} · {t(...directions[plan.direction])}
      </b>
      {plan.transport && <ServiceReview plan={plan} />}
      <div className="xl-houses">
        {plan.rows.map((r) => (
          <article key={r.position} className="xl-house">
            <div className="xl-route">
              {r.source} → {r.job || t("新单", "New")}
            </div>
            <b>
              {r.action === "create" && plan.direction === "import"
                ? t("新建待预报单票", "Create job awaiting pre-alert")
                : t(...actions[r.action])}{" "}
              · {r.customer}
            </b>
            <p>
              {r.shipper} → {r.consignee}
            </p>
            {!!r.adds.length && (
              <p>
                {t("拟补齐", "Fields to fill")} · {r.adds.map(label).join(" / ")}
              </p>
            )}
            {!!r.overlaps.length && (
              <Flag danger>
                {t("疑似重复", "Possible duplicates")} · {r.overlaps.join(" / ")}
              </Flag>
            )}
            {Object.entries(r.differences).map(([k, [before, after]]) => (
              <p key={k} className="xl-warning">
                {label(k)} · {t("本地", "Local")} {before || "—"} / {t("收到", "Incoming")}{" "}
                {after || "—"}
              </p>
            ))}
          </article>
        ))}
      </div>
    </div>
  )
}

function MappingRow({
  h,
  hint,
  row,
  set,
  fallback,
}: {
  h: House
  hint: Hint
  row: Mapping
  set: (changes: Partial<Mapping>) => void
  fallback: number | null
}) {
  const { t } = useLang()
  return (
    <section className="xl-map stack">
      <div>
        <div className="xl-route">
          #{row.position} · {h.number} ·{" "}
          {h.hbl || (h.direct ? t("直单", "Direct") : t("无分单号", "No house number"))}
        </div>
        <b>
          {h.goods} · {h.pieces}
          {t(" 件", " pcs")} · {h.weight} kg · {h.volume} m³
        </b>
        {h.shipper && (
          <p className="xl-caption">
            {h.shipper} → {h.consignee}
          </p>
        )}
        {h.reference && <p className="xl-caption">{h.reference}</p>}
      </div>
      {hint.review && (
        <Flag>
          {t("专项货物须关联已在本地核验的单票。", "Link a locally reviewed job for this cargo.")}
        </Flag>
      )}
      {!!hint.choices.length && (
        <div className="xl-matches">
          <small>{t("本地候选 · 点击采用客户和单票", "Use a local candidate and its customer")}</small>
          {hint.choices.map((v) => (
            <button
              key={v.id}
              type="button"
              aria-pressed={v.id === row.shipment}
              onClick={() => set({ shipment: v.id, customer: v.customer })}
            >
              <b>
                {v.number} · {v.name}
              </b>
              <small>
                {t(...directions[v.direction])} · {stageName(t, v.stage, v) || t(...stages[v.stage])} ·{" "}
                {v.signals.map((s) => t(...reasons[s])).join(" + ")}
              </small>
            </button>
          ))}
        </div>
      )}
      <div className="form-grid">
        <div>
          <CustomerField value={row.customer} update={(customer) => set({ customer })} />
          {!row.customer && fallback && <small>{t("沿用上方默认客户", "Using default customer")}</small>}
        </div>
        <div>
          <ShipmentField value={row.shipment} update={(shipment) => set({ shipment })} />
          <small>{t("留空将新建本地单票", "Leave blank for a new job")}</small>
        </div>
        {!h.shipper && (
          <>
            <label>
              {t("本地发货人", "Local shipper")}
              <input
                value={row.shipper}
                maxLength={180}
                required={!row.shipment}
                onChange={(e) => set({ shipper: e.target.value })}
              />
            </label>
            <label>
              {t("本地收货人", "Local consignee")}
              <input
                value={row.consignee}
                maxLength={180}
                required={!row.shipment}
                onChange={(e) => set({ consignee: e.target.value })}
              />
            </label>
          </>
        )}
      </div>
    </section>
  )
}

type Props = { x: Packet; close: () => void }

export function Receive({ x, close }: Props) {
  const { t } = useLang()
  const { data, ...state } = useQuery<{ hints: Hint[] }>("transfers/" + x.id + "/matches")
  return data ? (
    <Wizard x={x} hints={data.hints} close={close} />
  ) : (
    <Modal title={t("核对接收", "Review receipt")} close={close}>
      <Load {...state} />
    </Modal>
  )
}

function Wizard({ x, close, hints }: Props & { hints: Hint[] }) {
  const { t } = useLang()
  const { api, refresh, notice } = useApp()
  const available = x.data.master?.air ? "air" : x.data.master?.ocean ? "ocean" : ""
  const [method, choose] = useState("jobs")
  const [direction, pick] = useState(x.data.lane.direction === "domestic" ? "domestic" : "import")
  const [fallback, select] = useState<number | null>(null)
  const [rows, update] = useState<Mapping[]>(() =>
    hints.map((h) => {
      const prior = h.choices.find((v) => v.signals.includes("previous"))
      return {
        position: h.position,
        customer: prior?.customer || null,
        shipment: prior?.id || null,
        shipper: "",
        consignee: "",
      }
    }),
  )
  const [page, go] = useState(1)
  const [plan, check] = useState<Review>()
  const submit = useSubmit(async (form, key) => {
    const mapped = rows.map((r) => ({ ...r, customer: r.customer || fallback }))
    const missing = mapped.find(
      (r) =>
        !r.customer ||
        (!r.shipment && !x.data.houses[r.position - 1].shipper && !(r.shipper && r.consignee)),
    )
    if (missing) {
      go(Math.ceil(missing.position / 8))
      throw new Error(
        t("请核对本地客户或收发货人", "Check the local customer and parties") +
          " · #" +
          missing.position,
      )
    }
    const data = {
      rows: mapped,
      direction,
      method,
      evidence: form.get("evidence"),
      snapshot: plan?.snapshot,
      checked: form.has("checked"),
    }
    const response = await api<Review>("transfers/" + x.id + (plan ? "/receive" : "/preview"), {
      data,
      key,
      version: x.version,
    })
    if (!plan) {
      check(response)
      return
    }
    refresh()
    close()
    notice(t("已登记接收回执", "Local receipt recorded"))
  })
  return (
    <Modal
      title={plan ? t("确认接收方案", "Confirm local receipt") : t("核对接收", "Review receipt")}
      size="large"
      close={close}
      locked={submit.busy}
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack" key={plan ? "preview" : "map"}>
          {plan ? (
            <>
              <div>
                <button className="plain link" type="button" onClick={() => check(undefined)}>
                  {t("返回调整", "Adjust mapping")}
                </button>
              </div>
              <Result plan={plan} />
              {plan.confirmation && (
                <label className="xl-check">
                  <input type="checkbox" name="checked" required />
                  {plan.transport
                    ? t(
                        "已核实代理实订、当地资料和差异，按预报建档",
                        "I verified the partner booking and all local discrepancies",
                      )
                    : t("已逐项核对差异和疑似重复项", "I checked discrepancies and possible duplicates")}
                </label>
              )}
              <label>
                {t("接收依据 · 仅本地", "Receipt evidence · private")}
                <textarea
                  name="evidence"
                  required
                  minLength={3}
                  maxLength={method === "ocean" ? 300 : 500}
                />
              </label>
            </>
          ) : (
            <>
              {available && (
                <>
                  <label>
                    {t("接收方式", "Receive as")}
                    <select
                      value={method}
                      name="method"
                      onChange={(e) => {
                        choose(e.target.value)
                        if (
                          e.target.value !== "jobs" &&
                          !["import", "cross_trade", "transit"].includes(direction)
                        )
                          pick("import")
                      }}
                    >
                      <option value="jobs">{t("仅核对单票", "Jobs only")}</option>
                      <option value={available}>
                        {available === "ocean"
                          ? t("按海运逐箱预报建档", "Ocean pre-alert by container")
                          : t("按空运实订预报建档", "Air pre-alert with confirmed space")}
                      </option>
                    </select>
                  </label>
                  {method === "air" && x.data.master?.air && <AirBatches data={x.data.master.air} />}
                  {method === "ocean" && x.data.master?.ocean && (
                    <OceanUnits data={x.data.master.ocean} />
                  )}
                </>
              )}
              {method === "jobs" ? (
                <Flag>
                  {t(
                    "请选择本地客户。关联已有单票时只补齐缺失项。",
                    "Choose local customers. Only missing fields on existing jobs will be filled. ",
                  )}
                  {direction === "import"
                    ? t("新票保留待预报状态。", "New jobs await pre-alert.")
                    : t("新票保留待订舱状态。", "New jobs await booking.")}
                </Flag>
              ) : (
                <Flag>
                  {method === "ocean"
                    ? t(
                        "确认后建立代理订舱和预报箱单。后续交货、核重或放行仍须单独核实。",
                        "Creates an agent booking and unit manifest. Verify handover, mass and release independently.",
                      )
                    : t(
                        "确认后创建外部主单和预报批次。新班次仅供跟踪，不占用本站舱位，也不生成实物交接。",
                        "Creates an external master and partner batches. New flights are for tracking only. No local space or physical events are recorded.",
                      )}
                </Flag>
              )}
              <div className="form-grid">
                <label>
                  {t("本地方向", "Local flow")}
                  <select name="direction" value={direction} onChange={(e) => pick(e.target.value)}>
                    {Object.entries(directions)
                      .filter(
                        ([k]) => method === "jobs" || ["import", "cross_trade", "transit"].includes(k),
                      )
                      .map(([k, v]) => (
                        <option value={k} key={k}>
                          {t(...v)}
                        </option>
                      ))}
                  </select>
                </label>
                {x.size > 1 && (
                  <div>
                    <CustomerField value={fallback} update={select} />
                    <small>
                      {t("默认客户 · 只用于下方未指定的行", "Default for unmapped rows only")}
                    </small>
                  </div>
                )}
              </div>
              {rows.slice((page - 1) * 8, page * 8).map((r) => (
                <MappingRow
                  key={r.position}
                  h={x.data.houses[r.position - 1]}
                  hint={hints[r.position - 1]}
                  row={r}
                  fallback={fallback}
                  set={(change) =>
                    update((prev) =>
                      prev.map((v) => (v.position === r.position ? { ...v, ...change } : v)),
                    )
                  }
                />
              ))}
              {rows.length > 8 && <Pager page={page} total={rows.length} limit={8} onPage={go} />}
            </>
          )}
        </div>
        <FormFooter
          {...submit}
          close={close}
          submit={plan ? t("确认接收", "Receive") : t("预览接收", "Preview receipt")}
        />
      </form>
    </Modal>
  )
}
