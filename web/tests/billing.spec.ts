// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import {
  test,
  button,
  link,
  field,
  dialog,
  fill,
  open,
  save,
  fit,
  unique,
  colleague,
  printedPage,
  peerAccess,
  currentRecord,
  type Add,
} from "./support"
import { day } from "../src/labels"

async function sample(add: Add, party: string) {
  const customer = await add("customers", { name: party, terms_days: 20, address: "Harbour Road 10" })
  const charges = []
  for (const [reference, amount] of [
    ["H1", "153.20"],
    ["H2", "329.81"],
  ]) {
    const job = await add("shipments", {
      origin: "CNSHA",
      destination: "NLRTM",
      hbl: party + "-" + reference,
      customer: customer.id,
      equipment: "20GP",
      quantity: 1,
    })
    charges.push(
      await add("charges", {
        shipment: job.id,
        party,
        amount,
        item: "Delivery " + reference,
        currency: "EUR",
        direction: "AR",
      }),
    )
  }
  return charges
}

test("group shipments and review a bilingual bill before posting", async ({ page: p, add, browser }) => {
  const token = unique(),
    party = "Korn " + token
  const fees = await sample(add, party)
  await p.goto("/charges/" + fees[0].id)
  await link(p, "合并制单").click()
  await p.locator(".bill-candidate").filter({ hasText: party }).click()
  await expect(field(p, "due_on")).toHaveValue(day(20))
  await expect(field(p, "address")).toHaveValue("Harbour Road 10")
  await button(p, "添加同组费用").click()
  await dialog(p)
    .getByLabel(/Delivery H2/)
    .check()
  await button(dialog(p), "加入账单 · 1").click()
  await fill(p, {
    "gross-1": "333.90",
    "tax-1": "33.90",
    reference: "AR-" + token,
    memo: "Terms agreed",
    evidence: "INTERNAL-01",
  })
  await fill(p, { "reason-1": "INTERNAL surcharge approval" })
  await expect(p.locator(".bill-recap")).toContainText("EUR 487.10")
  await p.setViewportSize({ width: 375, height: 830 })
  await fit(p)
  await p.getByLabel("保存后送交他人复核").check()
  await button(p, "保存并送审").click()
  await expect(p.locator(".bill-tag")).toHaveText("待复核")
  await expect(button(p, "复核并入账")).toHaveCount(0)
  const url = p.url()
  await fit(p)
  const manager = await colleague(browser, add, "accountant")
  try {
    await manager.goto("/bills?view=pending")
    await manager
      .locator("tbody tr")
      .filter({ hasText: party })
      .getByText(party, { exact: true })
      .click()
    await open(manager, "退回修改", { reason: "Missing POD" })
    await save(manager, "退回修改")
    await p.reload()
    await expect(p.getByRole("alert")).toContainText("Missing POD")
    await link(p, "修订账单").click()
    await fill(p, { evidence: "INTERNAL POD 2" })
    await p.getByLabel("保存后送交他人复核").check()
    await button(p, "保存并送审").click()
    await expect(p.locator(".bill-tag")).toHaveText("待复核")
    await manager.goto(url)
    await open(manager, "复核并入账")
    await save(manager, "复核并入账")
    await expect(manager.locator(".bill-tag")).toHaveText("已开立")
    await expect(manager.locator(".bill-facts")).toContainText("EUR 487.10")
    await manager.emulateMedia({ media: "print" })
    const body = await manager.locator("body").innerText()
    for (const word of [
      "Freight bill",
      party,
      "Terms agreed",
      "Delivery H1",
      "Delivery H2",
      "33.90",
      "EUR 487.10",
      "Harbour Road 10",
    ])
      expect(body).toContain(word)
    for (const word of ["INTERNAL", "329.81", "Missing POD", "毛利", "毛利率", "gross profit"])
      expect(body).not.toContain(word)
    await manager.emulateMedia({ media: "screen" })
    const printLanguage = manager.getByLabel("打印语言")
    await expect(printLanguage).toHaveValue("dual")
    await printLanguage.selectOption("en")
    await expect(manager.locator("html")).toHaveAttribute("lang", "zh-CN")
    const cover = manager.locator(".bill-paper")
    await expect(cover).not.toContainText("收款方")
    const copy = await printedPage(manager)
    for (const v of ["Freight bill", "AR-" + token, "EUR 487.10", "reconciliation", "Terms agreed"])
      expect(copy).toContain(v)
    expect(copy).not.toMatch(/INTERNAL|Missing POD|329\.81|DRAFT|REVERSED|gross profit|毛利/i)
    await printLanguage.selectOption("zh")
    await expect(cover).toContainText("此单据仅供运费结算与核对")
    await expect(cover).not.toContainText("Freight bill")
    await manager.getByLabel("账单版本").selectOption("1")
    await expect(manager.locator(".bill-tag")).toHaveText("已退回")
    await expect(manager.locator(".bill-page")).toContainText("INTERNAL-01")
    await printLanguage.selectOption("en")
    const earlier = await printedPage(manager)
    expect(earlier).toContain("DRAFT")
    expect(earlier).not.toContain("INTERNAL-01")
    await manager.getByLabel("账单版本").selectOption("2")
    await link(manager, "对账与核销").click()
    await expect(manager.locator(".statement")).toContainText("487.10")
    await p.goto("/charges/" + fees[0].id)
    await p.locator('a[href^="/bills/"]').first().click()
    await expect(p).toHaveURL(url)
    await expect(p.locator(".bill-tag")).toHaveText("已开立")
    await fit(p)
  } finally {
    await manager.close()
  }
})

