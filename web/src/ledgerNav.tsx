// SPDX-FileCopyrightText: 2026 yangbobo2021
import { NavLink } from "react-router-dom"
import { useApp, useLang } from "./api"
import { ledgerLinks } from "./ledgerLinks"
import "./ledger.css"

export function LedgerNav() {
  const { t } = useLang(),
    { workspace } = useApp()
  return (
    <nav className="job-tabs ledger-tabs noprint">
      {ledgerLinks(workspace.role).map(({ path, name }) => (
        <NavLink key={path} to={path} end={path === "/charges"}>
          {t(...name)}
        </NavLink>
      ))}
    </nav>
  )
}
