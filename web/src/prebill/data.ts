// SPDX-FileCopyrightText: 2026 yangbobo2021
import type { Money, Recipient } from "../billruns/data"

export type Ref = { id: number; number: string }
export type Entry = Ref &
  Money & {
    item: string
    party: string
    days: number
    delivered: string
    delta?: number | null
    account?: number
    blocked?: string
    phase: string
    source?: { link: string; number: string } | null
    bill?: Ref & { edition: number; proposed: string; preparer: string; reviewer?: string }
    shipment: Ref & {
      reference?: string
      house?: string
      master?: string
      mode?: string
      direction?: string
      origin?: string
      destination?: string
    }
  }
export type Account = Recipient & {
  currency: string
  history: {
    count: number
    consolidated: number
    tendency: string
    timed: number
    median_days: number | null
    examples: (Ref & { jobs: number; posted: string; delay: number | null })[]
  }
}
export type Method = { key: string; recommended: boolean; groups: number[][] }
export type Analysis = {
  day: string
  items: Entry[]
  accounts: Account[]
  eligible: number
  blocked: number
  linked: number
  report: {
    digest: string
    selected: number
    amount: string
    sheet?: { number: string } | null
    segment?: string
  }
  totals: Money[]
  ready: Money[]
  actions: Method[]
  history: { minimum: number; cap: number; days: number }
}
export type Result = Ref & {
  prepared_by: string
  method: string
  originals: number
  posted: number
  deferred: number
  totals: { currency: string; original: string; posted: string; paid: string; balance: string }[]
  lines: {
    charge: number
    number: string
    bill: number
    document: string
    edition: number
    state: string
    currency: string
    posted: boolean
    day?: string
    original: string
    actual?: string
    paid?: string
    moved?: Ref
    replacement?: Ref
  }[]
}
