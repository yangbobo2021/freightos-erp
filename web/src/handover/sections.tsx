// SPDX-FileCopyrightText: 2026 yangbobo2021
import { NavLink } from "react-router-dom"
import { useLang } from "../api"
export function Sections() {
  const { t } = useLang()
  return (
    <nav className="xl-nav">
      <NavLink end to="/handover">
        {t("授权关系", "Connections")}
      </NavLink>
      <NavLink to="/handover/in">{t("收件箱", "Inbox")}</NavLink>
      <NavLink to="/handover/out">{t("发件箱", "Outbox")}</NavLink>
    </nav>
  )
}
