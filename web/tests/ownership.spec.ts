// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { test, button, colleague, currentRecord, field, fit, link, unique } from "./support"
import type { Detail, List } from "../src/ownership/data"

async function shot(page: Page, file: string) {
  await fit(page)
  if (process.env.PORTFOLD_OWNERSHIP_SHOTS) {
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }))
    await page.screenshot({
      path: test.info().outputPath(file + ".png"),
      animations: "disabled",
      fullPage: true,
    })
  }
}
async function reason(p: Page, text: string) {
  await field(p, "reason").fill(text)
  await button(p, "核对变更").click()
  await expect(p.locator(".ow-confirm")).toBeVisible()
}
async function submit(p: Page, where: string) {
  const result = p.waitForResponse(
    (r) => r.url().endsWith("/api" + where + "/") && r.request().method() === "POST",
  )
  await button(p, "确认提交").click()
  const response = await result
  expect(response.status(), (await response.text()).slice(0, 150)).toBe(200)
  await expect(p.locator(".ow-form")).toHaveCount(0)
}

test("one named duty holder stays on an air enquiry through mobile acceptance and dwell review", async ({
  page: p,
  browser,
  add,
}) => {
  test.setTimeout(100000)
  const peer = await colleague(browser, add, "sales")
  try {
    const ref = unique()
    const mail = await add("inbox", {
      subject: "浦东至法兰克福 · 电子配件 " + ref,
      sender: "freight-" + ref + "@example.org",
      body: "请询空运出口 PVG 到 FRA，电子配件 180 kg，12 箱。",
    })
    const source = "/rfqs/" + mail.id,
      where = "/responsibilities/enquiry/" + mail.id
    const active = async (): Promise<Detail> => currentRecord(p, where)
    const detail = await active()
    expect(detail.item.capacity).toBe("dispatch")
    const handler = detail.candidates.find((x) => x.name === "Reviewer · sales")!
    await p.goto(source)
    await expect(p.locator(".rq-duty")).toContainText(detail.item.name)
    await expect(p.locator(".rq-duty")).toContainText("分派期限")
    await p.locator(".rq-duty a").click()
    await expect(p).toHaveURL(where)
    await button(p, "发起交接").click()
    await field(p, "recipient").selectOption(String(handler.id))
    await reason(p, "空运出口组核对截单和货量")
    expect((await active()).item.pending).toBeNull()
    await submit(p, where)
    await expect(p.locator(".ow-offers")).toContainText("待接手")
    expect((await active()).item.member).toBe(detail.item.member)
    await shot(p, "desktop-handover")
    await p.goto(source)
    await expect(button(p, "认领询价")).toHaveCount(0)
    await expect(p.locator(".rq-duty")).toContainText("待接手")
    await peer.setViewportSize({ width: 375, height: 812 })
    await peer.goto("/responsibilities?scope=incoming")
    await expect(peer.locator(".ow-row").filter({ hasText: mail.number })).toContainText(
      detail.item.name,
    )
    await shot(peer, "mobile-inbox")
    await peer
      .getByRole("link", { name: new RegExp(mail.number) })
      .first()
      .click()
    await expect(peer).toHaveURL(where)
    await button(peer, "确认接手").click()
    await reason(peer, "已接收资料，核对毛重")
    await shot(peer, "mobile-review")
    await submit(peer, where)
    await expect(peer.locator(".ow-profile")).toContainText(handler.name)
    await expect(peer.locator(".ow-offers")).toContainText("已接手")
    await button(peer, "登记等待").click()
    await reason(peer, "等待客户回复包装尺寸 | 1号箱")
    await submit(peer, where)
    await expect(peer.locator(".ow-profile").locator("..").locator(".ow-wait")).toContainText(
      "包装尺寸 | 1号箱",
    )
    await link(peer, "打开原业务").click()
    await expect(peer).toHaveURL(source)
    await expect(peer.locator(".rq-duty")).toContainText(handler.name)
    await fit(peer)
    await p.reload()
    await expect(p.locator(".rq-duty")).toContainText(handler.name)
    await link(p.locator(".rail"), "责任与时效").click()
    await p.getByLabel("查询责任").fill(mail.number)
    await button(p.locator(".ow"), "查询").click()
    await expect(p.locator(".ow-row").filter({ hasText: mail.number })).toContainText(
      "等待客户回复包装尺寸",
    )
    await shot(p, "desktop-queue")
    const entry = await active()
    expect(entry.history[0].end).toBe(entry.history[1].start)
    expect(entry.history[1].end).toBe(entry.history[2].start)
    expect(new Set(entry.history.map((r) => r.phase)).size).toBe(1)
    await link(p, "停留分析").click()
    await expect(p.locator(".ow-toolbar h2")).toHaveText("停留与超时")
    await expect(p.getByLabel("查询责任")).toHaveValue(mail.number)
    await expect(p.locator(".ow-sample")).toHaveCount(1)
    await expect(p.locator(".ow-sample")).toContainText(mail.number)
    await expect(p.locator(".ow-sample")).toContainText("换人 1")
    await expect(p.locator(".ow-group")).toContainText("暂无完整办结样本")
    const status = p.getByLabel("节点状态", { exact: true })
    for (const scope of ["handover_late", "dispatch_late", "complete"]) {
      await status.selectOption(scope)
      await expect(p.getByText("当前范围内没有节点样本")).toBeVisible()
    }
    await status.selectOption("")
    await expect(p.locator(".ow-sample")).toHaveCount(1)
    await p.locator(".ow-group").first().click()
    await expect(p).toHaveURL(/stage=/)
    await shot(p, "desktop-bottlenecks")
    await p.setViewportSize({ width: 320, height: 720 })
    await shot(p, "mobile-bottlenecks")
    await p.locator(".ow-ref").click()
    await expect(p.locator(".ow-marked")).toHaveCount(3)
    await fit(p)
    await link(p, "返回列表").click()
    await expect(p).toHaveURL(/stage=/)
    await button(p, "个人菜单").click()
    await button(p, "English").click()
    await expect(p.locator(".ow-group")).toContainText("Verify request")
    await shot(p, "mobile-english")
    await link(p, "Duty roster").click()
    await expect(p.locator(".ow-form")).toBeVisible()
    await fit(p)
    const follow: List = await currentRecord(peer, "/responsibilities?scope=waiting")
    expect(follow.results.map((r) => r.number)).toContain(mail.number)
  } finally {
    await peer.close()
  }
})
