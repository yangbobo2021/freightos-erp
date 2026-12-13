// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { useNavigate } from "react-router-dom"
import { useApp, useLang } from "../api"
import { ShipmentField, ConsolField } from "../editor"
import { Modal, Flag, FormFooter, useSubmit } from "../ui"
import { names, summary, SelectScope, type Connection } from "./scope"
import { PaperOptions } from "./receipts"
import { toItem, type Packet } from "./transfer"

export function Compose({
  link,
  prior,
  close,
}: {
  link: Connection
  prior?: Packet
  close: () => void
}) {
  const { t } = useLang()
  const { api, refresh } = useApp()
  const navigate = useNavigate()
  const [kind, select] = useState(prior?.data.kind || "shipment")
  const [source, choose] = useState<number | null>(prior?.source || null)
  const submit = useSubmit(async (form, key) => {
    if (!source) throw new Error(t("请选择业务来源", "Select a source"))
    const packs = form.getAll("packs")
    const fields = form.getAll("fields")
    if (packs.length) fields.push("documents")
    const data = { link: link.id, kind, source, previous: prior?.id, fields, packs }
    const x = await api<Packet>("transfers", { data, key })
    close()
    refresh()
    navigate(toItem(x))
  })
  return (
    <Modal
      title={prior ? t("准备更正版", "Prepare correction") : t("准备交接", "Prepare transfer")}
      close={close}
      locked={submit.busy}
      size="large"
    >
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          <div>
            <b>{names(link)}</b>
            <p className="xl-caption">
              {link.number} · {summary(link.scope, t)}
            </p>
          </div>
          {prior ? (
            <Flag>
              {t("更正", "Correct")} {prior.number} · {prior.reference}
            </Flag>
          ) : (
            <>
              <div className="switcher">
                {(["shipment", "consol"] as const).map((k) => (
                  <button
                    type="button"
                    key={k}
                    onClick={() => {
                      select(k)
                      choose(null)
                    }}
                    className={k === kind ? "chosen" : ""}
                  >
                    {k === "consol"
                      ? t("整份集运", "Entire consolidation")
                      : t("单票", "Single shipment")}
                  </button>
                ))}
              </div>
              {kind === "consol" ? (
                <ConsolField value={source} update={choose} />
              ) : (
                <ShipmentField value={source} update={choose} />
              )}
            </>
          )}
          <SelectScope
            scope={{ ...link.scope, fields: link.scope.fields.filter((f) => f !== "documents") }}
            select={prior ? { modes: [], fields: prior.data.fields } : undefined}
            modesFixed
          />
          {source && link.scope.fields.includes("documents") && (
            <PaperOptions key={kind + source} link={link.id} source={source} kind={kind} />
          )}
          <Flag>
            {t(
              "先保存内部草稿。另一位主管核对送达内容后才能发布。",
              "Save privately first. A different lead must review the exact contents before release.",
            )}
          </Flag>
        </div>
        <FormFooter {...submit} submit={t("生成草稿", "Prepare draft")} close={close} />
      </form>
    </Modal>
  )
}
