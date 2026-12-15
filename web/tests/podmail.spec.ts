// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  button,
  link,
  dialog,
  save,
  fit,
  unique,
  currentRecord,
  colleague,
  type Add,
} from "./support"

const at = (h: number) => day(-2) + "T" + String(h).padStart(2, "0") + ":00:00+08:00"

async function prepare(p: Page, add: Add) {
  const code = unique()
  const lane = { mode: "air", direction: "import", origin: "CNCAN", destination: "SGSIN" }
  const customer = await add("customers", { name: "North Pier " + code })
  const master = await add("consols", {
    ...lane,
    carrier: "Relay " + code,
    vessel: "Express",
    voyage: "A32",
    mbl: "AW" + code,
    etd: day(-2),
    eta: day(-2),
  })
  const job = await add("shipments", {
    ...lane,
    consol: master.id,
    booking: "Air " + code,
    customer: customer.id,
    direct: true,
    goods: "Sportswear",
    packages: 7,
    weight: "45.2",
    quantity: 1,
    equipment: "LOOSE",
  })
  const url = "/shipments/" + job.id
  const proposal = (await add("work/carrier-orders/0/prepare", { shipment: job.id })) as unknown as {
    preview: { options: { title: string[]; values: object }[] }
  }
  const final = proposal.preview.options.find((o) => o.title[1] === "Final delivery")!
  const order = await add("work/carrier-orders/0/new", {
    ...final.values,
    carrier: "Airport Delivery " + code,
    service: "Distribution",
    collect: "Terminal",
    deliver: "Pier 7",
    contact: "Desk 1",
    ready_at: at(4),
    collect_by: at(9),
    due_at: at(15),
  })
  const act = async (path: string, cmd: string, extra: object) =>
    add(
      path.slice(1) + "/" + cmd,
      { ...extra, evidence: "Confirmed by desk" },
      (await currentRecord(p, path)).version,
    )
  await act(order.link, "send", { at: at(1), person: "Regional desk" })
  await act(order.link, "accept", { at: at(2), tracking: "P-" + code })
  for (const stage of ["booked", "departed", "arrived", "cleared"])
    await act(url, "advance", { stage, occurred_on: day(-2) })
  await act(order.link, "collect", { at: at(6), person: "Supervisor" })
  await add("charges", {
    shipment: job.id,
    party: "North Pier " + code,
    item: "Door delivery",
    currency: "USD",
    amount: "412.65",
    direction: "AR",
  })
  const ref = order.number
  expect(ref).toMatch(/^CT/)
  const message = (receipt: string, n: number, h: number, who: string) =>
    [
      "签收凭单号：" + receipt,
      "承运委托号：" + ref,
      "跟踪号：P-" + code,
      "实收件数：" + n + " 件",
      "签收人：" + who,
      "签收时间：" + at(h),
    ].join("\n")
  return { url, order, job, message }
}

async function review(p: Page, text: string) {
  await p.goto("/studio")
  await button(p, "导入来件").click()
  const d = dialog(p)
  await d.getByLabel("或粘贴来件原文").fill(text)
  await button(d, "读取并核对").click()
  await expect(d).toContainText("建议办理 · 承运签收回单")
  await d.getByRole("checkbox").check()
  await save(p, "登记并继续")
  await expect(p).toHaveURL(/carrier-notices\/\d+$/)
  await expect(p.locator(".pod-row").first()).toBeVisible()
  return new URL(p.url()).pathname
}

