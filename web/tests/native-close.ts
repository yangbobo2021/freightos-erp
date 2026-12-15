// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { readFile } from "node:fs/promises"
import { test, button, open, dialog, field, save, fit, link, fill } from "./support"
import { mail, fingerprint, type Seat, type Entry, type File, type Work } from "./forwarder"

type Move = { booking: number; house: number; incident: number }
type Bill = Entry & {
  balance: string
  amount: string
  direction: "AR" | "AP"
  lines: { charge: number; version: number }[]
}
type EvidenceRow = Entry & {
  kind: string
  signature?: string
  revision: number
  files: number
  detail: string
}
type Originals = { pod: Buffer; notice: number; invoice: Buffer; packet: number }
type Close = Awaited<ReturnType<typeof reconcile>>

async function deliver(f: File) {
  const { ops, at, job, url, air, pieces, tag, capture } = f
  const dispatch = await f.seat("dispatch")
  const proposal = await dispatch.write<{ preview: { options: { title: string[]; values: object }[] } }>(
    "/work/carrier-orders/0/prepare",
    { shipment: job.id },
  )
  const final = proposal.preview.options.find((o) => o.title[1] === "Final delivery")!
  const order = await dispatch.write<Work>("/work/carrier-orders/0/new", {
    ...final.values,
    carrier: "Last Mile GmbH",
    service: "Final transfer",
    collect: air ? "FRA Station" : "HAM Terminal",
    deliver: "Luce Dock 2",
    contact: "Jana Fink",
    ready_at: at(-1, 2),
    collect_by: at(-1, 8),
    due_at: at(-1, 13),
  })
  await dispatch.act(order, "send", {
    at: at(-1, 1),
    person: "Delivery desk",
    evidence: "Recorded dispatch copy",
  })
  await dispatch.act(order, "accept", {
    at: at(-1, 2),
    tracking: "LD-" + tag,
    evidence: "Carrier handover",
  })
  await dispatch.act(order, "collect", { at: at(-1, 5), person: "M. Koch", evidence: "Pickup note" })
  const proof = "POD-" + tag
  const receipt = [
    "签收凭单号：" + proof,
    "承运委托号：" + order.number,
    "跟踪号：LD-" + tag,
    "实收件数：" + pieces + " 件",
    "签收人：Jana Fink",
    "签收时间：" + at(-1, 9),
  ]
  const pod = mail(
    "Proof of delivery",
    "carrier@example.org",
    "See attached signed proof of delivery",
    "receipt.txt",
    Buffer.from(receipt.join("\n")),
  )
  const p = dispatch.page
  await p.goto("/studio")
  await button(p, "导入来件").click()
  const d = dialog(p)
  await d
    .getByLabel("来件文件")
    .setInputFiles({ name: "delivery.eml", mimeType: "message/rfc822", buffer: pod })
  await button(d, "读取并核对").click()
  await expect(d).toContainText("建议办理 · 承运签收回单")
  await d.getByRole("checkbox").check()
  await save(p, "登记并继续")
  await expect(p).toHaveURL(/carrier-notices\/\d+$/)
  const notice = Number(p.url().split("/").at(-1))
  await expect(p.locator(".pod-row")).toContainText(order.number)
  await p.locator(".pod-row").getByRole("checkbox").check()
  await p.getByLabel("核对依据").fill("对照签收原件、收货人及实收件数")
  await button(p, "预览签收影响").click()
  const impact = p.locator(".pod-impact")
  await expect(impact).toContainText(proof)
  await expect(impact.locator(".pod-sums b")).toHaveText(["0", "+" + pieces, String(pieces), "0"])
  await expect(button(p, "确认登记签收")).toBeDisabled()
  expect((await ops.read(url)).stage).not.toBe("delivered")
  await p.setViewportSize({ width: 390, height: 844 })
  await fit(p)
  await impact.scrollIntoViewIfNeeded()
  await capture(p, "pod-phone")
  await p.getByRole("checkbox", { name: /已对照原件/ }).check()
  await button(p, "确认登记签收").click()
  await expect(p.locator(".pod-stored")).toHaveCount(1)
  expect((await ops.read(url)).stage).toBe("delivered")
  return { notice, pod }
}

