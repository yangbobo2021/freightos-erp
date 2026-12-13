// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Link, useParams } from "react-router-dom"
import { useApp, useLang, useQuery } from "../api"
import { leads, ops, timestamp } from "../labels"
import { modes, directions, categories, type Vocabulary } from "../movement"
import { Heading, Load, DetailList, Modal, Flag, Status, FormFooter, useSubmit } from "../ui"
import { Card } from "../panels"
import { names, Terms } from "./scope"
import { statuses, reasons, type Packet, type Payload } from "./transfer"
import { Receipts, Updates } from "./receipts"
import { AirBatches, OceanUnits } from "./prealert"
import { Receive, Result } from "./receive"
import { Compose } from "./compose"

const actions: Vocabulary = {
  publish: ["核准并发布", "Approve and release"],
  discard: ["撤稿", "Discard draft"],
  recall: ["撤回交接", "Recall"],
  return: ["退回发件方", "Return to sender"],
}
function Decide({ item: x, action, close }: { item: Packet; action: string; close: () => void }) {
  const { t } = useLang()
  const { api, refresh, notice } = useApp()
  const publish = action === "publish"
  const submit = useSubmit(async (form, key) => {
    const data = {
      ...Object.fromEntries(form),
      digest: x.digest,
      files_reviewed: form.has("files_reviewed"),
    }
    await api("transfers/" + x.id + "/" + action, { data, key, version: x.version })
    refresh()
    notice(t("交接已更新", "Transfer updated"))
    close()
  })
  return (
    <Modal title={t(...actions[action])} close={close} locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <b>
            {x.number} · v{x.revision} · {names(x)}
          </b>
          {publish && (
            <>
              <Terms scope={{ modes: [x.mode], fields: x.data.fields }} />
              <Flag>
                {t(
                  "核准即送达对方收件箱，请确认逐票复核了本版全部共享内容。",
                  "Approval immediately delivers this version to the destination inbox. Check every house and shared field.",
                )}
              </Flag>
              <label className="xl-check">
                <input type="checkbox" required />
                {t("我已逐项核对", "I verified the contents")} · {x.size}
                {t(" 票", " jobs")}
              </label>
              {x.data.documents?.length && (
                <label className="xl-check">
                  <input type="checkbox" name="files_reviewed" required />
                  {t(
                    "已检查原件全文，包括价格和联系方式，确认可向本代理提供",
                    "I checked the originals including any prices and contact data and authorize this agent to receive them",
                  )}
                </label>
              )}
            </>
          )}
          {action === "return" && (
            <label>
              {t("告知发方的原因", "Reason shared with sender")}
              <select name="result" required defaultValue="">
                <option value="">{t("请选择", "Select")}</option>
                {Object.entries(reasons).map(([k, v]) => (
                  <option value={k} key={k}>
                    {t(...v)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            {publish
              ? t("核验依据 · 仅本地", "Review evidence · private")
              : t("处理依据 · 仅本地", "Decision evidence · private")}
            <textarea name="evidence" required minLength={3} maxLength={500} />
          </label>
        </div>
        <FormFooter {...submit} close={close} submit={t(...actions[action])} danger={!publish} />
      </form>
    </Modal>
  )
}

export function Contents({ data: d, local }: { data: Payload; local?: (number | null)[] }) {
  const { t } = useLang()
  const { lane, master: m } = d
  return (
    <Card title={t("交接内容", "Transfer contents")}>
      <div className="stack">
        <DetailList
          items={[
            [
              t("来源", "Source"),
              (d.kind === "shipment" ? t("单票", "Shipment") : t("整份集运", "Consolidation")) +
                " · " +
                d.reference,
            ],
            [
              t("运输路线", "Itinerary"),
              t(...directions[lane.direction]) + " · " + lane.origin + " → " + lane.destination,
            ],
            [t("发件机构", "Sender"), names({ peer: d.from })],
            [t("收件机构", "Recipient"), names({ peer: d.to })],
          ]}
        />
        <Terms scope={{ modes: [lane.mode], fields: d.fields }} />
        {m && (
          <DetailList
            items={[
              [t("主单号", "Master"), m.mbl],
              [t("承运人", "Carrier"), m.carrier],
              [t("运输工具与班次", "Service"), m.vessel + " · " + m.voyage],
              [t("计划起讫", "ETD / ETA"), m.etd + " → " + m.eta],
            ]}
          />
        )}
        {m?.air && <AirBatches data={m.air} />}
        {m?.ocean && <OceanUnits data={m.ocean} />}
        {m && lane.mode === "ocean" && !m.ocean && (
          <Flag>
            {t(
              "未附完整逐箱预报。请核对主单、收发货人授权、订舱确认与实装数量。",
              "No complete unit manifest. Verify master and party scope, confirmed booking and packed amounts.",
            )}
          </Flag>
        )}
        {m && lane.mode === "air" && !m.air && (
          <Flag>
            {t(
              "未附完整的已确认分批计划，本次仅共享主单资料。",
              "No complete confirmed flight plan. Master information only.",
            )}
          </Flag>
        )}
        <div className="xl-houses">
          {d.houses.map((j, i) => (
            <article className="xl-house" key={j.number}>
              <div className="xl-route">
                #{i + 1} · {j.number} ·{" "}
                {j.direct ? t("直单", "Direct") : j.hbl || t("无分单号", "No house number")}
                {local?.[i] && (
                  <Link className="link" to={"/shipments/" + local[i]}>
                    {t("本地单票", "Local job")}
                  </Link>
                )}
              </div>
              <b>
                {j.goods} · {t(...categories[j.category])}
              </b>
              <p>
                {j.pieces}
                {t(" 件", " pcs")} · {j.weight} kg · {j.volume} m³ · {j.quantity} × {j.equipment}
              </p>
              {j.shipper && (
                <p>
                  {j.shipper} → {j.consignee}
                </p>
              )}
              {j.reference !== undefined && (
                <p>
                  {t("客户参考号", "Client reference")} · {j.reference || "—"}
                </p>
              )}
            </article>
          ))}
        </div>
      </div>
    </Card>
  )
}

export function ReadTransfer() {
  const { id } = useParams()
  const { t } = useLang()
  const { workspace } = useApp()
  const [action, set] = useState("")
  const { data: x, ...state } = useQuery<Packet>("transfers/" + id)
  if (!x) return <Load {...state} />
  const out = x.direction === "out",
    lead = leads.includes(workspace.role),
    operator = ops.includes(workspace.role),
    draft = x.state === "draft",
    sent = x.current && x.state === "sent"
  const list = "/handover/" + x.direction
  const close = () => set("")
  const act = (action: string) => (
    <button
      className={"btn " + (action === "publish" ? "primary" : "negative")}
      onClick={() => set(action)}
    >
      {t(...actions[action])}
    </button>
  )
  return (
    <>
      <Heading
        back={list}
        title={
          <>
            {x.number} · v{x.revision} <Status value={x.state} text={t(...statuses[x.state])} />
          </>
        }
        subtitle={names(x) + " · " + t(...modes[x.mode])}
        actions={
          <>
            {out && draft && lead && x.active && !x.own && act("publish")}
            {out && draft && (lead || x.own) && act("discard")}
            {out && sent && lead && act("recall")}
            {out && operator && x.current && x.active && (
              <button className="btn" onClick={() => set("correct")}>
                {t("准备更正", "Correct")}
              </button>
            )}
            {!out && sent && operator && x.active && (
              <button className="btn primary" onClick={() => set("receive")}>
                {t("核对接收", "Review receipt")}
              </button>
            )}
            {!out && sent && operator && x.active && act("return")}
          </>
        }
      />
      <div className="stack">
        {x.released && !x.current && (
          <Flag>{t("这是已被替代的历史版本。", "This version was superseded.")}</Flag>
        )}
        {!x.active && (
          <Flag danger>
            {t(
              "交接授权已失效，保留既有记录。",
              "Connection no longer active. Existing records are retained.",
            )}
          </Flag>
        )}
        {draft && (
          <Flag>
            {t(
              "草稿仅本机构可见，请由制单人以外的主管复核下列内容。",
              "Only your office sees this draft. Another lead must verify these contents.",
            )}
          </Flag>
        )}
        <Contents data={x.data} local={x.local} />
        {x.data.documents && <Receipts x={x} />}
        {x.progress && <Updates x={x} progress={x.progress} />}
        {x.arrival && (
          <Card title={t("本地接收记录", "Local receipt")}>
            <Result plan={x.arrival} />
          </Card>
        )}
        <Card
          title={t("版本与回执", "Revision and receipt")}
          actions={
            <>
              {x.previous && (
                <Link className="link" to={list + "/" + x.previous}>
                  {t("上一版", "Previous")}
                </Link>
              )}
              {x.next && (
                <Link className="link" to={list + "/" + x.next}>
                  {t("下一版", "Next")}
                </Link>
              )}
            </>
          }
        >
          <DetailList
            items={[
              [t("本地代理", "Local agent"), x.connection.agent.name + " · " + x.connection.number],
              [t("发布时间", "Released"), x.released && timestamp(x.released)],
              [t("回执", "Receipt"), x.receipt],
              [t("处理时间", "Responded"), x.answered && timestamp(x.answered)],
              ...(x.result
                ? [[t("退回原因", "Reason"), t(...reasons[x.result])] as [string, string]]
                : []),
              ...(out
                ? ([
                    [t("制单人", "Prepared by"), x.author],
                    [t("复核人", "Reviewed by"), x.reviewer],
                  ] as [string, string][])
                : []),
              ["SHA-256", <code className="xl-hash">{x.digest}</code>],
            ]}
          />
        </Card>
      </div>
      {action &&
        (action === "receive" ? (
          <Receive x={x} close={close} />
        ) : action === "correct" ? (
          <Compose link={x.connection} prior={x} close={close} />
        ) : (
          <Decide item={x} action={action} close={close} />
        ))}
    </>
  )
}
