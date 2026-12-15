// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Service } from "./service"
import { ArrowRight, Search, Settings2 } from "lucide-react"
import { useApp, useLang, useQuery, queryString } from "../api"
import { ops, timestamp, type T } from "../labels"
import { Heading, Flag, Load, Status, Modal, FormFooter, useSubmit } from "../ui"
import { Card } from "../panels"
import { root, path, type Detail, type Inputs } from "./types"
import { field, modes, progress } from "./text"
import Source, { Evidence } from "./source"
import Review from "./review"
import { Actions } from "./impact"
import { CallHistory, CallReview } from "./calls"
import Proofs from "./proofs"
import type { Mode } from "./types"

type Update = "assign" | "dismiss" | "finish" | "reopen" | "reroute"
const names = (t: T): Record<Update, string> => ({
  assign: t("更改分工与期限", "Change owner or deadline"),
  dismiss: t("无需办理，归档", "File without changes"),
  finish: t("所有事项已核对", "Finish review"),
  reopen: t("重新核对", "Reopen notice"),
  reroute: t("更正来件用途", "Change workflow"),
})

function Manage({ item, close, reset }: { item: Detail; close: () => void; reset: () => void }) {
  const { workspace, members, api, refresh, notice } = useApp(),
    { t } = useLang()
  const actions: Update[] =
    item.state === "open" ? ["assign", item.applied ? "finish" : "dismiss"] : ["reopen"]
  if (item.state === "open" && !item.applied) actions.push("reroute")
  const [action, setAction] = useState<Update>(actions[0])
  const targets = (Object.keys(modes(t)) as Mode[]).filter(
    (m) => m !== item.mode && (ops.includes(workspace.role) || m !== "ocean"),
  )
  const [mode, selectMode] = useState<Mode>(targets[0])
  const save = useSubmit(async (form, key) => {
    await api(path(item.id) + "/decide", {
      key,
      version: item.version,
      data: {
        ...Object.fromEntries(form),
        operation: action,
        ...(action === "reroute" ? { mode } : {}),
      },
    })
    close()
    reset()
    refresh()
    notice(t("已更新通知记录", "Notice updated"))
  })
  const eligible = members.filter(
    (m) => m.active && (ops.includes(m.role) || (item.mode !== "ocean" && m.role === "dispatch")),
  )
  return (
    <Modal close={close} locked={save.busy} title={t("处理来件", "Manage notice")}>
      <form onSubmit={save.run}>
        <div className="modal-body form-grid">
          <label className="full">
            {t("办理方式", "Action")}
            <select value={action} onChange={(e) => setAction(e.target.value as Update)}>
              {actions.map((a) => (
                <option key={a} value={a}>
                  {names(t)[a]}
                </option>
              ))}
            </select>
          </label>
          {action === "assign" && (
            <>
              <label>
                {t("经办人", "Owner")}
                <select
                  name="owner"
                  required
                  defaultValue={eligible.some((m) => m.id === item.owner) ? item.owner : ""}
                >
                  <option value="">{t("选择在岗成员", "Choose an active member")}</option>
                  {eligible.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name || m.username}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("核对截止日", "Review by")}
                <input type="date" name="due_on" required defaultValue={item.due_on} />
              </label>
            </>
          )}
          {action === "reroute" && (
            <>
              <label className="full">
                {t("改分到", "Move to")}
                <select value={mode} onChange={(e) => selectMode(e.target.value as Mode)}>
                  {targets.map((m) => (
                    <option key={m} value={m}>
                      {modes(t)[m]}
                    </option>
                  ))}
                </select>
              </label>
              <Flag>
                {t(
                  "将改分到" + modes(t)[mode] + "，由你接手核对。原始文件会保留。",
                  "Transfer to " +
                    modes(t)[mode] +
                    ". You will take over review. The original file will be retained.",
                )}
              </Flag>
            </>
          )}
          {action === "reopen" && (
            <Flag>
              {t(
                "重新打开来件会保留已执行的改期、实船回执和签收凭单。",
                "Reopening preserves applied changes, vessel events and recorded receipts.",
              )}
            </Flag>
          )}
          <label className="full">
            {t("办理原因", "Reason")}
            <textarea required name="reason" maxLength={300} rows={3} />
          </label>
        </div>
        <FormFooter
          close={close}
          busy={save.busy}
          error={save.error}
          submit={t("确认办理", "Confirm action")}
        />
      </form>
    </Modal>
  )
}

