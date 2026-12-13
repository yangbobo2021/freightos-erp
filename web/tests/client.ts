// SPDX-FileCopyrightText: 2026 yangbobo2021

import { type Browser, expect } from "@playwright/test"
import { day } from "../src/labels"
import { type Add, unique } from "./support"

export async function portal(
  browser: Browser,
  add: Add,
  customer: number,
  permissions: string[],
  jobs?: number[],
) {
  const username = "cargo." + unique().toLowerCase() + "@example.org"
  const invitation = await add("client-access", {
    action: "invite",
    contact: "Vida",
    scope: jobs ? "selected" : "account",
    customer,
    permissions,
    jobs: jobs || [],
    until: day(30),
    username,
    evidence: "Verified file",
  })
  const guest = await browser.newPage()
  try {
    const profile = await (await guest.request.get("/api/session/")).json()
    const response = await guest.request.post("/api/session/", {
      headers: { "X-CSRFToken": profile.csrf },
      data: {
        action: "client_join",
        name: "Vida",
        token: invitation.token,
        username,
        password: "Portal-Test-" + unique() + "!",
      },
    })
    expect(response.ok()).toBeTruthy()
    await add(
      "client-access/" + invitation.id,
      { action: "activate", evidence: "Verified contact" },
      invitation.version + 1,
    )
    await guest.goto("/client/")
    return guest
  } catch (error) {
    await guest.close()
    throw error
  }
}

export async function house(add: Add, identity = unique()) {
  const customer = await add("customers", {
    name: "Sea State " + identity,
    email: "operations@example.org",
  })
  const lane = { origin: "CNSHA", destination: "DEHAM", direction: "export" }
  const master = await add("consols", {
    ...lane,
    carrier: "Sail",
    vessel: "Orchid",
    voyage: identity,
    mbl: "PRIVATE" + identity,
    etd: day(3),
    eta: day(21),
  })
  const job = await add("shipments", {
    ...lane,
    customer: customer.id,
    consol: master.id,
    hbl: "H" + identity,
    booking: "Internal" + identity,
    goods: "Ceramics",
    packages: 120,
    weight: "220",
    volume: "4",
    equipment: "LCL",
    quantity: 1,
    reference: "Ref-" + identity,
    notes: "Hidden notes",
  })
  const booked = await add(
    "shipments/" + job.id + "/advance",
    { stage: "booked", occurred_on: day(), evidence: "Internal proof" },
    job.version,
  )
  return { customer, job, booked, master, identity }
}
