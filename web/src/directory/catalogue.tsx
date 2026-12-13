// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useEffect, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { MapPin, PackageOpen, PenLine, Plus, Search } from "lucide-react"
import { useApp, useLang, useQuery, useDebounced, queryString } from "../api"
import { desk } from "../labels"
import { categories } from "../movement"
import { CustomerField } from "../editor"
import { Heading, Empty, Load, Modal, FormFooter, Flag, Pager, Status, useSubmit } from "../ui"
import type { Page, Customer } from "../types"
import type { Site, Goods, Terms } from "./data"
import { Country } from "./party"

type Editable = Site | Goods
export type Change = { sites: boolean; row?: Editable; party?: number }

export function CatalogueForm({ request, close }: { request: Change; close: () => void }) {
  const { api, refresh, notice, geography } = useApp(),
    { t } = useLang()
  const { row, sites } = request
  const site = row && "label" in row ? row : undefined
  const item = row && "sku" in row ? row : undefined
  const [party, choose] = useState<number | null>(request.party || site?.party || item?.customer || null)
  const [country, select] = useState(row?.country || "")
  const [region, code] = useState(site?.phone_country || "")
  const [zone, change] = useState(site?.time_zone || "")
  const zones = geography?.countries[country]?.zones
  const meta = useQuery<Terms>(sites ? "directory/compare" : null)
  const address = sites ? "sites" : "products"
  const title =
    (row ? t("编辑", "Edit ") : t("新增", "New ")) +
    (sites ? t("网点", "site") : t("常用货品", "commodity"))
  const submit = useSubmit(async (form, key) => {
    const data: Record<string, unknown> = { ...Object.fromEntries(form), active: form.has("active") }
    if (sites) {
      if (!party) throw Error(t("请指定网点所属单位。", "Choose a party for this site."))
      data.party = party
      data.uses = form.getAll("uses")
      if (!form.has("uses")) throw Error(t("请勾选网点用途。", "Select at least one use."))
    } else {
      data.customer = party
      for (const k of ["length_cm", "width_cm", "height_cm", "temp_min", "temp_max"])
        if (!data[k]) data[k] = null
    }
    await api(address + (row ? "/" + row.id : ""), {
      method: row ? "PATCH" : "POST",
      data,
      key,
      version: row?.version,
    })
    notice(t("资料已保存", "Saved"))
    refresh()
    close()
  })
  return (
    <Modal title={title} close={close} size="large" locked={submit.busy}>
      <form onSubmit={submit.run}>
        <div className="modal-body stack catalogue-form">
          {row ? (
            <div>
              <b>
                {row.number} · v{row.version}
              </b>
              　{site?.party_name || item?.customer_name || t("公司通用", "Workspace item")}
            </div>
          ) : (
            <div>
              <CustomerField value={party} update={choose} />
              <small>
                {sites
                  ? t("选择网点所属的往来单位。", "Select the organisation for this site.")
                  : t(
                      "仅供选定客户使用，留空供公司共用。",
                      "Choose a specific customer or leave blank to share across the workspace.",
                    )}
              </small>
            </div>
          )}
          {sites ? (
            <div className="form-grid">
              <label>
                {t("网点名称", "Site name")}
                <input name="label" defaultValue={site?.label} maxLength={100} required />
              </label>
              <label>
                {t("地点代码", "Location code")}
                <input name="place" maxLength={5} defaultValue={site?.place} placeholder="CNSHA" />
              </label>
              <div className="full registry-block">
                <h3>{t("网点用途", "Site uses")}</h3>
                {meta.data ? (
                  <div className="registry-roles">
                    {Object.entries(meta.data.uses).map(([k, v]) => (
                      <label className="check" key={k}>
                        <input
                          name="uses"
                          type="checkbox"
                          value={k}
                          defaultChecked={site?.uses.includes(k)}
                        />
                        {t(...v)}
                      </label>
                    ))}
                  </div>
                ) : (
                  <Load {...meta} />
                )}
              </div>
              <Country
                name="country"
                label={t("所在国家或地区", "Country or region")}
                required
                value={country}
                set={(v) => {
                  select(v)
                  const next = geography?.countries[v]?.zones
                  change(next?.length === 1 ? next[0] : "")
                }}
              />
              <label>
                {t("当地时区", "Local time zone")}
                <select name="time_zone" required value={zone} onChange={(e) => change(e.target.value)}>
                  <option value="">{t("请选择", "Select")}</option>
                  {(zones?.length ? zones : geography?.zones || []).map((z) => (
                    <option key={z}>{z}</option>
                  ))}
                </select>
              </label>
              <label>
                {t("省、州或地区", "State or province")}
                <input name="region" defaultValue={site?.region} maxLength={100} />
              </label>
              <label>
                {t("城市", "City")}
                <input name="city" required defaultValue={site?.city} maxLength={100} />
              </label>
              <label className="full">
                {t("街道及门牌", "Street address")}
                <input name="address" required maxLength={300} defaultValue={site?.address} />
              </label>
              <label>
                {t("邮政编码", "Postal code")}
                <input name="postal" maxLength={24} defaultValue={site?.postal} />
              </label>
              <label>
                {t("联系人", "Contact")}
                <input name="contact" maxLength={80} defaultValue={site?.contact} />
              </label>
              <Country
                name="phone_country"
                label={t("电话地区（默认同网点）", "Phone region if different")}
                value={region}
                set={code}
              />
              <label>
                {t("联系电话", "Phone")}
                <input name="phone" type="tel" maxLength={48} defaultValue={site?.phone} />
              </label>
              <label className="full">
                {t("电子邮箱", "Email")}
                <input name="email" type="email" maxLength={254} defaultValue={site?.email} />
              </label>
            </div>
          ) : (
            <>
              <div className="form-grid">
                <label>
                  {t("货号", "SKU")}
                  <input name="sku" defaultValue={item?.sku} maxLength={80} required />
                </label>
                <label>
                  {t("货物类型", "Category")}
                  <select name="category" defaultValue={item?.category || "general"}>
                    {Object.entries(categories).map(([k, v]) => (
                      <option key={k} value={k}>
                        {t(...v)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("品名", "Commodity")}
                  <input name="goods" required defaultValue={item?.goods} maxLength={200} />
                </label>
                <label>
                  {t("其他语言品名", "Translated name")}
                  <input name="translation" defaultValue={item?.translation} maxLength={200} />
                </label>
                <Country
                  name="country"
                  label={t("原产地", "Origin country")}
                  value={country}
                  set={select}
                />
                <label>
                  {t("归类参考", "HS reference")}
                  <input name="hs_code" defaultValue={item?.hs_code} maxLength={16} />
                </label>
                <label>
                  {t("包装类型", "Packaging")}
                  <input name="package_type" maxLength={24} defaultValue={item?.package_type} />
                </label>
                <div className="full registry-dims">
                  {(["length_cm", "width_cm", "height_cm"] as const).map((k, i) => (
                    <label key={k}>
                      {[t("单件长", "Length"), t("单件宽", "Width"), t("单件高", "Height")][i]} (cm)
                      <input
                        type="number"
                        name={k}
                        step="0.01"
                        min="0.01"
                        defaultValue={item?.[k] || ""}
                      />
                    </label>
                  ))}
                </div>
                <label>
                  {t("温度下限", "Minimum")} (°C)
                  <input
                    type="number"
                    name="temp_min"
                    min="-273.15"
                    step="0.01"
                    defaultValue={item?.temp_min || ""}
                  />
                </label>
                <label>
                  {t("温度上限", "Maximum")} (°C)
                  <input
                    type="number"
                    name="temp_max"
                    min="-273.15"
                    step="0.01"
                    defaultValue={item?.temp_max || ""}
                  />
                </label>
              </div>
              <Flag>
                {t(
                  "归类和温度资料供录单参考。须按本票取得的实际资料进行复核。",
                  "Classification and temperatures are references. Check current evidence before use.",
                )}
              </Flag>
            </>
          )}
          <label>
            {t("备注", "Notes")}
            <textarea name="notes" rows={2} maxLength={500} defaultValue={row?.notes} />
          </label>
          <label className="check">
            <input type="checkbox" name="active" defaultChecked={row?.active ?? true} />
            {t("允许新单据选用", "Available for new work")}
          </label>
        </div>
        <FormFooter close={close} busy={submit.busy} error={submit.error} />
      </form>
    </Modal>
  )
}

export function Listing({
  row,
  edit,
  compact = false,
}: {
  row: Editable
  edit: (req: Change) => void
  compact?: boolean
}) {
  const { t } = useLang(),
    { workspace } = useApp()
  const site = "label" in row
  const name = site ? row.label : row.sku + " · " + row.goods
  const client = site ? row.party_name : row.customer_name
  return (
    <article className="registry-item">
      <div>
        <b>{name}</b>
        {!row.active && <Status value="off" />}
        <small>
          {row.number} · v{row.version}
          {!compact && (
            <>
              　
              {client ? (
                <Link className="link" to={"/customers/" + (site ? row.party : row.customer)}>
                  {client}
                </Link>
              ) : (
                t("公司通用", "Workspace item")
              )}
            </>
          )}
        </small>
      </div>
      <div>
        {site
          ? [row.place, row.country, row.city, row.address].filter(Boolean).join(" · ")
          : [t(...categories[row.category]), row.translation, row.hs_code, row.country]
              .filter(Boolean)
              .join(" · ")}
        <small>
          {site
            ? [row.time_zone, row.contact, row.international || row.phone, row.email]
                .filter(Boolean)
                .join(" · ")
            : [
                row.package_type,
                row.length_cm &&
                  [row.length_cm, row.width_cm, row.height_cm].map(Number).join(" × ") + " cm",
                row.temp_max != null && row.temp_min + "–" + row.temp_max + " °C",
              ]
                .filter(Boolean)
                .join(" · ")}
        </small>
      </div>
      {desk.includes(workspace.role) && (
        <button
          className="icon"
          type="button"
          aria-label={t("编辑", "Edit ") + name}
          onClick={() => edit({ sites: site, row })}
        >
          <PenLine size={16} />
        </button>
      )}
    </article>
  )
}

export default function Catalogue() {
  const { t } = useLang(),
    { workspace } = useApp()
  const sites = useParams().kind === "sites"
  const key = sites ? "sites" : "products"
  const [search, setSearch] = useSearchParams()
  const customer = Number(search.get("customer")) || null
  const [edit, open] = useState<Change>()
  const [term, change] = useState(search.get("q") || "")
  const input = useDebounced(term)
  const party = useQuery<Customer>(customer ? "customers/" + customer : null)
  const page = Math.max(1, Number(search.get("page")) || 1)
  const active = search.get("active")
  const list = useQuery<Page<Editable>>(
    key + "?" + queryString({ page, q: input, active, [sites ? "party" : "customer"]: customer }),
  )
  function update(key: string, value: string) {
    const p = new URLSearchParams(search)
    if (key !== "page") p.delete("page")
    if (!value) p.delete(key)
    else p.set(key, value)
    setSearch(p, { replace: true })
  }
  useEffect(() => {
    if (input === term && input !== (search.get("q") || "")) update("q", input)
  }, [input, term])
  const suffix = customer ? "?customer=" + customer : ""
  return (
    <>
      <Heading
        back={customer ? "/customers/" + customer : "/customers"}
        title={t("网点与货品", "Sites and commodities")}
        subtitle={
          party.data?.name ||
          t(
            "在单据中选用，保留引用时的原始记录。",
            "Use on new work and keep the original selection on file.",
          )
        }
        actions={
          desk.includes(workspace.role) && (
            <button
              className="btn primary"
              onClick={() => open({ party: customer || undefined, sites })}
            >
              <Plus size={15} />
              {sites ? t("新增网点", "New site") : t("新增常用货品", "New commodity")}
            </button>
          )
        }
      />
      <div className="stack">
        <div className="actions">
          <Link
            aria-current={sites ? "page" : undefined}
            className={"btn " + (sites ? "primary" : "")}
            to={"/directory/sites" + suffix}
          >
            <MapPin size={15} />
            {t("单位网点", "Sites")}
          </Link>
          <Link
            aria-current={!sites ? "page" : undefined}
            className={"btn " + (!sites ? "primary" : "")}
            to={"/directory/products" + suffix}
          >
            <PackageOpen size={15} />
            {t("常用货品", "Commodities")}
          </Link>
          {customer && (
            <Link className="link" to={"/directory/" + key}>
              {t("查看全公司", "View all")}
            </Link>
          )}
        </div>
        <section className="card registry-catalogue">
          <div className="filters">
            <label className="find">
              <Search size={16} />
              <input
                type="search"
                maxLength={140}
                value={term}
                onChange={(e) => {
                  change(e.target.value)
                }}
                placeholder={
                  sites
                    ? t("单位、地点、网点或联系人", "Organisation, place, site or contact")
                    : t("货号、品名、客户或归类参考", "SKU, description, customer or HS")
                }
              />
            </label>
            <select
              className="short"
              aria-label={t("启用状态", "Status")}
              value={active || ""}
              onChange={(e) => update("active", e.target.value)}
            >
              <option value="">{t("全部", "All statuses")}</option>
              <option value="true">{t("启用", "Active")}</option>
              <option value="false">{t("停用", "Inactive")}</option>
            </select>
          </div>
          {!list.data ? (
            <Load {...list} />
          ) : (
            <>
              {list.data.results.map((r) => (
                <Listing row={r} key={r.id} edit={open} />
              ))}
              {!list.data.results.length && <Empty />}
              <Pager page={page} onPage={(n) => update("page", String(n))} total={list.data.count} />
            </>
          )}
        </section>
      </div>
      {edit && <CatalogueForm request={edit} close={() => open(undefined)} />}
    </>
  )
}