function Log({ item }: { item: Detail }) {
  const { t } = useLang()
  const verbs: Record<string, string> = {
    ...names(t),
    apply: t("已执行改期", "Posted change"),
    "read-pod": t("辅助读取签收信息", "Model reading"),
    "confirm-pod": t("已登记签收", "Receipts recorded"),
    "confirm-call": t("已登记实船回执", "Vessel event posted"),
    receive: t("登记原件", "Received"),
    duty_owner: t("岗位交接", "Duty transfer"),
    scan: t("本机识别", "Scanned locally"),
  }
  return (
    <details className="chg-log">
      <summary>
        {t("办理记录", "Activity")} · {item.history.length}
      </summary>
      {item.history.map(({ at, actor, action, detail }, i) => (
        <div key={i}>
          <b>{verbs[action] || action}</b> · {actor} <small>{timestamp(at)}</small>
          {detail.mode && <span> · {modes(t)[detail.mode as Mode] || detail.mode}</span>}
          {detail.owner && (
            <span>
              {" "}
              · {detail.owner} {detail.due_on}
            </span>
          )}
          {detail.target && <span> · {detail.target}</span>}
          {detail.reason && <p>{detail.reason}</p>}
        </div>
      ))}
    </details>
  )
}

const none: Inputs = { hint: "", service_on: "" }
type Selector = { item: Detail; query: Inputs; search: (d: Inputs) => void; pick: (id: number) => void }
function Candidates({ item, query, search, pick }: Selector) {
  const { t } = useLang()
  const { results, count, limited, unmatched, multiple, overflow } = item.options
  const filtered = Boolean(query.hint || query.service_on)
  const usable = results.some((c) => !c.disabled)
  return (
    <Card title={t("查找原班次", "Find original service")}>
      <div className="chg-stack">
        <Evidence item={item} />
        {(!!unmatched.length || !!multiple.length) && (
          <div className="chg-alerts">
            {!!unmatched.length && (
              <span>
                {t("未找到", "No match")} · {unmatched.map((k) => field(t, k)).join(" / ")}
              </span>
            )}
            {!!multiple.length && (
              <span>
                {t("含多个编号", "Multiple references")} · {multiple.map((k) => field(t, k)).join(" / ")}
              </span>
            )}
          </div>
        )}
        {!overflow && (
          <>
            <details className="chg-finder" open={filtered || !usable || limited}>
              <summary>
                <Search size={14} />
                {t("补充编号或限定原出发日", "Enter a reference or original date")}
              </summary>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  const d = new FormData(e.currentTarget)
                  search({
                    hint: String(d.get("hint") || "").trim(),
                    service_on: String(d.get("service_on") || ""),
                  })
                }}
                key={JSON.stringify(query)}
              >
                <label>
                  {t("完整编号", "Exact reference")}
                  <input
                    name="hint"
                    defaultValue={query.hint}
                    maxLength={100}
                    placeholder={
                      item.mode === "air"
                        ? t("航班、主分单或订舱号", "Flight, AWB or booking")
                        : t("主分单、订舱号或航次", "B/L, booking or voyage")
                    }
                  />
                </label>
                <label>
                  {t("原出发日", "Original departure")}
                  <input type="date" name="service_on" defaultValue={query.service_on} />
                </label>
                <div className="actions">
                  <button type="submit" className="btn tiny">
                    {t("查找", "Find")}
                  </button>
                  {filtered && (
                    <button type="button" className="link" onClick={() => search(none)}>
                      {t("清空", "Clear")}
                    </button>
                  )}
                </div>
              </form>
            </details>
            {!usable && (
              <Flag>
                {results.length
                  ? t(
                      "没有可直接调整的班次。请核实标识、班次状态或已办理的记录。",
                      "No eligible service. Check references, service status and posted decisions.",
                    )
                  : t(
                      "未定位到班次，请核对原文或补充已核实的完整编号。",
                      "No matching service. Check the original or supply a verified reference.",
                    )}
              </Flag>
            )}
            {limited && (
              <Flag>
                {t(
                  "仅显示部分结果，请用原出发日或完整编号缩小范围。",
                  "Some matches are hidden. Narrow by original date or exact reference.",
                )}
              </Flag>
            )}
            {results.length > 0 && (
              <div className="chg-count">
                {t("候选班次", "Candidates")} · {results.length}
                {limited && count > results.length ? " / " + count : ""}
              </div>
            )}
            {results.map((row) => (
              <article key={row.id} className={"chg-candidate" + (row.disabled ? " disabled" : "")}>
                <Service row={row} />
                {row.disabled ? (
                  <small>
                    {row.applied
                      ? t("已办理", "Already posted")
                      : row.state === "cancelled"
                        ? t("已停航", "Cancelled")
                        : row.state === "closed"
                          ? t("已结班", "Closed")
                          : t("标识冲突", "References differ")}
                  </small>
                ) : (
                  <button type="button" className="btn tiny" onClick={() => pick(row.id)}>
                    {t("核对变更", "Compare")}
                    <ArrowRight size={13} />
                  </button>
                )}
              </article>
            ))}
          </>
        )}
      </div>
    </Card>
  )
}
export default function Case({ id }: { id: number }) {
  const { t } = useLang()
  const [query, setQuery] = useState<Inputs>(none)
  const [selected, select] = useState<number>()
  const [manage, show] = useState(false)
  const { data, error, retry } = useQuery<Detail>(path(id) + "?" + queryString(query))
  if (!data)
    return (
      <>
        <Heading title={t("承运通知", "Carrier notices")} back={"/" + root} />
        <Load error={error} retry={retry} />
      </>
    )
  const open = data.state === "open"
  const back = () => {
    select(undefined)
    setQuery(none)
  }
  return (
    <div className="chg-case">
      <Heading
        back={"/" + root}
        title={
          <>
            {data.number} <Status text={progress(t)[data.state]} value={data.state} />
          </>
        }
        subtitle={
          <>
            {modes(t)[data.mode]} · {data.owner_name} ·{" "}
            <span className={data.late ? "chg-risk" : ""}>
              {t("核对截止 ", "Review by ")}
              {data.due_on}
            </span>{" "}
            · {timestamp(data.created_at)}
          </>
        }
        actions={
          <button type="button" className="btn" onClick={() => show(true)}>
            <Settings2 size={15} />
            {t("处理来件", "Manage notice")}
          </button>
        }
      />
      {manage && <Manage item={data} close={() => show(false)} reset={back} />}
      <div className="chg-layout">
        <Source item={data} />
        <div className="chg-stack">
          {data.pod && <Proofs key={data.id + "-" + data.version} item={data} info={data.pod} />}
          {open && !selected && data.vessel && (
            <CallReview key={data.id + "-" + data.version} item={data} info={data.vessel} done={back} />
          )}
          {open &&
            !data.pod &&
            (selected ? (
              <Review
                key={selected + "-" + data.version}
                item={data}
                query={query}
                id={selected}
                cancel={() => select(undefined)}
                done={back}
              />
            ) : data.vessel ? (
              <details className="chg-log chg-alternate" open={!!(query.hint || query.service_on)}>
                <summary>{t("另行核对船期变更", "Review a schedule change separately")}</summary>
                <Candidates item={data} query={query} search={setQuery} pick={select} />
              </details>
            ) : (
              <Candidates item={data} query={query} search={setQuery} pick={select} />
            ))}
          {!!data.calls.length && <CallHistory item={data} />}
          {!open && !data.actions.length && !data.calls.length && !data.pod?.posted.length && (
            <Card title={t("无需办理", "Filed without changes")}>
              <p>{data.reason}</p>
            </Card>
          )}
          {!!data.actions.length && <Actions item={data} />}
          <Log item={data} />
        </div>
      </div>
    </div>
  )
}
