// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { ArrowRight, ChevronLeft, Sparkles } from "lucide-react"
import { useApp, useLang, useQuery } from "../api"
import { FormFooter, Load, Modal, useSubmit } from "../ui"
import { Block, Notes } from "./blocks"
import { defaults, Fields } from "./inputs"
import { Stations, useStations } from "./time-input"
import type { Contract, Option, Preview, Result, Values } from "./types"

type Step = { code: string; initial?: Values; source?: Option; prev?: Step }
type ActionProps = {
  path: string
  version?: number
  step: Step
  close: () => void
  done?: (result: Extract<Result, { link: string }>) => void
}
export function Action(props: ActionProps) {
  const [step, show] = useState(props.step)
  const { t } = useLang()
  const address = props.path + "/" + step.code
  const form = useQuery<Contract>(address)
  if (!form.data)
    return (
      <Modal title={t("准备操作", "Prepare action")} close={props.close}>
        <Load error={form.error} retry={form.retry} />
      </Modal>
    )
  if (props.version && form.data.version !== props.version)
    return (
      <Modal title={t("记录有更新", "Record changed")} close={props.close}>
        <Load
          error={t("原始记录已更新，请关闭后刷新。", "Refresh the underlying record before reviewing.")}
        />
      </Modal>
    )
  return (
    <ActionInputs key={step.code} {...props} path={address} step={step} form={form.data} show={show} />
  )
}

function ActionInputs({
  path,
  step,
  close,
  done,
  form,
  show,
}: ActionProps & { form: Contract; show: (step: Step) => void }) {
  const { t } = useLang()
  const { api, refresh, notice } = useApp()
  const navigate = useNavigate()
  const [data, update] = useState<Values>(() => defaults(form.fields, step.initial))
  const [preview, render] = useState<Preview>()
  const stations = useStations(form.fields, data)
  const submit = useSubmit(async (_, key) => {
    const result = await api<Result>(path, { data, key, version: form.version })
    if ("preview" in result) {
      render(result.preview)
      return
    }
    notice([t(...form.title), result.number, t("已记录", "Saved")].filter(Boolean).join(" · "))
    refresh()
    close()
    if (done) done(result)
    else if (result.link !== "/" + path.split("/").slice(0, 3).join("/")) navigate(result.link)
  })
  if (preview)
    return (
      <Modal title={t(...form.title)} close={close} size="large">
        <div className="modal-body stack work-preview">
          <div className="work-preview-title">
            <Sparkles size={19} />
            <span>{t(...preview.explanation)}</span>
          </div>
          <Notes notes={preview.notes} />
          {preview.options.map((o, i) => (
            <Candidate
              key={i}
              option={o}
              pick={
                preview.next || o.target
                  ? () =>
                      show({
                        code: o.target || preview.next,
                        initial: o.values,
                        source: o,
                        prev: { ...step, initial: data },
                      })
                  : undefined
              }
            />
          ))}
        </div>
        <footer className="form-footer">
          <div className="actions">
            <button className="btn" onClick={() => render(undefined)}>
              <ChevronLeft size={15} />
              {t("调整条件", "Change inputs")}
            </button>
            <button className="btn" onClick={close}>
              {t("关闭", "Close")}
            </button>
          </div>
        </footer>
      </Modal>
    )
  return (
    <Modal
      close={close}
      title={t(...form.title)}
      size={form.fields.length > 5 || form.fields.some((f) => f.kind === "lines") ? "large" : ""}
      locked={submit.busy}
    >
      <form
        onSubmit={stations.loading ? (event) => event.preventDefault() : submit.run}
        className="work-act"
      >
        <div className="modal-body stack">
          {form.help[0] && <p className="hint">{t(...form.help)}</p>}
          {step.source && step.prev && (
            <div className="work-selection">
              <details>
                <summary>
                  {t("已选", "Selected")} · {t(...step.source.title)}{" "}
                  <small>{t("查看依据", "Basis")}</small>
                </summary>
                <Candidate option={step.source} />
              </details>
              <button
                type="button"
                className="link plain"
                disabled={submit.busy}
                onClick={() => show(step.prev!)}
              >
                {t("重新选择", "Change")}
              </button>
            </div>
          )}
          <Stations.Provider value={stations}>
            <Fields
              fields={form.fields}
              path={path + "/"}
              data={data}
              change={(name, v) => update((old) => ({ ...old, [name]: v }))}
            />
          </Stations.Provider>
          {!form.preview && step.initial?.snapshot && (
            <p className="hint">
              {t(
                "确认时将再次核实方案及依据。",
                "The plan and its sources will be checked at confirmation.",
              )}
            </p>
          )}
        </div>
        <FormFooter
          close={close}
          busy={submit.busy}
          waiting={stations.loading ? t("正在核对机场时区", "Checking airport times") : undefined}
          error={submit.error}
          danger={form.style === "danger"}
          submit={
            form.preview
              ? t("查看方案", "Review options")
              : step.code === "new"
                ? t("保存", "Save")
                : t("确认", "Confirm")
          }
        />
      </form>
    </Modal>
  )
}

function Candidate({ option: o, pick }: { option: Option; pick?: () => void }) {
  const { t } = useLang()
  return (
    <article className="work-choice">
      <header>
        <div>
          <h3>
            {t(...o.title)} {o.tag[0] && <small>{t(...o.tag)}</small>}
          </h3>
          <p>{t(...o.why)}</p>
        </div>
        {pick && (
          <button className="btn primary" onClick={pick}>
            {t("核对方案", "Review")}
            <ArrowRight size={15} />
          </button>
        )}
      </header>
      {o.sections.map((s, i) => (
        <Block section={s} key={i} embedded />
      ))}
    </article>
  )
}
