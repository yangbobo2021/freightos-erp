// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { Building2, MapPinPlus, PenLine, Plus } from "lucide-react"
import { useApp, useQuery, useLang } from "./api"
import { Card } from "./panels"
import { DetailList, Flag, Modal, FormFooter, useSubmit, Load, Pager } from "./ui"
import type { Workspace, Page } from "./types"

type Profile = Pick<
  Workspace,
  | "name"
  | "id"
  | "country"
  | "time_zone"
  | "base_currency"
  | "language"
  | "code"
  | "entity_type"
  | "version"
> & { tax_number: string; address: string; today: string }
type OfficeInfo = { current: Profile; offices: Profile[]; currency_locked: boolean }
type Place = {
  id: number
  version: number
  code: string
  country: string
  kind: string
  zh: string
  en: string
  lon: string
  lat: string
  time_zone: string
}
type Mode = "branch" | "company" | "update" | "place"

const types: Record<string, [string, string]> = {
  port: ["海港", "Seaport"],
  airport: ["机场", "Airport"],
  rail: ["铁路站", "Rail terminal"],
  depot: ["堆场", "Depot"],
  road: ["公路站", "Road hub"],
  inland: ["内河港", "Inland port"],
  warehouse: ["仓库", "Warehouse"],
  terminal: ["码头", "Terminal"],
  other: ["其他", "Other"],
}
const primaryZones: Record<string, string> = {
  US: "America/New_York",
  CA: "America/Toronto",
  GB: "Europe/London",
  AU: "Australia/Sydney",
  BR: "America/Sao_Paulo",
  CN: "Asia/Shanghai",
  DE: "Europe/Berlin",
  IN: "Asia/Kolkata",
  MX: "America/Mexico_City",
}
function ProfileForm({
  mode,
  place,
  info,
  close,
}: {
  mode: Mode
  place?: Place
  info: OfficeInfo
  close: () => void
}) {
  const { api, refresh, notice, reloadSession, geography } = useApp()
  const { lang, t } = useLang()
  const here = info.current,
    edit = mode === "update",
    station = mode === "place"
  const [country, setCountry] = useState(place?.country || here.country)
  const [zone, setZone] = useState(place?.time_zone || here.time_zone)
  const [cur, setCur] = useState(here.base_currency)
  const locked =
    mode === "branch" ||
    (edit &&
      (info.currency_locked ||
        here.entity_type === "branch" ||
        info.offices.some((o) => o.entity_type === "branch")))
  const submit = useSubmit(async (form, key) => {
    const common = { ...Object.fromEntries(form.entries()), country, time_zone: zone }
    if (station)
      await api("locations" + (place ? "/" + place.id : ""), {
        data: { ...common, code: place?.code || String(form.get("code")).trim().toUpperCase() },
        key,
        version: place?.version,
        method: place ? "PATCH" : "POST",
      })
    else {
      await api("offices", {
        data: {
          ...common,
          code: String(form.get("code")).trim().toUpperCase(),
          base_currency: cur,
          action: mode,
        },
        key,
        version: here.version,
      })
      reloadSession()
    }
    notice(
      station
        ? t("地点已保存", "Location saved")
        : edit
          ? t("机构资料已更新", "Profile updated")
          : t("已建立机构，可从顶部切换。", "Office created. Switch from the top bar."),
    )
    refresh()
    close()
  })
  if (!geography) return null
  const select = (code: string) => {
    setCountry(code)
    const choice = geography.countries[code]
    const zone = primaryZones[code]
    setZone(geography.zones.includes(zone) ? zone : choice.zones[0] || "UTC")
    if (!locked && choice.currency) setCur(choice.currency)
  }
  const title = station
    ? place
      ? t("编辑地点", "Edit location")
      : t("新增地点", "New location")
    : edit
      ? t("机构资料", "Office profile")
      : mode === "company"
        ? t("新增公司", "New company")
        : t("新增分支", "New branch")
  return (
    <Modal title={title} close={close} locked={submit.busy} size="large">
      <form onSubmit={submit.run}>
        <div className="modal-body stack">
          {!station && !edit && (
            <Flag>
              {t(
                "新机构独立管理成员与业务。你将成为管理员，其他成员需要另行邀请。",
                "The new workspace has separate members and operations. You become its admin. Invite other users separately.",
              )}
            </Flag>
          )}
          <div className="form-grid">
            {station ? (
              <label>
                {t("地点类型", "Type")}
                <select name="kind" defaultValue={place?.kind || "port"}>
                  {Object.entries(types).map(([k, name]) => (
                    <option value={k} key={k}>
                      {t(...name)}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <label>
                {t("机构名称", "Legal or branch name")}
                <input name="name" required maxLength={100} defaultValue={edit ? here.name : ""} />
              </label>
            )}
            <label>
              {station ? t("地点代码", "Location code") : t("机构代码", "Office code")}
              <input
                name="code"
                defaultValue={place?.code || (edit ? here.code : "")}
                disabled={!!place}
                required
                minLength={station ? 5 : 2}
                maxLength={station ? 5 : 24}
                placeholder={station ? country + "XXX" : "HQ01"}
              />
            </label>
            <label>
              {t("国家或地区", "Country or region")}
              <select
                name="country"
                value={country}
                onChange={(e) => select(e.target.value)}
                disabled={!!place}
              >
                {Object.entries(geography.countries).map(([code, d]) => (
                  <option key={code} value={code}>
                    {code} · {d[lang]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("业务时区", "Time zone")}
              <select name="time_zone" value={zone} onChange={(e) => setZone(e.target.value)}>
                {geography.zones.map((z) => (
                  <option key={z}>{z}</option>
                ))}
              </select>
            </label>
            {station ? (
              <>
                <label>
                  {t("中文名称", "Chinese name")}
                  <input name="zh" required maxLength={110} defaultValue={place?.zh} />
                </label>
                <label>
                  {t("英文名称", "English name")}
                  <input name="en" required maxLength={110} defaultValue={place?.en} />
                </label>
                <label>
                  {t("经度", "Longitude")}
                  <input
                    name="lon"
                    type="number"
                    step=".000001"
                    min="-180"
                    max="180"
                    required
                    defaultValue={place?.lon}
                  />
                </label>
                <label>
                  {t("纬度", "Latitude")}
                  <input
                    name="lat"
                    type="number"
                    step=".000001"
                    min="-90"
                    max="90"
                    required
                    defaultValue={place?.lat}
                  />
                </label>
              </>
            ) : (
              <>
                <label>
                  {t("默认界面语言", "Default language")}
                  <select name="language" defaultValue={edit ? here.language : ""}>
                    <option value="">{t("跟随登录页", "Use sign-in language")}</option>
                    <option value="zh">简体中文</option>
                    <option value="en">English</option>
                  </select>
                </label>
                <label>
                  {t("本位币", "Base currency")}
                  <select
                    name="base_currency"
                    disabled={locked}
                    value={cur}
                    onChange={(e) => setCur(e.target.value)}
                  >
                    {Object.entries(geography.currencies).map(([code, d]) => (
                      <option value={code} key={code}>
                        {code} · {d[lang]}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("税务登记号", "Tax registration")}
                  <input name="tax_number" maxLength={90} defaultValue={edit ? here.tax_number : ""} />
                </label>
                <label className="full">
                  {t("办公地址", "Office address")}
                  <textarea
                    rows={2}
                    name="address"
                    maxLength={400}
                    defaultValue={edit ? here.address : ""}
                  />
                </label>
              </>
            )}
          </div>
          <p className="hint">
            {station
              ? t(
                  "地点代码使用两位国家或地区代码加三位字母或数字 2–9。坐标将用于航线图。",
                  "Use a country prefix plus three letters or digits 2–9. Coordinates are used on the route map.",
                )
              : t(
                  "分支与所属公司共用本位币。不同本位币的独立机构请选择新增公司。请核对当地时区。",
                  "Branches share the company currency. Use a new company for a different functional currency. Verify the time zone.",
                )}
          </p>
        </div>
        <FormFooter busy={submit.busy} error={submit.error} close={close} />
      </form>
    </Modal>
  )
}
export function OfficePanel() {
  const { t, lang } = useLang()
  const { workspace: ws, geography } = useApp()
  const [active, show] = useState<{ mode: Mode; place?: Place }>()
  const [page, go] = useState(1)
  const admin = ws.role === "admin"
  const { data: info, error } = useQuery<OfficeInfo>("offices")
  const places = useQuery<Page<Place>>(admin ? "locations?page=" + page : null)
  if (!info || !geography) return <Load error={error} />
  const here = info.current
  return (
    <>
      <Card
        title={
          <>
            <Building2 size={17} />
            {t("机构与地区", "Organization & region")}
          </>
        }
        actions={
          admin && (
            <>
              <button className="btn" onClick={() => show({ mode: "update" })}>
                <PenLine size={15} />
                {t("机构资料", "Profile")}
              </button>
              {!ws.training && ws.entity_type === "company" && (
                <>
                  <button className="btn" onClick={() => show({ mode: "branch" })}>
                    <Plus size={15} />
                    {t("新增分支", "New branch")}
                  </button>
                  <button className="btn" onClick={() => show({ mode: "company" })}>
                    <Plus size={15} />
                    {t("新增公司", "New company")}
                  </button>
                </>
              )}
            </>
          )
        }
      >
        <div className="stack">
          <DetailList
            items={[
              [t("机构代码", "Code"), here.code],
              [t("国家或地区", "Region"), geography.countries[here.country]?.[lang] || here.country],
              [t("本位币", "Base currency"), here.base_currency],
              [t("业务时区", "Time zone"), here.time_zone],
              [t("当地日期", "Local date"), here.today],
              [
                t("默认界面语言", "Default language"),
                here.language === "zh"
                  ? "简体中文"
                  : here.language === "en"
                    ? "English"
                    : t("跟随登录页", "Use sign-in language"),
              ],
              [t("税务登记号", "Tax registration"), here.tax_number],
              [t("办公地址", "Office address"), here.address],
            ]}
          />
          {info.offices.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("所属机构", "Offices")}</th>
                    <th>{t("类型", "Type")}</th>
                    <th>{t("地区", "Region")}</th>
                    <th>{t("本位币", "Base")}</th>
                    <th>{t("时区", "Time zone")}</th>
                  </tr>
                </thead>
                <tbody>
                  {info.offices.map((o) => (
                    <tr key={o.id}>
                      <td>
                        {o.code} · {o.name}
                      </td>
                      <td>{o.entity_type === "branch" ? t("分支", "Branch") : t("公司", "Company")}</td>
                      <td>{o.country}</td>
                      <td>{o.base_currency}</td>
                      <td>{o.time_zone}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </Card>
      {admin && (
        <Card
          title={t("自定义作业地点", "Custom locations")}
          actions={
            <button className="btn" onClick={() => show({ mode: "place" })}>
              <MapPinPlus size={16} />
              {t("新增地点", "New location")}
            </button>
          }
        >
          {places.error ? (
            <Flag danger>{places.error}</Flag>
          ) : places.data?.count ? (
            <>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("地点", "Location")}</th>
                      <th>{t("类型", "Type")}</th>
                      <th>{t("时区", "Time zone")}</th>
                      <th>{t("经纬度", "Coordinates")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {places.data.results.map((loc) => (
                      <tr key={loc.id}>
                        <td>
                          {loc.code} · {loc[lang]}
                        </td>
                        <td>{t(...types[loc.kind])}</td>
                        <td>{loc.time_zone}</td>
                        <td>
                          {loc.lon}, {loc.lat}
                        </td>
                        <td>
                          <button
                            className="plain link"
                            onClick={() => show({ mode: "place", place: loc })}
                          >
                            {t("编辑", "Edit")}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pager page={page} onPage={go} total={places.data.count} />
            </>
          ) : (
            <p className="hint">
              {t(
                "补充团队使用的机场、仓库、港口、堆场与铁路站。",
                "Add the airports, warehouses, ports, depots and rail terminals used by your team.",
              )}
            </p>
          )}
        </Card>
      )}
      {active && <ProfileForm {...active} info={info} close={() => show(undefined)} />}
    </>
  )
}
