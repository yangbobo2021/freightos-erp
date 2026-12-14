// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState, useLayoutEffect, useRef } from "react"
import { ArrowLeft, ArrowRight, AlertTriangle, Check, LoaderCircle } from "lucide-react"
import { useLang, useApp, useQuery, queryString } from "../api"
import { Card } from "../panels"
import { Load, Flag, useSubmit } from "../ui"
import {
  path,
  type Detail,
  type Compare,
  type Field,
  type Choice,
  type Inputs,
  type Command,
  type Preview,
} from "./types"
import { clock, field, issue, atLine } from "./text"
import { Citation, Warnings } from "./source"
import { Service } from "./service"
import { Impact } from "./impact"

type Props = { item: Detail; query: Inputs; id: number; cancel: () => void; done: () => void }

function Pick({ row, chosen, onChange }: { row: Field; chosen: Choice; onChange: (c: Choice) => void }) {
  const { t } = useLang()
  const title = field(t, row.key)
  const dates = ["etd", "eta", "cutoff"].includes(row.key) && !row.zone
  const mode = chosen.method === "source" ? String(chosen.index) : chosen.method
  const hasNew = row.options.some((x) => !x.old)
  return (
    <fieldset className={"chg-choose" + (chosen.method !== "keep" ? " changed" : "")}>
      <legend>{title}</legend>
      <div className="chg-last">
        <span>
          {t("现有计划", "On file")} · {clock(row.before)}
        </span>
        {row.zone && <small>{row.zone}</small>}
      </div>
      {row.options.map((r) => (
        <div
          className={
            "chg-option" +
            (r.problem || r.old ? " muted" : "") +
            (String(r.index) === mode ? " selected" : "")
          }
          key={r.index}
        >
          <div>
            <span>{r.old ? t("原", "Old") : r.problem ? t("待核", "Check") : t("新", "New")}</span>
            <b>{r.raw}</b>
            {r.problem ? (
              <small className="chg-risk">{issue(t, r.problem)}</small>
            ) : (
              row.zone && <small> → {clock(r.value)}</small>
            )}
          </div>
          <Citation part={r.section} line={r.line} />
        </div>
      ))}
      <select
        aria-label={t(title + "处理方式", "Decision for " + title)}
        value={mode}
        onChange={(e) => {
          const s = e.target.value
          onChange(
            s === "keep"
              ? { method: "keep" }
              : s === "manual"
                ? { method: "manual", value: "" }
                : { method: "source", index: Number(s) },
          )
        }}
      >
        <option value="keep">
          {t("保留现值", "Keep current")}
          {!hasNew ? " · " + t("未读到新值", "No new reading") : ""}
        </option>
        {row.options
          .filter((r) => !r.problem && !r.old)
          .map((r) => (
            <option key={r.index} value={r.index}>
              {r.index === row.suggested ? t("建议采用", "Suggested") : t("采用", "Use")} ·{" "}
              {clock(r.value)} · {atLine(t, r.section, r.line)}
            </option>
          ))}
        <option value="manual">{t("手动填写核实值", "Enter a verified value")}</option>
      </select>
      {chosen.method === "manual" && (
        <label>
          {t("核实后的", "Verified ")}
          {title}
          <input
            type={dates ? "date" : "text"}
            required
            maxLength={120}
            value={chosen.value}
            autoComplete="off"
            placeholder={row.zone ? "2027-01-26 19:30+08:00" : undefined}
            onChange={(e) => onChange({ method: "manual", value: e.target.value })}
          />
          {row.zone && (
            <small>
              {t(
                "不填时差时按该机场当地时间解读。当地时刻重复时请写明 UTC 偏移。",
                "Without an offset, times use the airport clock. Include the UTC offset for repeated times.",
              )}
            </small>
          )}
        </label>
      )}
    </fieldset>
  )
}

