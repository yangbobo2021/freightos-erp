// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  open,
  dialog,
  fill,
  field,
  button,
  save,
  fit,
  unique,
  link,
  currentRecord,
} from "./support"

test("compare aliases and reverse a duplicate decision without losing either account", async ({
  page: p,
  add,
}) => {
  const alias = "沿岸贸易" + unique()
  const existing = await add("customers", {
    name: "Wharf Imports " + unique(),
    aliases: [alias],
    country: "GB",
  })
  await p.goto("/customers")
  await open(p, "新建客户", { name: alias, local_name: "青云", segments: "钢材客户；英国" })
  await field(dialog(p), "country").selectOption("GB")
  await fill(dialog(p), { phone: "020 7946 0018" })
  await expect(dialog(p)).toContainText("+442079460018")
  await expect(dialog(p).locator(".registry-compare")).toContainText(existing.number)
  await dialog(p).getByRole("checkbox", { name: "发货人", exact: true }).check()
  await save(p, "保存")
  await expect(p.locator(".registry-facts")).toContainText("钢材客户")
  await expect(p.locator(".registry-facts")).toContainText("发货人")
  const record = new URL(p.url()).pathname
  await open(p, "核对单位", { evidence: "核对本地档案及委托书" })
  await field(dialog(p), "decision").selectOption("duplicate")
  await expect(dialog(p)).toContainText(existing.number)
  await save(p, "记录结论")
  await expect(p.getByText("已确认为重复资料", { exact: false })).toBeVisible()
  expect((await currentRecord(p, record)).duplicate_of).toEqual(existing.id)
  await p.locator("summary").filter({ hasText: "单位核对记录" }).click()
  await open(p, "撤回结论", { evidence: "新委托确认主体不同" })
  await save(p, "确认撤回")
  await expect(button(p, "核对单位")).toBeVisible()
  await open(p, "核对单位", { evidence: "核对新委托" })
  await field(dialog(p), "decision").selectOption("distinct")
  await save(p, "记录结论")
  await expect(button(p, "核对单位")).toHaveCount(0)
  expect((await currentRecord(p, record)).active).toBe(true)
  expect((await currentRecord(p, "/customers/" + existing.id)).active).toBe(true)
  await p.setViewportSize({ width: 390, height: 820 })
  await fit(p)
})

test("reuse a customer site and saved cargo on a shipment from the directory", async ({
  page: p,
  add,
}) => {
  const tag = unique()
  const customer = await add("customers", { name: "Mooring " + tag })
  await p.goto("/customers/" + customer.id)
  await open(p, "新增网点", {
    label: "London " + tag,
    place: "GBLON",
    city: "London",
    address: "Warehouse B",
  })
  await dialog(p).getByRole("checkbox", { name: "账单", exact: true }).check()
  await field(dialog(p), "country").selectOption("GB")
  await field(dialog(p), "time_zone").selectOption("Europe/London")
  await save(p, "保存")
  await expect(p.locator(".registry-item")).toContainText("Warehouse B")
  await open(p, "新增常用货品", {
    sku: "LX-" + tag,
    goods: "Light " + tag,
    package_type: "CTN",
    hs_code: "9405",
    length_cm: "50",
    height_cm: "60",
    width_cm: "10",
  })
  await field(dialog(p), "country").selectOption("GB")
  await save(p, "保存")
  await expect(p.locator(".registry-item").filter({ hasText: tag }).last()).toContainText("LX-" + tag)
  await open(p, "新增单票", { origin: "GBLON", destination: "CNSHA", quantity: "1", reference: tag })
  for (const [title, term] of [
    ["选择客户网点", "London " + tag],
    ["选常用货品", "Light " + tag],
  ]) {
    await button(dialog(p), title).click()
    const search = dialog(p).getByRole("combobox", { name: title })
    await search.fill(tag)
    const target = dialog(p).getByRole("option").filter({ hasText: term })
    await expect(target).toBeVisible()
    if (title === "选择客户网点") await target.click()
    else {
      await search.fill(tag + "-missing")
      await search.press("Enter")
      await expect(dialog(p)).toContainText("没有符合条件的有效资料")
      await search.fill(term)
      await expect(target).toHaveAttribute("aria-selected", "true")
      await search.press("Enter")
    }
  }
  await expect(field(dialog(p), "goods")).toHaveValue("Light " + tag)
  await save(p, "保存")
  const job = (await currentRecord(p, "/shipments")).results.find(
    (j: { reference: string }) => j.reference === tag,
  )
  expect(job.directory.customer.site.label).toEqual("London " + tag)
  expect(job.directory.goods.customer_id).toEqual(customer.id)
  await p.goto("/shipments/" + job.id)
  await p.locator(".directory-sources summary").first().click()
  await expect(p.locator(".directory-sources").first()).toContainText("Warehouse B")
  await p.setViewportSize({ width: 390, height: 820 })
  await fit(p)
  await p.goto("/customers")
  await link(p, "网点与货品").click()
  const sites = p.getByPlaceholder("单位、地点、网点或联系人")
  await sites.fill("London " + tag)
  await expect(p.locator(".registry-item").first()).toContainText("London " + tag)
  await link(p, "常用货品").click()
  const commodities = p.getByPlaceholder("货号、品名、客户或归类参考")
  await expect(commodities).toHaveValue("")
  await commodities.fill(tag)
  await expect(p).toHaveURL(new RegExp("/directory/products\\?q=" + tag + "$"))
  await expect(p.locator(".registry-item").first()).toContainText("LX-" + tag)
  await fit(p)
})
