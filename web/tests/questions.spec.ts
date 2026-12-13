// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect, type Page } from "@playwright/test"
import { day } from "../src/labels"
import {
  test as base,
  button,
  dialog,
  link,
  unique,
  fit,
  colleague,
  peerAccess,
  currentRecord,
  type Add,
} from "./support"

// Keep the normal per-person assistant quota independent for each conversation.
const test = base.extend<{ analyst: Page }>({
  analyst: async ({ browser, add }, use) => {
    const p = await colleague(browser, add, "manager")
    const errors: string[] = []
    p.on("pageerror", (e) => errors.push(e.message))
    p.on("response", (r) => {
      if (r.status() === 429 || r.status() >= 500) errors.push(r.url() + " " + r.status())
    })
    try {
      await use(p)
      expect(errors).toEqual([])
    } finally {
      await p.close()
    }
  },
})

async function typeQuery(p: Page, query: string, en = false) {
  const box = dialog(p).getByLabel(en ? "Business question" : "业务问题")
  await box.fill(query)
  await box.press("Enter")
}

async function office(add: Add) {
  const party = "Alpine Sea " + unique()
  const customer = await add("customers", { name: party })
  const job = await add("shipments", {
    origin: "CNPVG",
    destination: "ATVIE",
    mode: "air",
    equipment: "LOOSE",
    quantity: 1,
    customer: customer.id,
  })
  const sea = await add("shipments", {
    origin: "CNSHA",
    destination: "BEANR",
    mode: "ocean",
    equipment: "20GP",
    quantity: 1,
    customer: customer.id,
  })
  return { party, job, sea }
}

test("Question to report keeps corrected filters and the exact live source rows", async ({
  analyst: p,
  add,
}) => {
  const { job, party, sea } = await office(add)
  await p.goto("/shipments")
  await button(p, "打开助手").click()
  const chat = dialog(p)
  const messages = chat.locator(".answer-basis")
  await typeQuery(p, "本月客户“" + party + "”的票量按运输方式")
  await expect(messages).toHaveCount(1)
  await expect(messages.last()).toContainText("空运")
  await expect(messages.last()).toContainText("海运")
  await button(chat, "按客户").click()
  await expect(messages).toHaveCount(2)
  await expect(messages.last()).toContainText(party)
  await typeQuery(p, "只看空运")
  await expect(messages).toHaveCount(3)
  await expect(chat.locator(".answer .prose").last()).toContainText("空运")
  await typeQuery(p, "排除空运")
  await expect(chat).toContainText("排除或阈值")
  await expect(messages).toHaveCount(3)
  await button(chat, "查看来源").click()
  await expect(messages).toHaveCount(4)
  await expect(messages.last().locator("details a")).toBeVisible()
  await expect(messages.last()).toContainText(job.number)
  await expect(messages.last()).not.toContainText(sea.number)
  const key = await messages.last().locator("code").innerText()
  await link(messages.last(), "打开报表").click()
  await expect(chat).toHaveCount(0)
  await expect(p).toHaveURL(/analytics\?.*f_mode=air/)
  await expect(p.locator("main")).toContainText(key)
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(link(p, job.number)).toBeVisible()
})

