// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  link,
  open,
  save,
  field,
  dialog,
  fit,
  unique,
  colleague,
  peerAccess,
  currentRecord,
} from "./support"

test("Office holds, private archive, two-screen conflict, digest and auditor policy", async ({
  page: p,
  add,
  browser,
}) => {
  const key = unique(),
    name = "海澜国际 " + key
  const office = await add(
    "offices",
    {
      action: "company",
      name,
      code: "FY" + key,
      country: "CN",
      time_zone: "Asia/Shanghai",
      base_currency: "CNY",
    },
    (await currentRecord(p, "/offices")).current.version,
  )
  const local = await peerAccess(p, office.id)
  const customer = await local("customers", { name: "凌光照明 " + key })
  const job = await local("shipments", {
    customer: customer.id,
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "20GP",
    quantity: 1,
  })
  const file = "装箱凭据-" + key
  const doc = await local("documents", {
    shipment: job.id,
    kind: "packing",
    filename: file,
    text: "Packing list " + key + "\n12 CTNS / 135 KG\nShipment " + job.number,
  })
  const mobile = await colleague(browser, local, "admin")
  const review = await colleague(browser, local, "auditor")
  try {
    await p.goto("/")
    await p.locator(".workspace-button").click()
    await button(p.locator(".popover"), name).click()
    await expect(p.locator(".workspace-button")).toHaveText(name)
    await p.goto("/settings")
    await link(p, "原件留存").click()
    await expect(p.locator(".vault-stats")).toContainText("禁止处置")
    await open(p, "调整留存策略", {
      archive_days: "4",
      retention_days: "2",
      reason: "跨部门核对的单证留存计划",
    })
    const d = dialog(p)
    await field(d, "confirmed").check()
    await button(d, "确认更新").click()
    await expect(d.getByRole("alert")).toContainText("归档日期须早于")
    await field(d, "archive_days").fill("0")
    await field(d, "retention_days").fill("730")
    await save(p, "确认更新")
    await expect(p.locator(".vault-stats")).toContainText("730 天")
    await p.getByLabel("文件名", { exact: true }).fill("unused-file-name")
    await button(p, "查找原件").click()
    await expect(p.locator(".vault-list")).toContainText("未找到留存副本")
    await p.getByLabel("文件名", { exact: true }).fill(key)
    await button(p, "查找原件").click()
    const row = p.locator(".vault-list button").filter({ hasText: file })
    await expect(row).toContainText("已到归档日")
    await row.click()
    await expect(p.locator(".vault-pane")).toContainText("收取原件")
    await button(p, "查看原件").click()
    await expect(p.locator(".pf-file-text")).toContainText(job.number)
    await expect(p.locator(".pf-digest")).toContainText("核验通过")
    await mobile.setViewportSize({ width: 360, height: 800 })
    await mobile.goto(p.url())
    await expect(mobile.locator(".vault-pane")).toContainText(file)
    await open(mobile, "归档副本", { reason: "另一端打开旧版" })
    await open(p, "冻结处置", { reason: "提单放行核查中，保留签章记录" })
    await save(p)
    await expect(p.locator(".vault-events")).toContainText("提单放行核查中")
    await button(dialog(mobile), "确认").click()
    await expect(dialog(mobile).getByRole("alert")).toContainText("记录已更新")
    await button(dialog(mobile), "取消").click()
    await mobile.reload()
    await expect(mobile.locator(".vault-pane")).toContainText("已冻结")
    await open(mobile, "归档副本", { reason: "冻结期间归档至已核验存储" })
    await save(mobile)
    await expect(mobile.locator(".vault-events")).toContainText("已归档")
    await expect(button(mobile, "安排处置")).toHaveCount(0)
    await fit(mobile)
    await button(mobile, "查看原件").click()
    await expect(mobile.locator(".pf-file-text")).toContainText(key)
    await mobile.locator(".vault-pane").evaluate((e) => e.scrollIntoView({ block: "start" }))
    if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
      await mobile.screenshot({
        path: "../.local/companion-retention-phone.png",
        animations: "disabled",
      })
    await button(mobile, "返回清单").click()
    await mobile.getByLabel("留存状态").selectOption("held")
    await expect(mobile.locator(".vault-list")).toContainText(file)
    await p.reload()
    await expect(p.locator(".vault-events")).toContainText("冻结期间归档")
    await expect(p.locator(".vault-pane")).toContainText("已归档")
    await fit(p)
    if (process.env.PORTFOLD_ACCEPTANCE_IMAGES === "1")
      await p.screenshot({ path: "../.local/companion-retention.png", animations: "disabled" })
    await open(p, "解除冻结", { reason: "放行依据核对完成" })
    await field(dialog(p), "confirmed").check()
    await save(p)
    await expect(p.locator(".vault-events")).toContainText("放行依据核对完成")
    await expect(p.locator(".vault-events li")).toHaveCount(4)
    await expect(button(p, "安排处置")).toHaveCount(0)
    const href = p.url()
    await p.goto("/shipments/" + job.id + "?tab=proof&pick=documents." + doc.id)
    await link(p, "核对留存记录").click()
    await expect(p).toHaveURL(href)
    await expect(p.locator(".vault-events")).toContainText("放行依据核对完成")
    await review.goto("/settings")
    await link(review, "原件留存").click()
    await expect(review.locator(".vault-stats")).toContainText("730 天")
    await expect(button(review, "调整留存策略")).toHaveCount(0)
    await expect(review.locator(".vault-grid")).toHaveCount(0)
    await expect(review.locator("main")).not.toContainText(file)
  } finally {
    await Promise.all([mobile.close(), review.close()])
  }
})
