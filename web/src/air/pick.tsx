// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Job } from "../types"
import { Action } from "../work/action"
import "../work/work.css"

export default function Pick({ job, close }: { job: Job; close: () => void }) {
  return (
    <Action
      path="work/air-files/0"
      step={{
        code: "match",
        initial: {
          jobs: [{ shipment: job.id, house: job.hbl, direct: job.direct, pieces: job.packages }],
        },
      }}
      close={close}
    />
  )
}
