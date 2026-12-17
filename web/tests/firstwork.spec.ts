// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import {
  test,
  button,
  currentRecord,
  dialog,
  field,
  fill,
  fit,
  save,
  unique,
  colleague,
  peerAccess,
  type Add,
} from "./support"

async function start(p: Page, add: Add) {
  const id = unique(),
    name = "Port start " + id
  const office = await add(
    "offices",
    {
      action: "company",
      name,
      code: "FW" + id,
      country: "CN",
      time_zone: "Asia/Shanghai",
      base_currency: "CNY",
    },
    (await currentRecord(p, "/offices")).current.version,
  )
  const local = await peerAccess(p, office.id)
  await p.goto("/")
  await p.locator(".workspace-button").click()
  await button(p.locator(".popover"), name).click()
  await expect(p.locator(".workspace-button")).toHaveText(name)
  const panel = p.locator(".first-job")
  await expect(panel).toContainText("0 / 3")
  return { id: office.id, local, panel }
}

test("Open the first ocean export enquiry and choose among multiple requests before pricing", async ({
  page: p,
  add,
}) => {
  const { id, panel, local } = await start(p, add)
  await panel.getByRole("button", { name: /新建客户询价/ }).click()
  await expect(dialog(p).getByRole("heading")).toContainText("新建询价")
  await fill(dialog(p), { subject: "CNSHA 至 DEHAM " + unique(), body: "海运出口 1 x 40HQ 普货" })
  await save(p, "保存")
  await expect(p).toHaveURL(/\/rfqs\/\d+$/)
  const path = new URL(p.url()).pathname
  const first = await currentRecord(p, path, id)
  expect(first.mode).toBe("ocean")
  expect(first.direction).toBe("export")
  await expect(p.locator(".rq-profile")).toContainText("待分派")
  await expect(p.locator(".rq-duty")).toContainText("负责分派")
  await p.goto("/")
  for (const name of [/跟进已有询价/, /准备第一份报价/])
    await expect(panel.getByRole("link", { name })).toHaveAttribute("href", path)
  await local("inbox", { subject: "第二份询价 " + unique(), body: "空运进口 FRA-PVG" })
  await p.reload()
  const link = panel.getByRole("link", { name: /准备第一份报价/ })
  await expect(link).toHaveAttribute("href", "/rfqs")
  await link.click()
  await expect(p.locator("a.rq-row")).toHaveCount(2)
  for (const kind of ["shipments", "quotes"])
    expect((await currentRecord(p, "/" + kind, id)).results).toHaveLength(0)
})

test("Prepare the first shipment from a pre-alert or direct instruction without a dummy quote", async ({
  page: p,
  add,
}) => {
  const { local, panel, id } = await start(p, add)
  await expect(panel).toContainText("独立复核需另一名")
  const customer = "Skyglass Lightworks " + unique()
  const profile = await local("customers", { name: customer })
  await p.reload()
  await expect(panel).toContainText("1 / 3")
  await expect(panel.getByRole("link", { name: /查看客户档案/ })).toHaveAttribute(
    "href",
    "/customers/" + profile.id,
  )
  await button(panel, "已有运输委托").click()
  await panel.getByRole("combobox", { name: "业务方向", exact: true }).selectOption("cross_trade")
  await panel.getByRole("combobox", { name: "装载单元", exact: true }).selectOption("LCL")
  await button(panel, "填写运输委托").click()
  await expect(field(dialog(p), "direction")).toHaveValue("cross_trade")
  await expect(field(dialog(p), "equipment")).toHaveValue("LCL")
  await button(dialog(p), "取消").click()
  await button(panel, "进口预报").click()
  await panel.getByRole("combobox", { name: "运输方式", exact: true }).selectOption("air")
  await expect(panel.getByRole("combobox", { name: "装载单元", exact: true })).toHaveValue("LOOSE")
  await button(panel, "先建集运").click()
  await expect(field(dialog(p), "mode")).toHaveValue("air")
  await expect(field(dialog(p), "direction")).toHaveValue("import")
  await button(dialog(p), "取消").click()
  for (const kind of ["consols", "shipments", "quotes"])
    expect((await currentRecord(p, "/" + kind, id)).results).toHaveLength(0)
  await p.setViewportSize({ width: 360, height: 800 })
  await fit(p)
  await button(panel, "按预报建票").click()
  await expect(field(dialog(p), "mode")).toHaveValue("air")
  await expect(field(dialog(p), "direction")).toHaveValue("import")
  await expect(field(dialog(p), "equipment")).toHaveValue("LOOSE")
  await fit(p)
  await button(dialog(p), "客户").click()
  await dialog(p).locator(".picker input").fill(customer)
  await dialog(p).locator(".picker button").filter({ hasText: customer }).click()
  await fill(dialog(p), {
    origin: "DEFRA",
    destination: "CNPVG",
    goods: "电子配件",
    packages: "12",
    weight: "120",
  })
  await save(p, "保存")
  await expect(p.locator(".job-head")).toContainText("空运 · 进口")
  await expect(p.locator("h1 .badge")).toHaveText("待预报")
  await p.goto("/")
  await expect(p.locator(".metric").first().locator("strong")).toHaveText("1")
  await expect(panel).toHaveCount(0)
  await expect((await currentRecord(p, "/quotes", id)).results).toHaveLength(0)
})

test("Prepare accounting and operations in a new office with role-specific entry points", async ({
  page: p,
  add,
  browser,
}) => {
  const { local, panel } = await start(p, add)
  const accountant = await colleague(browser, local, "accountant")
  const ops = await colleague(browser, local, "ops")
  try {
    await accountant.goto("/")
    const books = accountant.locator(".first-job")
    await expect(books).toContainText("会计 · 准备接手业务")
    await expect(books).toContainText("团队另有财务复核岗位")
    await expect(books.getByRole("link", { name: /费用与账单/ })).toHaveAttribute("href", "/bills")
    await expect(books.getByRole("button")).toHaveCount(0)
    await books.getByRole("link", { name: /业务账与账期/ }).click()
    await expect(accountant).toHaveURL(/periods/)
    await ops.goto("/")
    const work = ops.locator(".first-job")
    await expect(work).toContainText("0 / 2")
    await expect(work).not.toContainText("报价")
    await expect(work).not.toContainText("财务")
    await button(work, "进口预报").click()
    await expect(button(work, "先建集运")).toBeVisible()
    await ops.locator(".lang").click()
    await ops.setViewportSize({ width: 360, height: 800 })
    await button(work, "Confirmed instructions").click()
    await expect(work.getByRole("combobox", { name: "Direction", exact: true })).toHaveValue("export")
    await fit(ops)
    await p.reload()
    await expect(panel).toContainText("团队另有财务复核岗位")
  } finally {
    await accountant.close()
    await ops.close()
  }
})
