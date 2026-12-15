// SPDX-FileCopyrightText: 2026 yangbobo2021
import { readFileSync } from "node:fs"
import { expect } from "@playwright/test"
import {
  button,
  link,
  open,
  test,
  unique,
  save,
  fit,
  fill,
  field,
  dialog,
  currentRecord,
} from "./support"
import { day } from "../src/labels"
import { portal } from "./client"

test("a shipper revises an air packing list and prints only the requested package labels", async ({
  page: p,
  browser,
  add,
}) => {
  const id = unique(),
    customer = await add("customers", { name: "Nile Shipping " + id })
  const lane = { mode: "air", direction: "export", origin: "CNPVG", destination: "DEFRA" }
  const master = await add("consols", {
    ...lane,
    carrier: "Cirrus",
    vessel: "A320",
    voyage: "AK322",
    mbl: "PRIVATE-" + id,
    etd: day(2),
    eta: day(3),
  })
  const job = await add("shipments", {
    ...lane,
    consol: master.id,
    customer: customer.id,
    hbl: "HJ-" + id,
    booking: "Confirmed " + id,
    equipment: "LOOSE",
    quantity: 1,
    goods: "Clocks",
    packages: 5,
    weight: "120",
    volume: "1.0",
    reference: "PO-" + id,
  })
  await add(
    "shipments/" + job.id + "/advance",
    { stage: "booked", evidence: "Received", occurred_on: day() },
    job.version,
  )
  const g = await portal(browser, add, customer.id, ["track", "packing"], [job.id])
  try {
    await g.setViewportSize({ width: 375, height: 804 })
    await link(g, job.number).click()
    await link(g, "本票装箱单").click()
    await button(g, "编制装箱单").click()
    const template = g.waitForEvent("download")
    await button(g, "下载模板").click()
    expect(
      readFileSync(await (await template).path())
        .subarray(0, 2)
        .toString(),
    ).toBe("PK")
    await field(g, "upload").setInputFiles({
      name: "packing.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        "unit,goods,sku,country,packages,package_type,weight,net,volume,marks\n1,Clocks,000012,CN,2,Carton,50,42,0.4,Part A\n1,Clock cases,000065,DE,3,Carton,71,60,0.6,Part B\n",
      ),
    })
    await button(g, "替换表内明细").click()
    await fit(g)
    await button(g, "核对装箱单").click()
    await expect(g.locator(".pl-summary")).toContainText("核对差异")
    await expect(g.locator(".pl-summary")).toContainText("000012")
    await fit(g)
    await button(g, "提交装箱单").click()
    await expect(g.locator(".cm-result")).toHaveText("核收中")
    await p.goto("/work/packing-plans?q=" + job.number)
    await p.locator('main a[href^="/work/packing-plans/"]').first().click()
    await expect(p.locator(".work-board")).toContainText("当前单票不符")
    await open(p, "要求补正", { answer: "Please recheck the cases." })
    await save(p)
    await button(g, "刷新").click()
    await button(g, "补正装箱单").click()
    await g.getByRole("button", { name: /02 · Clock cases/ }).click()
    await fill(g, { "weight-1": "70" })
    await button(g, "核对装箱单").click()
    await expect(g.locator(".pl-summary")).toContainText("Clock cases")
    await expect(g.locator(".pl-summary")).not.toContainText("核对差异")
    await button(g, "提交装箱单").click()
    await expect(g.locator(".cm-result")).toHaveText("核收中")
    await p.reload()
    await open(p, "核收装箱单", { answer: "List aligned", evidence: "PRIVATE CHECK" })
    await field(dialog(p), "use").selectOption("adopt")
    await save(p)
    await expect(p.locator("h1 .badge")).toHaveText("已核收")
    const saved = await currentRecord(p, "/shipments/" + job.id)
    expect(saved.stage).toBe("booked")
    await button(g, "刷新").click()
    const file = g.waitForEvent("download")
    await button(g, "下载箱单 · XLSX").click()
    expect((await file).suggestedFilename()).toMatch(/-V2\.xlsx$/)
    await button(g, "查看此版").click()
    await expect(g.locator("main")).toContainText("121")
    await button(g, "包件标签").click()
    await fill(g, { first: "2", last: "4" })
    await button(g, "生成标签").click()
    await expect(g.locator(".pl-labels section")).toHaveCount(3)
    await expect(g.locator(".pl-labels section").first()).toContainText("2 / 5")
    await expect(g.locator(".pl-labels section").last()).toContainText("Part B")
    await expect(g.locator(".pl-labels")).toContainText("HAWB · HJ-" + id)
    await expect(g.locator(".pl-labels")).toContainText("FRA")
    await expect(g.locator("main")).not.toContainText("PRIVATE")
    await expect(g.locator(".pl-labels svg").first()).toHaveAttribute(
      "aria-label",
      job.number + "-00002",
    )
    await expect(g.locator(".pl-labels svg rect").first()).toBeVisible()
    await fit(g)
    await g.emulateMedia({ media: "print" })
    await expect(g.locator(".portal-nav")).toBeHidden()
    await expect(g.locator(".pl-labels")).toBeVisible()
    const pdf = await g.pdf({ format: "A4" })
    expect(pdf.subarray(0, 4).toString()).toBe("%PDF")
    expect(pdf.toString("latin1").match(/\/Type\s?\/Page\b/g)?.length).toBe(1)
  } finally {
    await g.close()
  }
})