type SourceRow = { id: number; kind: string; direction: string; amount: string }
async function bills(f: File, finance: Seat) {
  const { job, url, day, currency, buy, sell, tag, capture } = f
  const source = await finance.read("/evidence" + url + "/chain?section=accounting")
  const charges = source.results.filter((r: SourceRow) => r.kind === "charges")
  expect(charges).toHaveLength(2)
  const ar = charges.find((r: SourceRow) => r.direction === "AR")
  const ap = charges.find((r: SourceRow) => r.direction === "AP")
  expect([ar.amount, ap.amount]).toEqual([sell, buy])
  const due = await finance.read("/charges/" + ap.id)
  const cost = (Number(buy) + 45).toFixed(2)
  const invoice = Buffer.from(
    [
      "供应商,发票号,开票日期,到期日,币种,总计,单票号,费用项,金额,税额",
      [due.party, "INV-" + tag, day(), day(), currency, cost, job.number, due.item, cost, 0].join(","),
      "",
    ].join("\n"),
  )
  const p = finance.page
  await p.goto("/charges")
  await link(p, "供应商对账").click()
  await open(p, "收录账单")
  await field(dialog(p), "file").setInputFiles({
    name: "supplier.csv",
    mimeType: "text/csv",
    buffer: invoice,
  })
  await save(p, "收录并读取")
  await expect(field(p, "vendor")).toHaveValue(due.party)
  const packet = Number(p.url().split("/").at(-1))
  await button(p, "匹配应付预估").click()
  await expect(p.locator(".ap-winner")).toHaveCount(1)
  await expect(p.locator(".ap-compare")).toContainText("45.00")
  await fill(p, {
    "reason-0": "到港装卸补差 45，供应商复核一致",
    evidence: "外部账单、委托和费用预估已核对",
  })
  await p.locator(".ap-compare").scrollIntoViewIfNeeded()
  await capture(p, "supplier")
  await button(p, "生成应付账单并送审").click()
  await expect(p.locator(".bill-tag")).toHaveText("待复核")
  await expect(button(p, "复核并入账")).toHaveCount(0)
  const payable: Bill = await finance.read(new URL(p.url()).pathname)
  const invoiceAR = await finance.confirm<Bill>("bills.create", {
    issue_on: day(),
    due_on: day(),
    lines: [{ charge: ar.id, version: ar.version, amount: sell }],
    reference: "AR-" + tag,
    evidence: "Signed quote and customer order",
    submit: true,
  })
  const checker = await f.seat("accountant")
  const c = checker.page
  for (const bill of [payable, invoiceAR]) {
    const price = bill.direction === "AR" ? sell : cost
    expect(bill.amount).toBe(price)
    await c.goto("/bills/" + bill.id)
    if (bill.direction === "AP") {
      await link(c, "核对供应商原件").click()
      await expect(c).toHaveURL(new RegExp("/payables/" + packet + "$"))
      await expect(c.locator(".ap-review").last()).toContainText("到港装卸补差")
      await c.locator(".ap-grid .card-header h2 a").first().click()
    }
    await open(c, "复核并入账")
    await save(c, "复核并入账")
    await expect(c.locator(".bill-tag")).toHaveText("已开立")
    await expect(c.locator(".bill-facts")).toContainText(currency + " " + price)
    expect((await checker.read("/bills/" + bill.id)).balance).toBe(price)
  }
  return { invoiceAR, payable, packet, invoice }
}