test("resolve a dispute, credit one line and reverse a payment across bills", async ({
  page: p,
  add,
  browser,
}) => {
  const who = "Lighthouse " + unique()
  const fees = await sample(add, who)
  const manager = await colleague(browser, add, "accountant")
  try {
    const post = await peerAccess(manager)
    const bills = []
    for (const [i, fee] of fees.entries()) {
      const bill = await add("bills", {
        issue_on: day(),
        due_on: day(i + 1),
        lines: [{ charge: fee.id, version: fee.version, amount: i ? "329.81" : "153.20" }],
        submit: true,
      })
      await post("bills/" + bill.id + "/approve", {}, bill.version)
      bills.push(bill)
    }
    const url = "/bills/" + bills[0].id
    await p.goto(url)
    await open(p, "登记交接", { evidence: "Signed delivery" })
    await save(p, "确认记录")
    await expect(p.locator(".bill-event")).toContainText("Signed delivery")
    await open(p, "登记异议", { evidence: "Claim A", reason: "Duplicate surcharge" })
    await save(p, "确认记录")
    await expect(p.locator(".bill-tag")).toHaveText("有异议")
    await expect(button(p, "按账单核销")).toHaveCount(0)
    await open(p, "申请更正", {
      "credit-1": "3.20",
      reference: "CR-" + unique(),
      evidence: "Private note",
      reason: "Duplicate surcharge",
    })
    await save(p, "提交更正")
    await expect(p.locator(".bill-tag")).toHaveText("更正待审")
    await manager.goto(url)
    await open(manager, "批准更正", { reason: "Agreed credit" })
    await save(manager, "批准更正")
    await expect(manager.locator(".bill-tag")).toHaveText("有异议")
    await link(manager, "查看更正单").click()
    await expect(button(manager, "打印更正单")).toBeVisible()
    await manager.getByLabel("打印语言").selectOption("en")
    await expect(manager.locator(".credit-paper")).toContainText("Freight credit note")
    await expect(manager.locator(".credit-paper")).not.toContainText("原账单冲减")
    const credit = await printedPage(manager)
    expect(credit).toContain("EUR 3.20")
    expect(credit).not.toMatch(/Private note|Agreed credit/)
    await manager.emulateMedia({ media: "print" })
    await expect(manager.locator(".credit-paper")).toContainText("EUR 3.20")
    await expect(manager.locator("body")).not.toContainText("Private note")
    await manager.emulateMedia({ media: "screen" })
    await p.reload()
    await open(p, "解决异议", { evidence: "Signed confirmation", reason: "Credit accepted" })
    await save(p, "确认记录")
    await expect(p.locator(".bill-tag")).toHaveText("已开立")
    await p.goto("/bills?party=" + encodeURIComponent(who))
    for (const b of bills) await p.getByLabel("核销 " + b.number).check()
    await open(p, "按账单核销 · 2", { amount: "200.00", reference: "REF" + unique() })
    await button(dialog(p), "核对分配").click()
    await expect(dialog(p).locator(".aggregate")).toContainText("279.81")
    await save(p, "确认核销")
    await expect(p).toHaveURL(/\/remittances\/\d+$/)
    await expect(p.locator("tbody")).toContainText("150.00")
    await expect(p.locator("tbody")).toContainText("50.00")
    await open(p, "冲销整笔流水", { reason: "Reversal-33" })
    await save(p, "确认冲销")
    await expect(p.locator("tbody")).toContainText("Reversal-33")
    await p.goto(url)
    await expect(p.locator(".bill-facts")).toContainText("EUR 150.00")
    await p.setViewportSize({ width: 375, height: 760 })
    await fit(p)
  } finally {
    await manager.close()
  }
})

