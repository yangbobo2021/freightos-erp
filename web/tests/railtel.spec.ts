// SPDX-FileCopyrightText: 2026 yangbobo2021
import { expect } from "@playwright/test"
import { existsSync } from "node:fs"
import { test, save, open, field, currentRecord, fit, dialog, colleague, peerAccess } from "./support"
import { railway, schedule, verification, handoff, afterHours } from "./rail"

test("verify a European partner report before posting an actual movement", async ({
  page: p,
  browser,
  add,
}) => {
  test.skip(
    !existsSync("../.local/rail-tel/4.0.0/taf_cat_complete.xsd"),
    "Install the pinned ERA catalogue",
  )
  const lead = await colleague(browser, add, "manager")
  try {
    const approve = await peerAccess(lead)
    const setup = await railway(add, approve)
    const train = await schedule(add, setup, { start: -82 })
    const wagon = await setup.wagon("WT")
    const queue = async (key: string, value: object) =>
      add(train.link.slice(1) + "/" + key, value, (await currentRecord(p, train.link)).version)
    await queue("assign", { rows: [{ wagon: wagon.id, position: 1 }], ...verification })
    const profile = await add("work/rail-channels/0/new", {
      train: train.id,
      partner: setup.carrier.id,
      local: "EZ01",
      remote: "EZ02",
      agreement: "Contract " + setup.id,
      service: "RU102",
      instance: 1,
      remote_name: "TE-R",
      locations: [
        { station: setup.start.id, primary: 701 },
        { station: setup.end.id, primary: 702 },
      ],
      ...verification,
    })
    await approve(
      profile.link.slice(1) + "/review",
      { decision: "accept", ...verification },
      profile.version,
    )
    await queue("activate", handoff(-82, "Origin"))
    await queue("couple", handoff(-81.9, "Attach", { wagons: 1 }))
    await queue("depart", handoff(-81, "Depart", { wagons: 1 }))
    const xml = `<TrainRunningInformationMessage xmlns="http://www.era.europa.eu/schemes/TAFTSI/4.0">
    <MessageHeader><MessageReference><MessageType>4005</MessageType><MessageTypeVersion>4.0.0</MessageTypeVersion>
    <MessageIdentifier>MI${setup.id}</MessageIdentifier><MessageDateTime>${afterHours(-75)}</MessageDateTime></MessageReference>
    <Sender>EZ02</Sender><Recipient>EZ01</Recipient></MessageHeader>
    <MessageStatus>1</MessageStatus>
    <OperationalTrainNumberIdentifier><OperationalTrainNumber>RU102</OperationalTrainNumber></OperationalTrainNumberIdentifier>
    <TrainLocationReport><Location><CountryCodeISO>DE</CountryCodeISO><LocationPrimaryCode>00702</LocationPrimaryCode></Location>
    <LocationDateTime>${afterHours(-76)}</LocationDateTime><TrainLocationStatus>01</TrainLocationStatus>
    </TrainLocationReport></TrainRunningInformationMessage>`
    await p.goto(profile.link)
    await open(p, "接收伙伴 XML", { received: afterHours(-70).slice(0, 16), ...verification })
    await dialog(p).getByLabel("接收时间 · 时区").selectOption("+00:00")
    await field(dialog(p), "original").setInputFiles({
      name: "report.xml",
      mimeType: "application/xml",
      buffer: Buffer.from(xml),
    })
    await expect(dialog(p).getByText(/已读取/)).toBeVisible()
    await save(p)
    await expect(p.getByRole("table", { name: "通报内容" })).toContainText("终到")
    await lead.goto(p.url())
    await open(lead, "核对铁路报文", verification)
    await field(dialog(lead), "decision").selectOption("accept")
    await save(lead)
    await lead.setViewportSize({ width: 390, height: 850 })
    await open(lead, "按报文登记到发", { wagons: "1", ...verification })
    await save(lead)
    await expect(lead.locator("h1 .badge")).toHaveText("已入实绩")
    await fit(lead)
    await lead.goto(train.link)
    await expect(lead.locator("h1 .badge")).toHaveText("在站")
  } finally {
    await lead.close()
  }
})
