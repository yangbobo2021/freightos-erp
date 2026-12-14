// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { day } from "../src/labels"
import {
  type Add,
  button,
  colleague,
  currentRecord,
  dialog,
  field,
  fit,
  link,
  test,
  unique,
} from "./support"

async function fits(p: Page) {
  await fit(p)
  await expect
    .poll(() => dialog(p).evaluate((node) => node.scrollWidth - node.clientWidth))
    .toBeLessThanOrEqual(1)
}

async function overdue(add: Add) {
  const c = await add("customers", { name: "Oak & Clay " + unique() })
  const lane = { direction: "export", origin: "CNSHA", destination: "DEHAM" }
  const s = await add("consols", {
    ...lane,
    carrier: "Atlas Atlantic",
    voyage: "PF608",
    vessel: "Mercury",
    mbl: "MA-" + unique(),
    cutoff: day(-10),
    etd: day(-8),
    eta: day(-3),
  })
  const j = await add("shipments", {
    ...lane,
    customer: c.id,
    consol: s.id,
    hbl: "LCL-" + unique(),
    ready_on: day(-13),
    equipment: "LCL",
    booking: "BN-" + unique(),
    quantity: 1,
    goods: "Stoneware",
    weight: 650,
    volume: 4,
    packages: 35,
  })
  const path = "shipments/" + j.id + "/advance"
  let version = j.version
  for (const [stage, n] of [
    ["booked", -12],
    ["loaded", -11],
    ["cleared", -10],
    ["departed", -8],
  ] as const) {
    version = (
      await add(path, { stage, occurred_on: day(n), evidence: "Origin tally " + stage }, version)
    ).version
  }
  return {
    j,
    path,
    version,
    report:
      "/performance?report=service&by=created&metric=missing_arr&include=positive&f_customer=" + c.id,
  }
}

test("Assign only the selected air job and revisit the original drill from its decision", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Seabird Electronics " + unique()
  const c = await add("customers", { name: party })
  const goods = {
    customer: c.id,
    equipment: "LOOSE",
    mode: "air",
    direction: "import",
    origin: "DEFRA",
    destination: "CNPVG",
    quantity: 7,
    packages: 7,
    goods: "Switches",
  }
  const a = await add("shipments", { ...goods, hbl: "AIR-A-" + unique() })
  const b = await add("shipments", { ...goods, hbl: "AIR-B-" + unique() })
  const other = await add("shipments", {
    customer: c.id,
    origin: "CNSHA",
    destination: "DEHAM",
    quantity: 1,
    equipment: "LCL",
  })
  const path =
    "/performance?report=volume&metric=missing_kg&include=positive&group=mode&segment=air&slice=" +
    day() +
    "&f_customer=" +
    c.id
  await p.goto(path)
  await button(p, "分析跟进事项").click()
  const d = dialog(p)
  await expect(d.locator("article")).toHaveCount(2)
  await expect(d).not.toContainText(other.number)
  await expect(d).toContainText("本页可交办 2")
  await expect(d.locator("input:checked")).toHaveCount(0)
  const accept = button(d, "确认交办")
  await expect(accept).toBeDisabled()
  await button(d, "选择本页可交办项").click()
  await d.getByRole("checkbox", { name: "选择 " + a.number }).uncheck()
  await expect(d.getByRole("checkbox", { name: "选择 " + b.number })).toBeChecked()
  await field(d, "reason").fill("装箱文件尚缺预计重量及体积，请向发货人核实。")
  await expect(accept).toBeDisabled()
  await field(d, "checked").check()
  await fits(p)
  await accept.click()
  await expect(d).toContainText("已交办 1 票")
  await expect(d).toContainText(b.number)
  await expect(d).not.toContainText(a.number)
  const task = d.locator("a[href^='/tasks/']")
  const toTask = await task.getAttribute("href")
  const proposal = d.locator("a[href^='/studio/']")
  const toPlan = await proposal.getAttribute("href")
  const plan = await currentRecord(p, toPlan!.replace("/studio/", "/briefs/"))
  expect(plan.inputs.followup_origin.scope).toMatchObject({
    f_customer: String(c.id),
    segment: "air",
    slice: day(),
    include: "positive",
    metric: "missing_kg",
  })
  expect((await currentRecord(p, toTask!)).shipment).toEqual(b.id)
  await proposal.click()
  await expect(p.locator(".review-origin")).toContainText("缺毛重")
  await expect(p.locator(".review-origin")).toContainText("核对时选中 2 票")
  await expect(link(p, b.number).first()).toBeVisible()
  await link(p, "用原筛选复查当前报表").click()
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(2)
  await button(p, "分析跟进事项").click()
  await expect(d.locator(".fr-job.assigned")).toContainText(b.number)
  await expect(d.locator(".fr-job.ready")).toContainText(a.number)
  await expect(d.locator(".fr-job.assigned a[href^='/tasks/']")).toHaveAttribute("href", toTask!)
  const viewer = await colleague(browser, add, "auditor")
  try {
    await viewer.goto(path)
    await expect(viewer.locator(".mt-records tbody tr")).toHaveCount(2)
    await expect(button(viewer, "分析跟进事项")).toHaveCount(0)
  } finally {
    await viewer.close()
  }
})

