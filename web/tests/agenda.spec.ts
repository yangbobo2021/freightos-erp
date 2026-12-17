// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { test, unique, button, colleague, fit, open, save } from "./support"
import { day } from "../src/labels"

test("prepare from a live enquiry, preserve a saved plan and never apply it just by viewing", async ({
  page: p,
  add,
}) => {
  const token = unique()
  const mail = await add("inbox", {
    subject: "New air request " + token,
    sender: "sample@example.org",
    body: "PVG to FRA. 5 cartons of books. Please quote air freight.",
  })
  await p.goto("/decisions?group=sales")
  await p.getByLabel("检索事项").fill(token)
  await expect(p.locator(".agenda-row")).toHaveCount(1)
  await expect(p.locator(".agenda-detail")).toContainText(mail.number)
  const detail = p.locator(".agenda-detail")
  await expect(detail.locator(".primary")).toHaveAttribute("href", "/rfqs/" + mail.id)
  await expect(detail.getByRole("link", { name: "核对原件" })).toHaveAttribute(
    "href",
    "/inbox/" + mail.id,
  )
  await detail.locator(".primary").click()
  await expect(p.locator(".rq-profile")).toContainText(mail.number)
  await expect(p.locator(".rq-profile")).toContainText("待分派")
  await expect(p.locator(".rq-duty")).toContainText("负责分派")
  await p.goBack()
  await expect(p.getByLabel("检索事项")).toHaveValue(token)
  await button(p.locator(".agenda-detail"), "生成方案").click()
  await expect(p.locator(".plan-state")).toHaveText("待确认")
  const plan = new URL(p.url()).pathname
  await p.goBack()
  await expect(p.getByLabel("检索事项")).toHaveValue(token)
  await expect(p.locator(".agenda-advice a")).toHaveAttribute("href", plan)
  await expect(button(p.locator(".agenda-detail"), "生成方案")).toHaveCount(0)
  await p.setViewportSize({ width: 375, height: 770 })
  await p.locator(".agenda-row").click()
  await expect(p.locator(".agenda-detail")).toContainText("查看已有方案")
  await fit(p)
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await expect(p.locator(".agenda-detail")).toContainText("Review saved plan")
  await fit(p)
  await p.locator(".agenda-advice a").click()
  await expect(p.locator(".plan-state")).toHaveText("In review")
})

test("route a review to a second finance user and remove it when posted", async ({
  page: p,
  browser,
  add,
}) => {
  const ref = "B-" + unique(),
    party = "Sky " + ref
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    customer: customer.id,
    origin: "CNPVG",
    destination: "DEFRA",
    mode: "air",
    equipment: "LOOSE",
    quantity: 5,
  })
  const cost = await add("charges", {
    shipment: job.id,
    party,
    direction: "AP",
    amount: "210.00",
    item: "Terminal",
    currency: "USD",
  })
  const b = await add("bills", {
    reference: ref,
    issue_on: day(),
    due_on: day(2),
    lines: [{ charge: cost.id, amount: "210.00", version: cost.version }],
    evidence: "Supplier source",
    submit: true,
  })
  const route = "/decisions?scope=review&group=money&q=" + ref
  await p.goto(route)
  await expect(p.locator(".agenda")).toContainText("没有符合条件的事项")
  const peer = await colleague(browser, add, "accountant")
  try {
    await peer.goto("/")
    await peer.locator('.agenda-summary a[href*="review"]').click()
    await peer.getByLabel("检索事项").fill(ref)
    await expect(peer.locator(".agenda-row")).toHaveCount(1)
    await expect(peer.locator(".agenda-detail")).toContainText(party)
    await expect(peer.locator(".agenda-go .primary")).toHaveAttribute("href", "/bills/" + b.id)
    await peer.locator(".agenda-go .primary").click()
    await open(peer, "复核并入账")
    await save(peer, "复核并入账")
    await peer.goto(route)
    await expect(peer.locator(".agenda")).toContainText("没有符合条件的事项")
  } finally {
    await peer.close()
  }
})