test("Ask for a job share, read the full bill and start a separate plan on a phone", async ({
  analyst: p,
  add,
  browser,
}) => {
  const peer = await colleague(browser, add, "accountant")
  try {
    const { job, party, sea } = await office(add)
    const lines = []
    for (const shipment of [job, sea]) {
      const c = await add("charges", {
        shipment: shipment.id,
        party,
        item: "Handling",
        amount: "76.25",
        currency: "USD",
        direction: "AR",
      })
      lines.push({ charge: c.id, version: c.version, amount: "76.25" })
    }
    const b = await add("bills", {
      issue_on: day(-5),
      due_on: day(-1),
      reference: "INV-" + unique(),
      lines,
      submit: true,
    })
    await (
      await peerAccess(peer)
    )("bills/" + b.id + "/approve", {}, b.version)
    await p.setViewportSize({ width: 375, height: 812 })
    await p.goto("/shipments/" + job.id)
    await button(p, "分析此票").click()
    const chat = dialog(p)
    const messages = chat.locator(".answer-basis")
    await button(chat, "查看全部收付").click()
    await expect(chat).toContainText("逾期 76.25")
    await expect(chat).not.toContainText("152.50")
    await button(chat, "追问 " + b.number).click()
    await expect(chat).toContainText("未结 USD 152.50")
    await button(chat, "关联哪几票？").click()
    await expect(messages).toHaveCount(3)
    await expect(messages.last()).toContainText(sea.number)
    expect(
      await chat.evaluate((node) =>
        Array.from(node.querySelectorAll(".context-line, .chatlog, .chat-footer")).every(
          (n) => n.scrollWidth <= n.clientWidth + 1,
        ),
      ),
    ).toBeTruthy()
    await fit(p)
    await button(messages.last(), "研判账单").click()
    await expect(p).toHaveURL(/studio\/\d+$/)
    await expect(chat).toHaveCount(0)
    await expect(p.locator(".ledger-sums").filter({ hasText: "实开" })).toContainText("152.50")
    expect((await currentRecord(p, "/bills/" + b.id)).state).toBe("issued")
  } finally {
    await peer.close()
  }
})

test("English reader can inspect a scoped result and clear it for the next question", async ({
  analyst: p,
  add,
}) => {
  const { job, party } = await office(add)
  await p.goto("/shipments")
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await button(p, "Assistant").click()
  const chat = dialog(p)
  await typeQuery(p, 'Shipment volume by mode for customer "' + party + '"', true)
  await expect(chat).toContainText("Air")
  await button(chat, "Show sources").click()
  await expect(chat.locator("details[open]")).toContainText(job.number)
  await button(chat, "Clear context").click()
  await expect(button(chat, "Show sources")).toHaveCount(0)
  await expect(button(chat, "Clear context")).toHaveCount(0)
  await button(chat, "Shipment volume this month by mode").click()
  await expect(chat.locator(".answer-basis")).toHaveCount(3)
  const path = await link(chat.locator(".answer-basis").last(), "Open report").getAttribute("href")
  expect(path).not.toContain("f_customer=")
  await fit(p)
})
test("Ask from a filtered report and detect a posting made after the chart was opened", async ({
  analyst: p,
  add,
}) => {
  const { job, party } = await office(add)
  await p.goto("/analytics?q=" + encodeURIComponent(party) + "&group=mode&f_mode=air&metric=jobs")
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await button(p, "追问报表").click()
  const chat = dialog(p)
  await expect(chat).toContainText("沿用报表总计")
  const other = await add("customers", { name: "New arrival " + unique() })
  const customer = (await currentRecord(p, "/shipments/" + job.id)).customer
  const common = { mode: "air", origin: "CNPVG", destination: "ATVIE", equipment: "LOOSE", quantity: 1 }
  const match = await add("shipments", { ...common, customer })
  const unrelated = await add("shipments", { ...common, customer: other.id })
  await button(chat, "哪些变化最大？").click()
  await expect(chat).toContainText("来源已变化")
  await expect(chat).toContainText("较上期 +2")
  await expect(chat).toContainText(party)
  await expect(chat).toContainText("增加合计 +2")
  await expect(chat).not.toContainText(unrelated.number)
  await button(chat, "查看来源").click()
  const rows = chat.locator("details[open] a")
  await expect(rows).toHaveCount(2)
  await expect(chat.locator("details[open]")).toContainText(match.number)
  await expect(chat.locator("details[open]")).toContainText(job.number)
  await link(chat.locator(".answer-basis").last(), "打开报表").click()
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(2)
  await expect(link(p, match.number)).toBeVisible()
  await expect(link(p, unrelated.number)).toHaveCount(0)
  await p.setViewportSize({ width: 375, height: 768 })
  await fit(p)
  await button(p, "追问报表").click()
  await button(chat, "查看来源").click()
  await expect(chat.locator("details[open] a")).toHaveCount(2)
  await fit(p)
})