type Approved = { request: Command; preview: Preview }
function Confirmation({
  item,
  review,
  edit,
  done,
}: {
  item: Detail
  review: Approved
  edit: () => void
  done: () => void
}) {
  const { api, notice, refresh } = useApp(),
    { t } = useLang()
  const { request, preview } = review
  const cancel = request.operation === "cancel"
  const save = useSubmit(async (form, key) => {
    await api(path(item.id) + "/apply", {
      version: item.version,
      key,
      data: {
        ...request,
        checked: form.has("checked"),
        confirmed_cancellation: form.has("cancel"),
        signature: preview.signature,
      },
    })
    notice(t("内部计划已更新，未对外发送", "Internal plan updated. Nothing was sent."))
    done()
    refresh()
  })
  return (
    <Card
      title={t("确认影响范围", "Review impact")}
      actions={
        <button type="button" className="link" disabled={save.busy} onClick={edit}>
          <ArrowLeft size={14} />
          {t("返回修改", "Edit choices")}
        </button>
      }
    >
      <div className="chg-stack">
        <Impact plan={preview.proposal} />
        <form className="chg-stack chg-confirm" onSubmit={save.run}>
          <p>
            {request.more
              ? t(
                  "本次只处理选中的班次，通知仍留在待核对列表。",
                  "Only the selected service will change. The notice will remain open.",
                )
              : t(
                  "仅更新选定的班次，并将来件标记为已调整。",
                  "Only this service will change. The notice will be marked as posted.",
                )}
          </p>
          <label className="check">
            <input type="checkbox" name="checked" required />
            {t(
              "已核对原文、班次与受影响业务，同意更新内部计划和跟进任务。",
              "I checked the original, service and affected shipments. Update the internal plan and follow-up tasks.",
            )}
          </label>
          {cancel && (
            <label className="check chg-risk">
              <input type="checkbox" required name="cancel" />
              {t("已向承运人核实该航班停航。", "I separately verified cancellation with the carrier.")}
            </label>
          )}
          <small>
            {t(
              "不自动改订、发信或代承运人确认。",
              "No automatic rebooking, external messages or carrier confirmations.",
            )}
          </small>
          {save.error && <Flag danger>{save.error}</Flag>}
          <div className="actions">
            <button type="button" className="btn" disabled={save.busy} onClick={edit}>
              {t("返回核对", "Back")}
            </button>
            <button
              type="submit"
              className={"btn " + (cancel ? "destructive" : "primary")}
              disabled={save.busy}
            >
              {save.busy ? (
                <LoaderCircle className="spin" size={16} />
              ) : cancel ? (
                <AlertTriangle size={16} />
              ) : (
                <Check size={16} />
              )}
              {cancel ? t("确认登记停航", "Record cancellation") : t("确认更新计划", "Update schedule")}
            </button>
          </div>
        </form>
      </div>
    </Card>
  )
}