async function reconcile(f: File, finance: Seat, ar: Bill, ap: Bill) {
  const { manager, url, day, tag, sell, plan } = f
  const remit = async (b: Bill, prefix: string) => {
    const current: Bill = await finance.read("/bills/" + b.id)
    const [line] = current.lines
    const bank = await finance.confirm("remittances.create", {
      reference: prefix + "-" + tag,
      paid_on: day(),
      amount: current.balance,
      items: [{ charge: line.charge, version: line.version, amount: current.balance }],
    })
    expect((await finance.read("/bills/" + b.id)).balance).toBe("0.00")
    return bank
  }
  const first = await remit(ar, "FIRST"),
    supplier = await remit(ap, "SUPPLIER")
  const p = manager.page
  await p.goto("/remittances/" + first.id)
  const check = () => manager.read("/briefs/" + plan.id + "/results")
  expect((await check()).evidence.money.settled).toBe(true)
  await open(p, "冲销整笔流水", { reason: "Bank returned customer funds" })
  await save(p, "确认冲销")
  await expect(p.locator("tbody")).toContainText("Bank returned customer funds")
  expect((await check()).evidence.money.settled).toBe(false)
  expect((await finance.read("/bills/" + ar.id)).balance).toBe(sell)
  expect((await finance.read("/bills/" + ap.id)).balance).toBe("0.00")
  expect((await manager.read(url + "/closeout")).ready).toBe(false)
  const close = {
    stage: "closed",
    occurred_on: day(),
    evidence: "Signed receipt and final settlement verified",
  }
  await manager.write(url + "/advance", close, (await manager.read(url)).version, { status: 400 })
  const replacement = await remit(ar, "REPLACED")
  expect((await manager.read(url + "/closeout")).ready).toBe(true)
  await p.goto(url)
  await open(p, "结案", { occurred_on: day(), evidence: close.evidence })
  await save(p)
  await expect(p.locator("h1 .badge")).toHaveText("已结案")
  const source = await check()
  expect(source.evidence.job.id).toBe(f.job.id)
  expect(source.evidence.money.settled).toBe(true)
  await manager.write(
    "/briefs/" + plan.id + "/assess",
    {
      verdict: "partial",
      reason: "cost",
      comment: "已收回货款，目的站补差 45",
      digest: source.digest,
    },
    source.version,
  )
  return { first, supplier, replacement }
}

