// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { BookOpenText, ChevronRight, MapPin, X } from "lucide-react"
import { Link } from "react-router-dom"
import { useLang, useQuery, useDebounced, queryString } from "../api"
import { fields } from "../labels"
import { useOptions } from "../options"
import { categories } from "../movement"
import { Empty, Load, Modal } from "../ui"
import type { Entry, Slots, Snapshot } from "./data"
import "./directory.css"

function heading(row: Snapshot) {
  return [row.name || row.goods, row.site?.label].filter(Boolean).join(" · ")
}
function meta(row: Snapshot) {
  const office = row.site || row
  return [
    row.number + " v" + row.version,
    row.site && row.site.number + " v" + row.site.version,
    row.sku,
    row.registration,
    office.place,
    office.city,
    office.country,
  ]
    .filter(Boolean)
    .join(" · ")
}
export function Picker({
  slot,
  customer,
  picked,
  choose,
  title,
}: {
  slot: string
  customer?: number | null
  picked?: Entry
  choose: (v?: Entry) => void
  title?: string
}) {
  const { t } = useLang()
  const [open, show] = useState(false)
  const [search, set] = useState("")
  const q = useDebounced(search)
  const { data, ...state } = useQuery<Entry[]>(
    open && search === q
      ? "directory/lookup?" + queryString({ key: slot, customer: customer || undefined, q })
      : null,
  )
  const goods = slot === "goods"
  const label = title || t(...fields[slot])
  const button = goods
    ? t("选常用货品", "Use saved cargo")
    : slot === "customer"
      ? t("选择客户网点", "Choose customer site")
      : t("从资料库选", "Choose ") + label
  function close() {
    show(false)
    set("")
  }
  const loading = search !== q || state.loading
  const choices = useOptions({
    open,
    loading,
    label: button,
    rows: data,
    choose: (item) => {
      choose(item)
      close()
    },
    escape: close,
  })
  return (
    <div className="directory-pick">
      {picked ? (
        <div>
          <button type="button" className="plain link" onClick={() => show(true)} title={meta(picked)}>
            {picked.site ? <MapPin size={13} /> : <BookOpenText size={13} />} {heading(picked)}
          </button>
          <button
            type="button"
            className="icon"
            aria-label={t("解除引用", "Unlink ") + label}
            onClick={() => choose()}
          >
            <X size={13} />
          </button>
        </div>
      ) : (
        <button type="button" className="plain link" onClick={() => show(true)}>
          <BookOpenText size={13} />
          {button}
        </button>
      )}
      {open && (
        <Modal title={button} close={close}>
          <section className="modal-body directory-dialog">
            <input
              type="text"
              {...choices.input}
              autoFocus
              maxLength={160}
              placeholder={
                goods
                  ? t("品名、货号或归类参考", "Commodity, SKU or HS reference")
                  : t("名称、别名、网点、城市或登记号", "Name, alias, site, city or registration")
              }
              value={search}
              onChange={(e) => set(e.target.value)}
            />
            <div className="directory-options" {...choices.list}>
              {!choices.results ? (
                <Load {...state} />
              ) : !choices.results.length ? (
                <Empty>{t("没有符合条件的有效资料", "No active matches")}</Empty>
              ) : (
                choices.results.map((item, i) => (
                  <button key={item.id + "-" + (item.site?.id || "")} type="button" {...choices.item(i)}>
                    <div>
                      <b>{heading(item)}</b>
                      <small>{meta(item)}</small>
                      <small>
                        {goods
                          ? [
                              item.translation,
                              item.category && t(...categories[item.category]),
                              item.hs_code,
                            ]
                              .filter(Boolean)
                              .join(" · ")
                          : [item.site?.contact || item.contact, item.site?.address || item.address]
                              .filter(Boolean)
                              .join(" · ")}
                      </small>
                    </div>
                    <ChevronRight size={15} />
                  </button>
                ))
              )}
            </div>
          </section>
        </Modal>
      )}
    </div>
  )
}

export function Sources({ data }: { data?: Slots }) {
  const { t } = useLang()
  if (!data || !Object.keys(data).length) return null
  return (
    <details className="directory-sources">
      <summary>
        {t("查看选用资料", "View source data")} · {Object.keys(data).length}
      </summary>
      {Object.entries(data).map(([key, row]) => {
        const site = row.site || row
        return (
          <div key={key}>
            <span>{fields[key] ? t(...fields[key]) : key}</span>
            <div>
              <Link
                className="link"
                to={
                  key === "goods"
                    ? "/directory/products?q=" + encodeURIComponent(row.number)
                    : "/customers/" + row.id
                }
              >
                {heading(row)}
              </Link>
              <small>{meta(row)}</small>
              {key === "goods" ? (
                <small>
                  {[row.hs_code, row.package_type, row.translation].filter(Boolean).join(" · ")}
                </small>
              ) : (
                <>
                  <small>
                    {[site.address, site.region, site.postal, site.time_zone]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                  <small>
                    {[site.contact, site.international || site.phone, site.email]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                </>
              )}
            </div>
          </div>
        )
      })}
    </details>
  )
}