function Comparison({ info, item, query, cancel, done }: { info: Compare } & Props) {
  const { t } = useLang(),
    { api } = useApp()
  const [choices, setChoices] = useState<Record<string, Choice>>(() =>
    Object.fromEntries(
      info.fields.map((r) => [
        r.key,
        r.suggested == null ? { method: "keep" } : { method: "source", index: r.suggested },
      ]),
    ),
  )
  const [stop, setStop] = useState(false)
  const [evidence, setEvidence] = useState("")
  const [reason, setReason] = useState("")
  const [more, setMore] = useState(item.options.results.filter((r) => !r.disabled).length > 1)
  const [review, setReview] = useState<Approved>()
  const panel = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (!panel.current) return
    if (
      panel.current.getBoundingClientRect().top < 60 ||
      panel.current.getBoundingClientRect().top > window.innerHeight * 0.5
    )
      panel.current.scrollIntoView({ block: "start" })
  }, [review])
  const explain =
    stop ||
    info.warnings.some((k) => k !== "quoted") ||
    info.fields.some(
      (f) =>
        choices[f.key].method === "manual" ||
        (choices[f.key].method === "keep" && f.options.some((r) => !r.old && r.value !== f.before)),
    )
  const prepare = useSubmit(async (_, key) => {
    const request: Command = {
      target: info.target.id,
      revision: info.target.version,
      hint: query.hint,
      service_on: query.service_on || null,
      choices: stop ? {} : choices,
      operation: stop ? "cancel" : "reschedule",
      reason,
      evidence,
      more,
    }
    const preview = await api<Preview>(path(item.id) + "/preview", {
      version: item.version,
      data: request,
      key,
    })
    setReview({ request, preview })
  })
  return (
    <div ref={panel} className="chg-anchor">
      {review ? (
        <Confirmation item={item} review={review} edit={() => setReview(undefined)} done={done} />
      ) : (
        <Card
          title={t("核对变更", "Compare changes")}
          actions={
            <button type="button" className="link" onClick={cancel} disabled={prepare.busy}>
              <ArrowLeft size={14} />
              {t("重选班次", "Change service")}
            </button>
          }
        >
          <form className="chg-stack" onSubmit={prepare.run}>
            <Service row={info.target} />
            <Warnings flags={info.warnings} />
            {info.alerts.map((a, i) => (
              <div className="chg-alerts" key={i}>
                {a.quote}
                <Citation part={a.section} line={a.line} />
              </div>
            ))}
            {item.mode === "air" && (
              <>
                <label>
                  {t("变更类型", "Change type")}
                  <select
                    value={stop ? "cancel" : "reschedule"}
                    onChange={(e) => setStop(e.target.value === "cancel")}
                  >
                    <option value="reschedule">{t("调整航班时刻", "Reschedule flight")}</option>
                    <option value="cancel">{t("登记航班停航", "Record flight cancellation")}</option>
                  </select>
                </label>
                {!stop && (
                  <small>
                    {t(
                      "起飞和截止按始发机场时间，到达按目的机场时间。",
                      "Departure and cut-off use the origin clock. Arrival uses the destination clock.",
                    )}
                  </small>
                )}
              </>
            )}
            {stop ? (
              <Flag danger>
                {t(
                  "只登记该次航班停航。受影响的订舱须逐一复核和改配。",
                  "Records this occurrence as cancelled. Review and rebook affected reservations separately.",
                )}
              </Flag>
            ) : (
              info.fields.map((f) => (
                <Pick
                  key={f.key}
                  row={f}
                  chosen={choices[f.key]}
                  onChange={(c) => setChoices((old) => ({ ...old, [f.key]: c }))}
                />
              ))
            )}
            <label>
              {t("承运人依据", "Carrier evidence")}
              <input
                name="evidence"
                maxLength={300}
                required
                value={evidence}
                onChange={(e) => setEvidence(e.target.value)}
                placeholder={t(
                  "如邮件编号、承运通知号或电话回执",
                  "Email reference, carrier notice number or call record",
                )}
              />
            </label>
            <label>
              {t("核实说明", "Verification notes")}
              {!explain ? t("（可选）", " (optional)") : ""}
              <textarea
                name="reason"
                rows={2}
                maxLength={300}
                required={explain}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder={t(
                  "说明如何排除冲突、确认班次或核实人工改值",
                  "Explain how you checked the service, conflicts or manual values",
                )}
              />
            </label>
            <label className="check">
              <input type="checkbox" checked={more} onChange={(e) => setMore(e.target.checked)} />
              {t("本来件还有其他班次待核对", "Keep this notice open for other services")}
            </label>
            {prepare.error && <Flag danger>{prepare.error}</Flag>}
            <div className="actions">
              <button type="button" className="btn" onClick={cancel} disabled={prepare.busy}>
                {t("返回", "Back")}
              </button>
              <button type="submit" className="btn primary" disabled={prepare.busy}>
                {t("预览业务影响", "Preview impact")}
                {prepare.busy ? <LoaderCircle className="spin" size={16} /> : <ArrowRight size={16} />}
              </button>
            </div>
          </form>
        </Card>
      )}
    </div>
  )
}

export default function Review(props: Props) {
  const { t } = useLang()
  const { item, id, query, cancel } = props
  const { data, error, retry } = useQuery<Compare>(
    path(item.id) + "/compare?" + queryString({ target: id, ...query }),
  )
  if (error || (data && data.version !== item.version))
    return (
      <div className="chg-stack">
        <Flag danger>{error || t("来件已变化，请重新核对", "The notice changed. Review again.")}</Flag>
        <button type="button" className="btn" onClick={cancel}>
          {t("重选班次", "Change service")}
        </button>
      </div>
    )
  if (!data) return <Load error={error} retry={retry} />
  return <Comparison key={data.target.version} {...props} info={data} />
}
