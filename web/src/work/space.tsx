// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Job } from "../types"
import { Action } from "./action"
import "./work.css"

export default function Pick({ job, close }: { job: Job; close: () => void }) {
  const air = job.mode === "air"
  return (
    <Action
      path={air ? "work/air-files/0" : "work/ocean-bookings/0"}
      step={{
        code: "match",
        initial: air
          ? {
              jobs: [{ shipment: job.id, house: job.hbl, direct: job.direct, pieces: job.packages }],
            }
          : {
              jobs: [{ shipment: job.id }],
              slots: job.requires_boxes ? job.quantity : 1,
              suggest: !job.direct,
            },
      }}
      close={close}
    />
  )
}
