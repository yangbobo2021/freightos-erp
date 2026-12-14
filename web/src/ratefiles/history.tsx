// SPDX-FileCopyrightText: 2026 yangbobo2021
import { useState } from "react"
import { ArrowLeft, ChevronRight, FileSpreadsheet } from "lucide-react"
import { useLang, useQuery } from "../api"
import { timestamp } from "../labels"
import type { Page } from "../types"
import { DownloadButton, Empty, Load, Modal, Pager } from "../ui"
import { Lines, Summary } from "./rows"
import { type Source, type RecordFile, title } from "./data"
import "./desk.css"

const path = "imports/rates/files"

function SourceList({ pick }: { pick: (id: number) => void }) {
  const { t } = useLang(),
    [page, go] = useState(1)
  const response = useQuery<Page<Source>>(path + "?page=" + page)
  if (!response.data) return <Load {...response} />
  const { results, count } = response.data
  if (!count) return <Empty>{t("暂无已确认的运价批次。", "No rate imports yet.")}</Empty>
  return (
    <>
      <div className="rf-results">
        {results.map((x) => (
          <button key={x.id} type="button" className="rf-file-row" onClick={() => pick(x.id)}>
            <FileSpreadsheet size={20} />
            <span>
              <strong>{x.filename}</strong>
              <small>
                #{x.batch} · {timestamp(x.created_at)}
              </small>
            </span>
            <span>
              {x.count}
              {t(" 条", x.count === 1 ? " rate" : " rates")}
            </span>
            <ChevronRight size={16} />
          </button>
        ))}
      </div>
      {count > 30 && <Pager total={count} page={page} onPage={go} />}
    </>
  )
}

function SourceDetail({ id, focus, close }: { id: number; focus?: number; close: () => void }) {
  const { t } = useLang(),
    response = useQuery<RecordFile>(path + "/" + id)
  if (!response.data) return <Load {...response} />
  const data = response.data
  return (
    <>
      <section className="rf-file-heading">
        <div>
          <h3>{data.filename}</h3>
          <small>
            #{data.batch} · {data.author} · {timestamp(data.created_at)}
          </small>
        </div>
        <DownloadButton
          path={path + "/" + id + "/original"}
          name={data.filename}
          label={t("下载原表", "Download original")}
        />
      </section>
      <Summary data={data} history />
      <details className="rf-audit">
        <summary>{t("查看原表列对应与文件摘要", "Column mapping and file checksum")}</summary>
        {data.layout.tabs.map((tab) => (
          <section key={tab.name}>
            <h4>
              {tab.name} · {t("表头在第 " + tab.header + " 行", "Header row " + tab.header)}
            </h4>
            <dl>
              {tab.fields.map((field, n) => (
                <div key={n}>
                  <dt>
                    #{n + 1}　{tab.titles[n] || "—"}
                  </dt>
                  <dd>{title(t, field)}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
        <p className="hint">SHA-256 · {data.checksum}</p>
      </details>
      <Lines data={data} focus={focus} close={close} />
    </>
  )
}

export function SourceHistory({
  initial,
  focus,
  close,
}: {
  initial?: number
  focus?: number
  close: () => void
}) {
  const { t } = useLang(),
    [id, pick] = useState(initial)
  return (
    <Modal
      title={id ? t("运价来源", "Rate source") : t("运价导入批次", "Rate imports")}
      close={close}
      size="rate-files"
    >
      <div className="modal-body rf-stack">
        {id ? (
          <>
            <div>
              <button type="button" className="link" onClick={() => pick(undefined)}>
                <ArrowLeft size={14} />
                {t("全部导入批次", "All rate imports")}
              </button>
            </div>
            <SourceDetail id={id} focus={initial === id ? focus : undefined} close={close} />
          </>
        ) : (
          <SourceList pick={pick} />
        )}
      </div>
    </Modal>
  )
}