test("Explain competing bill drafts in English without losing the selected euro charges", async ({
  page: p,
  add,
}) => {
  const party = "海港 " + unique()
  const [fee] = await sample(add, party)
  await p.goto("/charges/" + fee.id)
  await link(p, "合并制单").click()
  await p.locator(".bill-candidate").filter({ hasText: party }).click()
  await expect(field(p, "gross-0")).toHaveValue(/153\.20/)
  await p.locator(".lang").click()
  await expect(button(p, "Save draft")).toBeVisible()
  await expect(p.locator(".bill-recap")).toContainText("EUR 153.20")
  await add("bills", {
    issue_on: day(),
    due_on: day(7),
    lines: [{ charge: fee.id, version: fee.version, amount: "153.20" }],
  })
  await button(p, "Save draft").click()
  await expect(p.locator(".bill-commit").getByRole("alert")).toContainText(
    /linked statement|charge changed|bill|review/i,
  )
  await expect(p.locator(".bill-commit").getByRole("alert")).not.toContainText(/[一-龟]/)
  await expect(field(p, "gross-0")).toHaveValue(/153\.20/)
  await expect(p.locator(".bill-recap")).toContainText("EUR 153.20")
  await fit(p)
})

test("Reconcile the selection across bill searches when a colleague collects on a hidden bill", async ({
  page: p,
  add,
  browser,
}) => {
  const who = "Beacon Imports " + unique()
  const charges = await sample(add, who)
  const peer = await colleague(browser, add, "finance")
  try {
    const post = await peerAccess(peer)
    const bills = []
    for (const [i, row] of charges.entries()) {
      const bill = await add("bills", {
        issue_on: day(),
        due_on: day(5 + i),
        lines: [{ charge: row.id, version: row.version, amount: i ? "329.81" : "153.20" }],
        submit: true,
      })
      await post("bills/" + bill.id + "/approve", {}, bill.version)
      bills.push(bill)
    }
    await p.setViewportSize({ width: 360, height: 796 })
    await p.goto("/bills?party=" + encodeURIComponent(who))
    const input = p.getByLabel("查找账单")
    const cart = p.getByRole("region", { name: "已选账单" })
    const rows = p.locator(".bill-list")
    for (const b of bills) {
      await input.fill(b.number)
      await expect(rows.locator("tbody tr")).toHaveCount(1)
      await p.getByLabel("核销 " + b.number).check()
    }
    await expect(cart).toContainText("EUR 483.01")
    await expect(rows).not.toContainText(bills[0].number)
    await cart.getByRole("button", { name: /已选 2 张/ }).click()
    await expect(cart.getByRole("listitem")).toHaveCount(2)
    await expect(cart).toContainText(bills[0].number)
    const firstFee = "charges/" + charges[0].id
    async function collect(amount: string) {
      const c = await currentRecord(peer, "/" + firstFee)
      await post(firstFee + "/pay", { amount, reference: "Bank-" + unique(), paid_on: day() }, c.version)
    }
    await collect("25.00")
    await button(cart, "复查余额").click()
    await expect(cart.getByRole("alert")).toContainText("账单已变化")
    await expect(button(cart, "按账单核销 · 2")).toBeDisabled()
    await expect(cart).toContainText("EUR 128.20")
    await button(cart, "采用最新余额").click()
    await expect(cart).toContainText("EUR 458.01")
    await open(p, "按账单核销 · 2", { amount: "158.20", reference: "Batch-" + unique() })
    await button(dialog(p), "核对分配").click()
    await expect(dialog(p).locator(".aggregate")).toContainText("299.81")
    const checkWidths = async () => {
      await fit(p)
      expect(
        await p
          .locator(
            ".bill-list, .bill-allocations, .bill-selection, .bill-cart, .bill-list td, .bill-allocations td",
          )
          .evaluateAll((nodes) => nodes.every((n) => n.scrollWidth <= n.clientWidth + 1)),
      ).toBe(true)
    }
    for (const width of [640, 375, 320]) {
      await p.setViewportSize({ width, height: 785 })
      await checkWidths()
    }
    await collect("128.20")
    await button(dialog(p), "确认核销").click()
    await expect(dialog(p).getByRole("alert")).toContainText("账单已变化")
    await button(dialog(p), "取消").click()
    await expect(cart.getByRole("alert")).toContainText("账单已变化")
    await expect(button(cart, "采用最新余额")).toHaveCount(0)
    await button(cart, "移除 " + bills[0].number).click()
    await expect(cart).toContainText("EUR 329.81")
    await expect(button(cart, "按账单核销 · 1")).toBeEnabled()
    await button(cart, "清空选择").click()
    await expect(cart).toHaveCount(0)
    await p.setViewportSize({ width: 1180, height: 784 })
    await p.locator(".lang").click()
    await p.setViewportSize({ width: 320, height: 784 })
    await expect(rows).toContainText("EUR 329.81")
    await checkWidths()
  } finally {
    await peer.close()
  }
})