test("air delivery receipts preserve ordered preview and show the real unbilled amount", async ({
  page: p,
  add,
}) => {
  const { url, job, order, message } = await prepare(p, add)
  const original = message("DL-257", 5, 13, "李霞") + "\n---\n" + message("DL-166", 2, 9, "Heidi")
  const visit = await review(p, original)
  const records = p.locator(".pod-row")
  await expect(records).toHaveCount(2)
  await expect(records.first()).toContainText(job.number)
  await records.first().getByText("字段依据").click()
  await records
    .first()
    .locator(".pod-quotes")
    .getByRole("button", { name: /第 5 行/ })
    .click()
  await expect(p.locator("#notice-0-5")).toBeFocused()
  await expect(p.locator("#notice-0-5")).toContainText("签收人：李霞")
  await records.first().getByText("字段依据").click()
  await button(p, "选择可登记项").click()
  await p.getByLabel("核对依据").fill("对照盖章回执与派送单")
  await button(p, "预览签收影响").click()
  const effects = p.locator(".pod-impact")
  await expect(effects.first()).toContainText("DL-166")
  await expect(effects.first().locator(".pod-sums b")).toHaveText(["0", "+2", "2", "5"])
  await expect(effects.last().locator(".pod-sums b")).toHaveText(["2", "+5", "7", "0"])
  await expect(button(p, "确认登记签收")).toBeDisabled()
  expect((await currentRecord(p, url)).stage).toBe("cleared")
  await fit(p)
  await button(p, "返回修改").click()
  await expect(p.getByLabel("核对依据")).toHaveValue("对照盖章回执与派送单")
  await button(p, "预览签收影响").click()
  await p.getByRole("checkbox", { name: /已对照原件/ }).check()
  await button(p, "确认登记签收").click()
  await expect(p.locator(".pod-stored")).toHaveCount(2)
  expect((await currentRecord(p, url)).stage).toBe("delivered")
  await expect(link(p, "核对待开应收 · USD")).toHaveCount(1)
  await link(p, "核对待开应收 · USD").click()
  await expect(p).toHaveURL(/report=billflow/)
  await expect(p.locator("main")).toContainText("412.65")
  await expect(p.locator("main")).toContainText("回单签妥待开金额")
  await p.goto(order.link)
  const source = p.locator('a[href="' + visit + '"]')
  await expect(source).toHaveCount(2)
  await source.first().click()
  await expect(p.locator(".pod-stored")).toHaveCount(2)
  await p.reload()
  await expect(p.locator(".pod-stored .pod-heading b")).toHaveText(["DL-166", "DL-257"])
  await fit(p)
})

test("mobile dispatch corrects one signed receipt at a time without commercial links", async ({
  page: p,
  browser,
  add,
}) => {
  const { url, order, message } = await prepare(p, add)
  const desk = await colleague(browser, add, "dispatch")
  try {
    await desk.setViewportSize({ width: 375, height: 812 })
    const source = await review(
      desk,
      message("MO-1", 3, 10, "王明") + "\n---\n" + message("MO-2", 5, 11, "J. Lee"),
    )
    const row = desk.locator(".pod-row").first()
    await row.getByRole("checkbox").check()
    await row.getByText("更正签收资料").click()
    await row.getByLabel("实收件数").fill("2")
    await desk.getByLabel("核对依据").fill("派送回单原件")
    await expect(button(desk, "预览签收影响")).toBeDisabled()
    await row.getByLabel("更正依据").fill("承运人确认首批实收为两件")
    await fit(desk)
    await button(desk, "预览签收影响").click()
    await expect(desk.locator(".pod-change")).toContainText("3 → 2")
    await expect(desk.locator(".pod-review")).toContainText("将保留待核对状态")
    await fit(desk)
    await desk.getByRole("checkbox", { name: /已对照原件/ }).check()
    await button(desk, "确认登记签收").click()
    await expect(desk.locator(".pod-stored")).toHaveCount(1)
    expect((await currentRecord(p, order.link)).content.extra.received).toBe(2)
    expect((await currentRecord(p, url)).stage).toBe("cleared")
    await desk.goto(source)
    const final = desk.locator(".pod-row")
    await expect(final).toHaveCount(1)
    await expect(final).toContainText("MO-2")
    await final.getByRole("checkbox").check()
    await desk.getByLabel("核对依据").fill("余下五件签妥")
    await button(desk, "预览签收影响").click()
    await expect(desk.locator(".pod-review").first().locator(".pod-sums b")).toHaveText([
      "2",
      "+5",
      "7",
      "0",
    ])
    await desk.getByRole("checkbox", { name: /已对照原件/ }).check()
    await button(desk, "确认登记签收").click()
    await expect(desk.locator(".pod-stored")).toHaveCount(2)
    await expect(desk.locator('a[href*="report=billflow"]')).toHaveCount(0)
    await fit(desk)
    expect((await currentRecord(p, url)).stage).toBe("delivered")
    await link(desk, "承运履约").last().click()
    await expect(desk).toHaveURL(/\/performance\?report=carriage/)
    await expect(desk.locator("main")).toContainText("签收凭单数")
    await fit(desk)
  } finally {
    await desk.close()
  }
})