test("a shipper can correct dimensioned pieces on a phone and reopen the recalculated draft", async ({
  browser,
  add,
  page: p,
}) => {
  const id = unique()
  const customer = await add("customers", { name: "Vine Packing " + id })
  const job = await add("shipments", {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "DEFRA",
    customer: customer.id,
    equipment: "LOOSE",
    quantity: 1,
    goods: "Sample",
    packages: 3,
    weight: "28.35",
    volume: "0.18",
    reference: "P-" + id,
  })
  const g = await portal(browser, add, customer.id, ["track", "packing"], [job.id])
  try {
    await g.setViewportSize({ width: 375, height: 804 })
    await link(g, job.number).click()
    await link(g, "本票装箱单").click()
    await button(g, "编制装箱单").click()
    await field(g, "upload").setInputFiles({
      name: "sizes.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        "unit,goods,country,packages,package_type,weight,length_cm,width_cm,height_cm,volume\n1,Sample,GB,2,CTN,28.35,50,40,30,0.120\n",
      ),
    })
    await button(g, "替换表内明细").click()
    const length = field(g, "length_cm-0")
    await expect(length).toBeVisible()
    expect(await length.evaluate((node: HTMLInputElement) => node.validity.valid)).toBe(true)
    await fill(g, { "packages-0": "3" })
    await button(g, "核对装箱单").click()
    const summary = g.locator(".pl-summary")
    await expect(summary).toContainText("0.18")
    await expect(summary).not.toContainText("核对差异")
    await g.getByText("仅保存草稿").click()
    await button(g, "保存草稿").click()
    await expect(g.getByText(/未提交草稿/).first()).toBeVisible()
    await g.reload()
    await button(g, "继续编辑").click()
    await expect(field(g, "packages-0")).toHaveValue("3")
    await fill(g, { "packages-0": "2" })
    await button(g, "核对装箱单").click()
    await expect(summary).toContainText("核对差异")
    await expect(summary).toContainText("0.12")
    await button(g, "返回修改").click()
    await fill(g, { "packages-0": "3", "width_cm-0": "40.01" })
    await button(g, "核对装箱单").click()
    await expect(summary).not.toContainText("核对差异")
    await fit(g)
    await button(g, "提交装箱单").click()
    await expect(g.locator(".cm-result")).toHaveText("核收中")
    const unchanged = await currentRecord(p, "/shipments/" + job.id)
    expect(unchanged.stage).toBe("draft")
    expect(unchanged.cargo_summary.lines).toBe(0)
    await fit(g)
  } finally {
    await g.close()
  }
})