test("Recheck an AR profit change if a supplier cost arrives during review", async ({
  page: p,
  add,
  browser,
}) => {
  const party = "Alpine " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    origin: "CNSHA",
    destination: "NLRTM",
    equipment: "20GP",
    quantity: 1,
    customer: customer.id,
  })
  const fee = await add("charges", {
    shipment: job.id,
    direction: "AR",
    currency: "EUR",
    amount: "108",
    party,
    item: "Delivery",
  })
  const bill = await add("bills", {
    issue_on: day(),
    due_on: day(10),
    lines: [{ charge: fee.id, version: fee.version, amount: "108", tax: "8" }],
    submit: true,
  })
  const peer = await colleague(browser, add, "finance")
  const issues: string[] = []
  peer.on("response", (r) => {
    if (r.request().method() === "GET" && r.status() === 409) issues.push(r.url())
  })
  try {
    await peer.setViewportSize({ width: 375, height: 800 })
    await peer.goto("/bills/" + bill.id)
    await open(peer, "复核并入账")
    await expect(dialog(peer).locator(".ip-vote")).toContainText("100.00")
    await add("charges", {
      shipment: job.id,
      direction: "AP",
      currency: "EUR",
      amount: "103",
      party: "Shuttle",
      item: "Final mile",
    })
    await button(dialog(peer), "复核并入账").click()
    await expect(dialog(peer).getByRole("alert")).toContainText("毛利测算依据有变化")
    expect((await currentRecord(p, "/bills/" + bill.id)).state).toBe("review")
    await button(dialog(peer), "取消").click()
    await button(peer, "重新核算毛利").click()
    await expect(peer.locator(".ip-main")).toContainText("-3.00")
    await expect(peer.locator(".ip-list > summary")).toContainText("1 票转负")
    await open(peer, "复核并入账")
    await expect(dialog(peer).locator(".ip-vote")).toContainText("-3.00")
    await fit(peer)
    await save(peer, "复核并入账")
    await expect(peer.locator(".bill-tag")).toHaveText("已开立")
    await expect(peer.locator(".ip-main")).toContainText("-3.00")
    expect(issues).toEqual([])
  } finally {
    await peer.close()
  }
})
