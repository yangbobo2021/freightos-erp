// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  button,
  currentRecord,
  field,
  fill,
  fit,
  dialog,
  link,
  save,
  unique,
  colleague,
} from "./support"

test("Ask about an air import, assign a live blocker and carry the checked date to recording", async ({
  page: p,
  add,
  browser,
}) => {
  const token = unique()
  const team = await colleague(browser, add, "dispatch")
  try {
    const session = await (await team.request.get("/api/session/")).json()
    const person = (await currentRecord(p, "/team")).find(
      (r: { username: string }) => r.username === session.user.username,
    )
    const customer = await add("customers", { name: "Aerial Dispatch " + token })
    const lane = { origin: "DEFRA", destination: "CNPVG", mode: "air", direction: "import" }
    const master = await add("consols", {
      ...lane,
      carrier: "Pine Air",
      vessel: "NW940",
      voyage: "03",
      etd: day(-2),
      eta: day(-1),
      mbl: "PINE-" + token,
    })
    const job = await add("shipments", {
      ...lane,
      quantity: 1,
      equipment: "LOOSE",
      customer: customer.id,
      consol: master.id,
      booking: "PA-" + token,
    })
    const source = "shipments/" + job.id
    await add(
      source + "/advance",
      { stage: "booked", evidence: "AWB received", occurred_on: day(-2) },
      job.version,
    )
    await p.goto("/" + source)
    await button(p, "分析此票").click()
    await button(dialog(p), "下一节点还缺什么？").click()
    const proof = dialog(p).getByLabel("回答依据")
    await expect(proof).toContainText("品名与件重")
    await expect(proof).toContainText("主分单")
    await link(proof, "打开原记录").click()
    const check = p.getByRole("region", { name: "节点预查" })
    await expect(check).toContainText("待处理环节 · 2")
    const cargo = check.locator("li").filter({ hasText: "品名与件重" })
    await button(cargo, "交办").click()
    await expect(field(dialog(p), "owner")).toHaveAttribute("required", "")
    await field(dialog(p), "owner").selectOption(String(person.id))
    await save(p, "保存")
    await expect(link(cargo, "查看交办")).toBeVisible()
    await expect(button(cargo, "交办")).toHaveCount(0)
    const to = await link(cargo, "查看交办").getAttribute("href")
    await team.goto(to!)
    await expect(team.locator("body")).toContainText("跟进 · 品名与件重")
    await expect(team.locator("body")).toContainText(job.number)
    await team.goto("/" + source)
    await button(team, "核对下一节点").click()
    await expect(team.locator(".event-check")).toContainText("待处理环节 · 2")
    await expect(button(team.locator(".event-check"), "补充单票")).toHaveCount(0)
    await team.locator(".lang").click()
    await team.setViewportSize({ width: 360, height: 800 })
    await expect(team.locator(".event-check")).toContainText("Blocked areas")
    await fit(team)
    await p.setViewportSize({ width: 360, height: 800 })
    await fit(p)
    await button(cargo, "补充单票").click()
    await fill(dialog(p), { goods: "陶瓷配件", packages: "5", weight: "52", hbl: "AW-" + token })
    await save(p, "保存")
    await expect(check).toContainText("记录通过预查")
    await check.getByLabel("核对业务日").fill(day(-3))
    await expect(check).toContainText("节点日期应不早于上一节点")
    await check.getByLabel("核对业务日").fill(day(-1))
    await button(check, "按此日期登记").click()
    await expect(field(dialog(p), "occurred_on")).toHaveValue(day(-1))
    await fill(dialog(p), { evidence: "Actual departure " + token })
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("运输中")
    const after = await currentRecord(p, "/" + source)
    expect(after.milestones.find((r: { stage: string }) => r.stage === "departed").occurred_on).toEqual(
      day(-1),
    )
    expect(after.pending_tasks).toEqual(1)
  } finally {
    await team.close()
  }
})

test("A pre-check cannot submit or assign from another revision", async ({ page: p, add }) => {
  const customer = await add("customers", { name: "Homeware " + unique() })
  const job = await add("shipments", {
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "20GP",
    quantity: 1,
    customer: customer.id,
  })
  const path = "shipments/" + job.id
  await p.goto("/" + path + "?checks=1")
  const check = p.locator(".event-check")
  await expect(check).toContainText("请先关联集运")
  await add(
    path + "/advance",
    { stage: "cancelled", evidence: "Instructions withdrawn", occurred_on: day() },
    job.version,
  )
  await button(check, "重新核对").click()
  await expect(check).toContainText("单票已变化")
  await expect(button(check, "交办")).toHaveCount(0)
  await button(check, "刷新业务").click()
  await expect(p.locator("h1 .badge")).toHaveText("已取消")
  await expect(check).toHaveCount(0)
})
