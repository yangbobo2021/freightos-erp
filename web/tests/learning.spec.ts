// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import { button, currentRecord, dialog, fit, open, save, test, unique } from "./support"

test("Use customer evidence, opt out on revision and remove an exceptional case from subsequent ranking", async ({
  page: p,
  add,
}) => {
  const org = await add("customers", { name: "北海订单 " + unique() })
  const lane = {
    mode: "air",
    direction: "export",
    origin: "CNPVG",
    destination: "NOOSL",
    category: "general",
    equipment: "LOOSE",
  }
  const rate = {
    ...lane,
    basis: "chargeable",
    increment: "0.5",
    currency: "USD",
    valid_from: day(),
    valid_until: day(14),
    sell: "4.0",
  }
  const low = await add("rates", { ...rate, carrier: "North Value", buy: "1.50", transit_days: 4 })
  await add("rates", { ...rate, carrier: "Northern Fast", buy: "2.5", transit_days: 2 })
  const prepare = async (strategy: string) => {
    const request = await add("inbox", {
      subject: "Freight order " + unique(),
      body: "Air export PVG to OSL",
    })
    await add(
      "inbox/" + request.id + "/review",
      {
        customer: org.id,
        fields: {
          ...lane,
          quantity: "1",
          packages: "10",
          weight: "130",
          volume: "0.80",
          goods: "Samples",
        },
      },
      1,
    )
    return add("briefs", { source: request.id, strategy })
  }
  const unknown = await prepare("reliability")
  await p.goto("/studio/" + unknown.id)
  await expect(p.locator(".risk-basis")).toContainText("暂按时效、采购成本排序")
  await expect(p.locator(".offer-option.picked")).toContainText("Northern Fast")
  await expect(p.locator(".offer-option.picked")).toContainText("风险未知")
  await p.locator(".performance summary").click()
  await expect(p.locator(".performance")).toContainText("还缺 5 班")
  await expect(p.locator(".performance")).not.toContainText("%")
  await p.setViewportSize({ width: 390, height: 844 })
  await fit(p)
  await p.setViewportSize({ width: 1280, height: 960 })
  const refs = []
  for (const transaction of [1, 2]) {
    const x = await prepare("cost")
    const path = "briefs/" + x.id
    const proposal = await currentRecord(p, "/" + path)
    expect(proposal.brief.offers[0].number).toBe(low.number)
    const done = await add(path + "/execute", { choice: proposal.brief.actions[0].key }, x.version)
    await add(
      path + "/feedback",
      { outcome: "useful", feedback: "Customer decision " + transaction },
      done.version,
    )
    refs.push(x)
  }
  const inferred = await prepare("")
  await p.goto("/studio/" + inferred.id)
  await expect(p.locator(".selection-logic")).toContainText("客户偏好")
  await expect(p.locator(".plan-learning")).toContainText("2/2")
  await p.locator(".plan-learning summary").click()
  await expect(p.locator(".plan-learning a")).toHaveCount(2)
  await expect(p.locator(".offer-option.picked")).toContainText("North Value")
  await open(p, "修订并重算")
  await dialog(p).getByLabel("参考客户历史").uncheck()
  await save(p)
  await expect(p.locator(".selection-logic")).toContainText("本次未参考客户历史")
  await expect(p.locator(".plan-learning")).toHaveCount(0)
  const third = await prepare("cost")
  const history = "briefs/" + third.id
  const offer = await currentRecord(p, "/" + history)
  const selected = await add(history + "/execute", { choice: offer.brief.actions[0].key }, third.version)
  await add(
    history + "/feedback",
    { outcome: "change", feedback: "One service did not meet the customer's needs." },
    selected.version,
  )
  const retry = await prepare("")
  await p.goto("/studio/" + retry.id)
  await p.locator(".plan-learning summary").click()
  await expect(p.locator(".plan-learning")).toContainText("偏好依据不足")
  await expect(p.locator(".plan-learning")).toContainText("2/3")
  await expect(p.locator(".plan-learning")).toContainText("支持票")
  await expect(p.locator(".plan-learning")).toContainText("反馈不支持 1")
  await expect(p.locator(".plan-learning a")).toHaveCount(2)
  await p.goto("/studio/" + refs[0].id)
  await open(p, "停止引用此案例", { reason: "This was a promotional price only." })
  await save(p)
  await expect(button(p, "恢复引用此案例")).toBeVisible()
  const current = await prepare("")
  await p.goto("/studio/" + current.id)
  await expect(p.locator(".plan-learning")).toContainText("偏好依据不足")
  await expect(p.locator(".selection-logic")).toContainText("默认策略")
  await expect(p.locator(".plan-learning")).toContainText("1/2")
  await p.setViewportSize({ width: 390, height: 844 })
  await p.locator(".plan-learning summary").click()
  await fit(p)
})
