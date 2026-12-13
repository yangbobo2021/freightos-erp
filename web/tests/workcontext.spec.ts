// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, open, button, link, dialog, field, fit, unique, currentRecord } from "./support"

test("Carry a verified air house into planning and hand off the same shipment to service", async ({
  page: p,
  add,
}) => {
  const tag = unique()
  const customer = await add("customers", { name: "Quay Lights " + tag })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNPVG",
    destination: "DEFRA",
    mode: "air",
    direction: "import",
    equipment: "LOOSE",
    quantity: 1,
    goods: "Lighting",
    packages: 7,
    weight: "32",
    hbl: "AW" + tag,
  })
  const path = "/shipments/" + job.id
  await p.goto(path)
  await p.setViewportSize({ width: 360, height: 780 })
  await link(p, "航空档案").click()
  const scope = p.getByRole("region", { name: "关联筛选" })
  await expect(scope).toContainText(job.number)
  await expect(scope).toContainText("CNPVG → DEFRA")
  await expect(scope).toContainText("AW" + tag)
  await open(p, "从单票配舱")
  await expect(field(dialog(p), "jobs-0-shipment")).toHaveValue(new RegExp(job.number))
  await expect(field(dialog(p), "jobs-0-house")).toHaveValue("AW" + tag)
  await expect(field(dialog(p), "jobs-0-pieces")).toHaveValue("7")
  await field(dialog(p), "jobs-0-house").fill("Revised")
  await button(dialog(p), "取消").click()
  await link(scope, job.number).click()
  await expect(p).toHaveURL(path)
  await link(p, "服务工单").click()
  await expect(scope).toContainText(job.number)
  await open(p, "登记客户请求")
  await expect(field(dialog(p), "shipment")).toHaveValue(new RegExp(job.number))
  await expect(field(dialog(p), "customer")).toHaveValue("")
  await button(dialog(p), "取消").click()
  await p.goto("/work/service-cases?shipment=" + job.id + "&subject=DRAFT&contact=Customer")
  await open(p, "登记客户请求")
  await expect(field(dialog(p), "shipment")).toHaveValue(new RegExp(job.number))
  await expect(field(dialog(p), "subject")).toHaveValue("")
  await expect(field(dialog(p), "contact")).toHaveValue("")
  await button(dialog(p), "取消").click()
  await link(p, "清除关联筛选").click()
  await expect(scope).toHaveCount(0)
  await open(p, "登记客户请求")
  await expect(field(dialog(p), "shipment")).toHaveValue("")
  await button(dialog(p), "取消").click()
  await fit(p)
  expect((await currentRecord(p, path)).hbl).toEqual("AW" + tag)
  expect(
    (await currentRecord(p, "/work/service-cases")).rows.some((r: unknown) =>
      JSON.stringify(r).includes(job.number),
    ),
  ).toBe(false)
})

test("Do not infer a customer role from an ocean filter or continue with an unrelated source", async ({
  page: p,
  add,
}) => {
  const client = await add("customers", { name: "South imports " + unique() })
  const partner = await add("customers", { name: "Terminal " + unique() })
  const job = await add("shipments", {
    customer: client.id,
    origin: "CNSHA",
    destination: "GBLON",
    equipment: "40HQ",
    quantity: 4,
  })
  await p.goto("/work/ocean-bookings?customer=" + client.id)
  await open(p, "新建海运订舱")
  await expect(field(dialog(p), "customer")).toHaveValue("")
  await expect(field(dialog(p), "partner")).toHaveValue("")
  await button(dialog(p), "取消").click()
  await p.goto("/work/ocean-bookings?shipment=" + job.id)
  await p.locator(".lang").click()
  await p.setViewportSize({ width: 320, height: 812 })
  const origin = p.getByRole("region", { name: "Linked records" })
  await expect(origin).toContainText(job.number)
  await open(p, "Plan from jobs")
  await expect(field(dialog(p), "jobs-0-shipment")).toHaveValue(new RegExp(job.number))
  await expect(field(dialog(p), "slots")).toHaveValue("4")
  await button(dialog(p), "Cancel").click()
  await p.goto("/work/service-cases?customer=" + partner.id + "&shipment=" + job.id)
  await expect(origin.getByRole("alert")).toContainText("no longer match")
  await fit(p)
  await open(p, "New service request")
  await expect(field(dialog(p), "shipment")).toHaveValue("")
  await expect(field(dialog(p), "customer")).toHaveValue("")
})