async function readBack(f: File, move: Move, bank: Close, raw: Originals) {
  const { job, air, url, manager, currency, day, capture, lane, plan } = f
  const expected = air ? "155.00" : "255.00"
  const p = manager.page
  await button(p, "业务结果").click()
  const result = p.getByRole("region", { name: "单票表现" })
  await expect(result.locator(".job-result-numbers dt").first()).toHaveText("实际业务毛利")
  await expect(result.locator(".job-result-numbers dd")).toHaveText([
    expected,
    air ? "25.83%" : "31.88%",
    "0.00",
    "0.00",
  ])
  const total = (await manager.read(url + "/outcome")).financial.currencies[currency]
  expect(total.open_count).toBe(0)
  expect(total.profit).toMatchObject({
    profit: expected,
    cost_delta: "45.00",
    billed_profit: expected,
    actual_profit: expected,
  })
  await result.locator(".job-result-numbers").evaluate((e) => e.scrollIntoView({ block: "center" }))
  await capture(p, "result")
  await link(result, "核对本票毛利报表").click()
  await expect(p.locator(".mt-records")).toContainText(job.number)
  await expect(p).toHaveURL(/metric=actual_profit/)
  await expect(p.locator(".mt-kpis")).toContainText("实际毛利待核票数")
  await expect(p.locator(".mt-kpis [aria-pressed=true]")).toContainText(expected)
  const report = await manager.read(
    "/performance?report=profit&currency=" + currency + "&from_on=" + day(-1) + "&through=" + day(),
  )
  expect(report.current.count).toBe(1)
  expect(report.current.measures.profit.value).toBe(expected)
  expect(report.current.measures.actual_profit.value).toBe(expected)
  expect(report.results[0].number).toBe(job.number)
  const audit = await manager.read("/performance?report=advice&from_on=" + day(-1) + "&through=" + day())
  expect(audit.current.measures.settled.value).toBe("100.00")
  expect(audit.results.map((x: Entry) => x.number)).toContain(plan.number)
  await p.goto(url + "?tab=results")
  await button(p, "核对本票毛利").click()
  await expect(dialog(p).locator(".answer .prose")).toContainText("实际业务毛利 " + expected)
  await button(dialog(p), "收起助手").click()
  await link(p, "回查本票凭据").click()
  const proof = p.getByRole("region", { name: "本票业务凭据" })
  await expect(proof).toBeVisible()
  const path = "/evidence" + url + "/chain"
  const index = await manager.read(path)
  const rows: EvidenceRow[] = [...index.results]
  for (let n = 2; rows.length < index.total; n++) {
    const page = await manager.read(path + "?page=" + n + "&stamp=" + index.stamp)
    expect(page.results.length).toBeGreaterThan(0)
    rows.push(...page.results)
  }
  const ids = (kind: string) => rows.filter((r) => r.kind === kind).map((v) => v.id)
  expect(rows.every((r) => r.revision)).toBeTruthy()
  expect(ids("shipments")).toEqual([job.id])
  expect(ids("inbox")).toEqual([f.mail])
  expect(ids("quotes")).toEqual([f.quote])
  expect(ids(lane.mode + "-bookings")).toEqual([move.booking])
  expect(ids(air ? "air-incidents" : "sea-claims")).toEqual([move.incident])
  expect(ids(air ? "air-houses" : "ocean-bills")).toContain(move.house)
  if (f.inbound) expect(ids(lane.mode + "-advice")).toHaveLength(1)
  expect(ids("payments")).toHaveLength(3)
  expect(ids("assessments")).toHaveLength(1)
  expect(ids("remittances").sort()).toEqual(
    [bank.first.id, bank.supplier.id, bank.replacement.id].sort(),
  )
  await proof.getByRole("button", { name: /仅含原件/ }).click()
  const check = async (kind: string, id: number, bytes: Buffer) => {
    const cell = proof.locator('[data-identity="' + kind + "." + id + '"]')
    await cell.click()
    const file = proof.locator(".jp-pane .pf-file").filter({ hasText: fingerprint(bytes) })
    await expect(file).toContainText(fingerprint(bytes))
    const next = p.waitForEvent("download")
    await button(file, "核验并下载").click()
    expect(await readFile(await (await next).path())).toEqual(bytes)
    await expect(file).toContainText("原件指纹核验通过")
    await expect(proof.locator(".jp-pane .pf-trail")).toContainText("校验通过")
  }
  await check("inbox", f.mail, f.original)
  await check("documents", f.doc, f.list)
  await check("carrier-notices", raw.notice, raw.pod)
  await check("payables", raw.packet, raw.invoice)
  await button(proof, "查看原件").click()
  await expect(proof.locator(".pf-file-text")).toContainText(job.number)
  await proof.evaluate((e) => e.scrollIntoView({ block: "start" }))
  await fit(p)
  await capture(p, "evidence")
  await proof.getByRole("button", { name: /仅含原件/ }).click()
  await proof.getByRole("button", { name: /收付与核销/ }).click()
  const reversed = proof
    .locator(".jp-options button")
    .filter({ hasText: "Bank returned customer funds" })
  await expect(reversed).toContainText("已冲销")
  await reversed.click()
  await expect(proof.locator(".pf-trail")).toContainText("Bank returned customer funds")
  await capture(p, "reversed")
}

export async function settle(f: File, movement: Move) {
  const delivery =
    await test.step("Dispatch, original proof of delivery and explicit signature check", () =>
      deliver(f))
  const finance = await f.seat("finance")
  const batch =
    await test.step("Supplier variance, supplier original, AR and AP with separate approval", () =>
      bills(f, finance))
  const bank =
    await test.step("Settle, reverse AR, block closing, collect again, close and assess", () =>
      reconcile(f, finance, batch.invoiceAR, batch.payable))
  await test.step("Job profit, analytics, assistant and original bytes all agree", () =>
    readBack(f, movement, bank, { ...batch, ...delivery }))
}
