// SPDX-FileCopyrightText: 2026 yangbobo2021
import { fileEvidence } from "./road"
import { startTrip, tripFixture } from "./trips"

export async function finishTrip(f: Awaited<ReturnType<typeof tripFixture>>) {
  const step = await startTrip(f)
  const A = "A" + f.id,
    B = "B" + f.id
  const a = { sequence: 1, site: A }
  const b = { sequence: 2, site: B }
  const batch = { order: f.item.number, pieces: 4, witness: "Alain", ...fileEvidence }
  await step("arrive", -105, { ...a, km: 50000 })
  await step("work", -100, a)
  await step("handover", -94, { ...a, ...batch, reference: "P" + f.id })
  await step("leave", -91, a)
  await step("arrive", -70, { ...b, km: 50012 })
  await step("work", -51, b)
  await step("handover", -46, { ...b, ...batch, reference: "D" + f.id })
  await step("leave", -43, b)
  await step("arrive", -18, { sequence: 3, site: A, km: 50027 })
}
