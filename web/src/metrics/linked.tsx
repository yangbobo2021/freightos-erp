// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useRef } from "react"
import { Link, useLocation, useParams } from "react-router-dom"
import { ArrowLeft } from "lucide-react"
import { useApp, useLang } from "../api"
import { auditors } from "../labels"
import { Flag } from "../ui"
import Performance from "./index"

export default function LinkedReport() {
  const { workspace } = useApp(),
    { t } = useLang(),
    { id } = useParams(),
    location = useLocation()
  const prior = useRef(location.state?.comparison)
  const back =
    typeof prior.current === "string" ? "/analytics/branches?" + prior.current : "/analytics/branches"
  return (
    <>
      <Link className="back" to={back}>
        <ArrowLeft size={14} />
        {t("返回分支对照", "Back to comparison")}
      </Link>
      {String(workspace.id) === id && !workspace.training && auditors.includes(workspace.role) ? (
        <Performance />
      ) : (
        <Flag danger>
          {t(
            "当前工作空间或岗位与链接不符，请返回分支对照重新核对。",
            "The current office or role does not match this link. Return to the comparison to check access.",
          )}
        </Flag>
      )}
    </>
  )
}
