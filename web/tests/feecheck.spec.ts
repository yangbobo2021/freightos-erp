// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { day } from "../src/labels"
import {
  test,
  button,
  dialog,
  field,
  fit,
  open,
  save,
  colleague,
  currentRecord,
  peerAccess,
  unique,
} from "./support"
import { signedDelivery } from "./signed"

test("Resolve absent service fees on a delivered air job with a second reviewer and a linked payable", async ({
  page: p,
  add,
  browser,
}) => {
  const { client, first, second, job, party } = await signedDelivery(add)
  const source = await add("shipments", {
    origin: "CNPVG",
    destination: "DEFRA",
    mode: "air",
    direction: "export",
    customer: client.id,
    quantity: 1,
    equipment: "LOOSE",
  })
  for (const fee of [first, second])
    await add("charges/" + fee.id + "/void", { reason: "First order waived" }, fee.version)
  const billable = await add("charges", {
    shipment: source.id,
    party: "Handling " + unique(),
    item: "Joint cartage",
    currency: "EUR",
    direction: "AP",
    amount: "112.80",
  })
  const ap = await add("bills", {
    reference: "AP-" + unique(),
    issue_on: day(-1),
    due_on: day(30),
    submit: true,
    evidence: "Carrier confirmation",
    lines: [{ charge: billable.id, version: billable.version, amount: "112.80" }],
  })
  const peer = await colleague(browser, add, "accountant")
  const session = await (await p.request.get("/api/session/")).json()
  const ws = session.workspaces.find((x: { name: string }) => x.name === "澜桥物流验收")
  const url = "/shipments/" + job.id
  try {
    const post = await peerAccess(peer)
    await post("bills/" + ap.id + "/approve", {}, ap.version)
    await p.goto(url)
    await expect(p.locator(".fee-advice")).toContainText("当前仅提醒")
    await p.goto("/settings")
    await open(p, "调整结案核对", { reason: "Review charges before closing" })
    await field(dialog(p), "policy").selectOption("both")
    await save(p)
    await expect(p.getByText("结案须核对应收和应付", { exact: true })).toBeVisible()
    await p.goto(url)
    await expect(p.locator(".job-checks")).toContainText("计费依据")
    await p.locator(".job-checks a").filter({ hasText: "计费依据" }).click()
    const panel = p.locator(".fee-review")
    await expect(panel).toContainText("未录费用")
    await button(panel.getByRole("region", { name: "应收", exact: true }), "说明未录费用").click()
    await dialog(p).getByRole("combobox").selectOption("waived")
    await field(dialog(p), "reason").fill("First service waived")
    await field(dialog(p), "evidence").fill("Promotion agreement 0604")
    await save(p, "提交复核")
    await button(panel.getByRole("region", { name: "应付", exact: true }), "说明未录费用").click()
    await dialog(p).getByRole("combobox").selectOption("combined")
    await dialog(p).getByRole("searchbox").fill(source.number)
    await dialog(p).getByRole("button").filter({ hasText: source.number }).click()
    await field(dialog(p), "reason").fill("Shared cartage for this order")
    await field(dialog(p), "evidence").fill("Carrier original")
    await save(p, "提交复核")
    await expect(panel).toContainText("EUR 112.80")
    await expect(button(panel, "通过依据")).toHaveCount(0)
    await peer.goto("/decisions?group=money&scope=review")
    await peer.getByLabel("检索事项").fill(party)
    await expect(peer.locator(".agenda-row")).toHaveCount(2)
    await peer.locator(".agenda-detail .primary").click()
    await expect(peer.locator(".fee-review")).toContainText("Promotion agreement")
    await peer.setViewportSize({ width: 377, height: 820 })
    for (const side of ["应收", "应付"]) {
      const row = peer.locator(".fee-review").getByRole("region", { name: side, exact: true })
      await button(row, "通过依据").click()
      await field(dialog(peer), "reason").fill("Verified " + side)
      await fit(peer)
      await save(peer, "通过依据")
      await expect(row).toContainText("已通过")
    }
    await fit(peer)
    await p.goto(url)
    await expect(p.locator(".job-checks")).toContainText("可提交结案")
    await p.goto(url + "?tab=charges")
    await p.setViewportSize({ width: 390, height: 814 })
    await p.getByRole("button", { name: /依据记录/ }).click()
    await expect(dialog(p)).toContainText("Verified 应付")
    await fit(p)
    const current = await currentRecord(p, "/fee-checks/" + job.id)
    expect(current.missing).toEqual([])
    expect(current.sides.AR.count).toBe(0)
    expect(current.sides.AP.count).toBe(0)
  } finally {
    await peer.context().close()
    const space = (await (await p.request.get("/api/session/")).json()).workspaces.find(
      (x: { id: number }) => x.id === ws.id,
    )
    if (space.fee_policy !== ws.fee_policy)
      await add(
        "team",
        { action: "fee_policy", policy: ws.fee_policy, reason: "Restore office setting" },
        space.version,
      )
  }
})

test("Count one delivered file across charges, ask about missing AP and follow the record", async ({
  page: p,
  add,
}) => {
  const { client, job } = await signedDelivery(add)
  await p.goto("/analytics?report=feecheck&f_customer=" + client.id)
  await expect(p.locator(".mt-records tbody tr")).toHaveCount(1)
  await expect(p.locator(".mt-kpis")).toContainText("签收缺应付票数")
  await expect(p.locator(".mt-rank")).toContainText("仅应付待核")
  await button(p, "追问报表").click()
  const input = dialog(p).getByLabel("业务问题")
  await input.fill("最近30天签收缺应付票数按客户")
  await input.press("Enter")
  await expect(dialog(p).locator(".answer-basis")).toContainText("未录费用")
  await expect(dialog(p).locator(".answer-basis")).toContainText(job.number)
  await button(dialog(p), "关闭").click()
  await button(p.locator(".mt-records"), "核对").click()
  await expect(dialog(p)).toContainText("仅有预估")
  await dialog(p).getByRole("link", { name: "打开原始单据" }).click()
  await expect(p.locator(".fee-review")).toContainText("未录费用")
  await p.locator(".lang").click()
  await expect(p.locator(".fee-review")).toContainText("Estimated only")
  await p.setViewportSize({ width: 372, height: 820 })
  await p.locator(".fee-clues summary").click()
  await fit(p)
  await button(p.locator(".fee-clues"), "Ask assistant").click()
  await expect(dialog(p).locator(".answer-basis")).toContainText("No charge recorded")
  await expect(dialog(p).locator(".answer-basis")).toContainText("Estimated only")
  await fit(p)
})
