// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { open, lookup, save, peerAccess, type Add } from "./support"
import { fileEvidence, inMinutes, routing } from "./road"

export async function tripFixture(p: Page, add: Add, manager: Page, mobile: Page) {
  const account = (await (await mobile.request.get("/api/session/")).json()).user.username
  const built = await routing(add, await peerAccess(manager), async (driver) => {
    await p.goto(driver.link)
    await open(p, "绑定司机账号", fileEvidence)
    await lookup(p, "account", account)
    await save(p)
  })
  const { first, duty, matrix, item } = built
  const session = await (await p.request.get("/api/session/")).json()
  const workspace = session.workspaces.find((x: { name: string }) => x.name === "澜桥物流验收")
  const info = async (url: string) => {
    const response = await p.request.get("/api" + url + "/", {
      headers: { "X-Workspace": String(workspace.id) },
    })
    expect(response.ok()).toBeTruthy()
    return response.json()
  }
  const options = (await add("work/route-plans/0/solve", {
    matrix: matrix.id,
    orders: [{ order: item.id }],
    teams: [{ origin: first.id, destination: first.id, shift: duty.id, per_km: "1.2" }],
  })) as unknown as { preview: { options: { values: object }[] } }
  const plan = await add("work/route-plans/0/reserve", {
    ...options.preview.options[0].values,
    ...fileEvidence,
  })
  const url = "/work/road-runs/" + (await info(plan.link)).content.extra.runs[0]
  const run = await info(url)
  const respond = await peerAccess(mobile)
  await respond(
    duty.link.slice(1) + "/accept",
    { at: inMinutes(-165), person: "driver", decision: "accept", ...fileEvidence },
    (await info(duty.link)).version,
  )
  await add(url.slice(1) + "/offer", { at: inMinutes(-160), ...fileEvidence }, run.version)
  return { ...built, plan, url, run, respond, info }
}

export async function startTrip(f: Awaited<ReturnType<typeof tripFixture>>) {
  const { duty, respond, info, url, id } = f
  const step = async (action: string, n: number, values: object = {}, link = url) =>
    respond(
      link.slice(1) + "/" + action,
      { at: inMinutes(n), ...fileEvidence, ...values },
      (await info(link)).version,
    )
  await step("respond", -155, { decision: "accept" })
  await step("begin", -150, { power: "RG" + id, km: 50000, check_0_0: true, check_0_1: true }, duty.link)
  await step("begin", -106, { site: "A" + id, plate: "RG" + id, km: 50000 })
  return step
}