test("Track freight by client reference, choose the right house, check release and open the source", async ({
  analyst: p,
  add,
}) => {
  const ref = 'PO "EAST" ' + unique()
  const customer = await add("customers", { name: "Waverley " + unique() })
  const jobs = []
  for (const hbl of ["KA-" + unique(), "KB-" + unique()]) {
    jobs.push(
      await add("shipments", {
        customer: customer.id,
        mode: "air",
        direction: "import",
        origin: "ATVIE",
        destination: "CNPVG",
        equipment: "LOOSE",
        quantity: 1,
        packages: 12,
        weight: "89.45",
        reference: ref,
        hbl,
      }),
    )
  }
  await p.goto("/shipments")
  await button(p, "打开助手").click()
  const chat = dialog(p)
  const last = chat.locator(".answer-basis").last()
  await p.setViewportSize({ width: 360, height: 760 })
  await button(chat, "按编号查件").click()
  await expect(chat).toContainText("查件仅在本机构进行")
  await chat.getByLabel("编号类型").selectOption("customer")
  const key = chat.getByLabel("运输编号")
  await key.fill(ref)
  await expect(button(chat, "查件")).toBeEnabled()
  await key.press("Enter")
  await expect(last).toContainText(jobs[0].number)
  await expect(last).toContainText(jobs[1].number)
  await button(chat, "追问 第 2 票").click()
  await expect(last).toContainText(jobs[0].number + " · 运输查询")
  await expect(last).not.toContainText(jobs[1].number)
  await expect(chat.locator(".answer .prose").last()).toContainText("待预报")
  await button(chat, "核实放行和交接").click()
  await expect(last).toContainText("目的地放行节点")
  await expect(last).toContainText("不能代替提货授权")
  await button(chat, "草拟客户进度邮件").click()
  await expect(last).toContainText("未发送")
  await expect(chat.locator(".answer .prose").last()).not.toContainText(ref)
  await button(chat, "运输进度").click()
  await expect(last).toContainText("单据与节点")
  await last.locator("summary").click()
  await expect(last.locator("details")).toContainText(ref)
  expect(
    await chat.evaluate((el) =>
      Array.from(el.querySelectorAll(".context-line,.chatlog,.chat-footer,.answer-basis")).every(
        (n) => n.scrollWidth <= n.clientWidth + 1,
      ),
    ),
  ).toBe(true)
  await fit(p)
  await button(chat, "查看本票收付").click()
  await expect(last).toContainText("仅含本票分摊")
  await link(last, "打开原记录").click()
  await expect(p).toHaveURL(new RegExp("/shipments/" + jobs[0].id + "\\?tab=charges"))
  await expect(chat).toHaveCount(0)
})

test("English tracking keeps typed identifiers local and resets before analytics", async ({
  analyst: p,
  add,
}) => {
  const { job } = await office(add)
  await p.goto("/shipments")
  await button(p, "个人菜单").click()
  await button(p, "English").click()
  await button(p, "Assistant").click()
  const chat = dialog(p)
  await button(chat, "Track by reference").click()
  await chat.getByLabel("Freight reference").fill(job.number)
  await button(chat, "Track").click()
  await expect(chat.locator(".answer-basis")).toContainText(job.number + " · Shipment tracking")
  await button(chat, "Which exceptions and tasks?").click()
  await expect(chat.locator(".answer-basis").last()).toContainText("Suggested check")
  await button(chat, "Clear context").click()
  await button(chat, "Shipment volume this month by mode").click()
  await expect(chat.locator(".answer-basis").last().locator("code")).toBeVisible()
})