test("Resolve an overdue ocean signal on a phone only after evidence reaches the job", async ({
  page: p,
  add,
}) => {
  const { j, report, path, version } = await overdue(add)
  await p.setViewportSize({ width: 390, height: 844 })
  await p.goto(report)
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await button(p, "Review follow-ups").click()
  const d = dialog(p)
  await expect(d.locator(".fr-job")).toHaveCount(1)
  await expect(d).toContainText("Arrival unverified")
  await expect(d).toContainText("3d elapsed")
  await expect(d).toContainText("Limited history")
  await d.locator("details.performance summary").click()
  await expect(d).toContainText("Minimum 5 services")
  await fits(p)
  await d.getByRole("checkbox", { name: "Select " + j.number }).check()
  await field(d, "reason").fill("Carrier desk has no arrival tally yet")
  await field(d, "checked").check()
  await button(d, "Confirm tasks").click()
  await expect(d.locator(".fr-receipts")).toContainText(j.number)
  await fits(p)
  const task = (await d.locator("a[href^='/tasks/']").getAttribute("href"))!
  const proposal = (await d.locator("a[href^='/studio/']").getAttribute("href"))!
  await button(d, "Back to report").click()
  await add(task.slice(1) + "/complete", { resolution: "Contacted line" }, 1)
  await p.reload()
  await button(p, "Review follow-ups").click()
  await expect(d).toContainText("Prior follow-up completed")
  await expect(d.locator(".fr-job a[href^='/tasks/']")).toHaveAttribute("href", task)
  await button(d, "Back to report").click()
  await p.goto(proposal)
  await expect(p.locator(".review-origin")).toContainText("Arrival unverified")
  await expect(p.locator(".effect-body")).toContainText("The original issue is still flagged")
  await add(
    path,
    { stage: "arrived", occurred_on: day(-1), evidence: "Destination arrival tally" },
    version,
  )
  await p.reload()
  await expect(p.locator(".effect-body")).toContainText("This issue is no longer flagged")
  await link(p, "Reopen current figures with original filters").click()
  await expect(p.locator(".mt-records")).toContainText("Contributing records · 0")
  await expect(button(p, "Review follow-ups")).toHaveCount(0)
  await fit(p)
})

test("An arrival between review and confirmation keeps the obsolete suggestion from dispatch", async ({
  page: p,
  add,
}) => {
  const { j, report, path, version } = await overdue(add)
  await p.goto(report)
  await button(p, "分析跟进事项").click()
  const d = dialog(p)
  await d.getByRole("checkbox", { name: "选择 " + j.number }).check()
  const note = "请查收港口回单"
  await field(d, "reason").fill(note)
  await field(d, "checked").check()
  await add(path, { stage: "arrived", occurred_on: day(-1), evidence: "Carrier tally" }, version)
  await button(d, "确认交办").click()
  await expect(d).toContainText("已变化")
  await expect(field(d, "reason")).toHaveValue(note)
  await expect(button(d, "确认交办")).toBeDisabled()
  await button(d, "刷新报表").click()
  await expect(p.locator(".mt-records")).toContainText("构成明细 · 0")
  await expect(button(p, "分析跟进事项")).toHaveCount(0)
})

test("Change pages without carrying assignments into a new group of matching jobs", async ({
  page: p,
  add,
}) => {
  const c = await add("customers", { name: "Laminate Yard " + unique() })
  const ids = []
  for (let i = 1; i <= 13; i++) {
    ids.push(
      await add("shipments", {
        customer: c.id,
        origin: "CNSHA",
        destination: "DEHAM",
        quantity: 1,
        packages: i,
        goods: "Flooring",
        equipment: "LCL",
        hbl: "BOX-" + i + "-" + unique(),
        weight: 45 * i,
      }),
    )
  }
  await p.goto(
    "/performance?report=volume&metric=missing_cbm&include=positive&group=direction&segment=export&f_customer=" +
      c.id,
  )
  await button(p, "分析跟进事项").click()
  const d = dialog(p)
  await expect(d.locator(".fr-job.ready")).toHaveCount(12)
  const visible = await d
    .locator(".fr-job")
    .evaluateAll((rows) => rows.map((row) => row.getAttribute("aria-label")))
  const last = ids.filter((j) => !visible.includes(j.number))
  expect(last.length).toEqual(1)
  await button(d, "选择本页可交办项").click()
  await expect(d.locator("input:checked")).toHaveCount(12)
  await expect(button(d, "下一页")).toHaveCount(0)
  await button(d, "取消全选").click()
  await button(d, "下一页").click()
  await expect(d.locator(".fr-job.ready")).toHaveCount(1)
  await expect(d.locator(".fr-job.ready")).toContainText(last[0].number)
  await expect(d.locator("input:checked")).toHaveCount(0)
  await button(d, "选择本页可交办项").click()
  await field(d, "reason").fill("查一票装箱单")
  await field(d, "checked").check()
  await field(d, "reason").fill("仅核对末票的提货体积")
  await expect(field(d, "checked")).not.toBeChecked()
  await field(d, "checked").check()
  await button(d, "确认交办").click()
  await expect(d.locator(".fr-receipts>div")).toHaveCount(1)
  await expect(d.locator(".fr-receipts")).toContainText(last[0].number)
  await button(d, "返回报表").click()
  await button(p, "分析跟进事项").click()
  await expect(d.locator(".fr-job.ready")).toHaveCount(12)
  await button(d, "下一页").click()
  await expect(d.locator(".fr-job.assigned")).toContainText(last[0].number)
  await expect(button(d, "确认交办")).toHaveCount(0)
})