test("Reconcile this week's air receipt against an earlier invoice and the reversed allocation", async ({
  analyst: p,
  add,
}) => {
  const { job, party } = await office(add)
  const fee = await add("charges", {
    shipment: job.id,
    party,
    item: "Air carriage",
    currency: "USD",
    amount: "650",
    direction: "AR",
  })
  const billed = await add(
    "charges/" + fee.id + "/invoice",
    { invoice: "SA-" + unique(), issue_on: day(-14), due_on: day(-3) },
    fee.version,
  )
  const reference = "WIRE-" + unique()
  const payment = await add("remittances", {
    reference,
    paid_on: day(-1),
    amount: "210.15",
    items: [{ charge: fee.id, version: billed.version, amount: "210.15" }],
  })
  await p.setViewportSize({ width: 360, height: 780 })
  await p.goto("/shipments")
  await button(p, "打开助手").click()
  const chat = dialog(p),
    message = chat.locator(".answer-basis").last(),
    answer = chat.locator(".answer .prose").last()
  await typeQuery(p, "近7天客户“" + party + "”的空运应收已核销多少美元？")
  await expect(answer).toContainText("凭证生效日")
  await expect(answer).toContainText("USD 210.15")
  await button(chat, "查看来源").click()
  await expect(message.locator("details[open] a")).toContainText(reference)
  await expect(message.locator("details[open] a")).toHaveAttribute("href", "/remittances/" + payment.id)
  await expect(message.locator("details[open]")).toContainText(job.number)
  await fit(p)
  await add("remittances/" + payment.id + "/reverse", { reason: "Rejected receipt" }, payment.version)
  await typeQuery(p, "重新核对")
  await expect(answer).toContainText("来源已变化")
  await expect(answer).toContainText("USD 0.00")
  await button(chat, "查看来源").click()
  await expect(message.locator("details[open] a")).toHaveCount(2)
  await expect(message.locator("details[open]")).toContainText("USD -210.15")
  await link(message, "打开报表").click()
  await expect(p).toHaveURL(/report=postings/)
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(2)
  await expect(p.locator(".mt-kpis")).toContainText("应收净核销")
  await fit(p)
  await button(p, "追问报表").click()
  await typeQuery(p, "今天的应收余额")
  await expect(answer).toContainText("应收账龄")
  await expect(answer).toContainText("USD 650.00")
  await expect(answer).toContainText(party)
  await fit(p)
})

test("Clarify country at the point of use then remove one filter without losing the client", async ({
  analyst: p,
  add,
}) => {
  const { party, job, sea } = await office(add)
  await p.goto("/shipments")
  await button(p, "打开助手").click()
  const chat = dialog(p),
    messages = chat.locator(".answer-basis")
  const base = "本月客户“" + party + "”的空运票量"
  await typeQuery(p, base)
  await expect(messages).toHaveCount(1)
  await typeQuery(p, "按国家分组")
  await expect(messages.last()).toContainText("选择国家口径")
  await expect(messages.last().locator("li")).toHaveCount(0)
  await button(chat, "按目的国").click()
  await expect(messages).toHaveCount(3)
  await expect(messages.last().locator(":scope > ul li b")).toHaveText(["AT"])
  await typeQuery(p, "去掉运输方式限制，查看明细")
  await expect(messages).toHaveCount(4)
  await expect(messages.last().locator("details[open] a")).toHaveCount(2)
  await expect(messages.last()).toContainText(job.number)
  await expect(messages.last()).toContainText(sea.number)
  const href = await link(messages.last(), "打开报表").getAttribute("href")
  expect(href).toContain("group=to_country")
  expect(href).toContain("f_customer=")
  expect(href).not.toContain("f_mode=")
  await p.setViewportSize({ width: 320, height: 740 })
  await fit(p)
  await typeQuery(p, "我想知道今天的天气")
  await expect(chat.getByText(/未能核实这个范围/)).toBeVisible()
  await expect(messages).toHaveCount(4)
})
