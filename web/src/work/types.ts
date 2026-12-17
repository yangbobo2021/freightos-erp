// SPDX-FileCopyrightText: 2026 yangbobo2021
export type Phrase = [string, string]
export type Heading = { slug: string; title: Phrase; module: string; noun: Phrase; subtitle: Phrase }
export type Module = { key: string; title: Phrase; boards: Heading[] }

export type Simple = string | number | boolean | null
export type Value = Simple | Values[]
export type Values = { [k: string]: Value }
export type Field = {
  name: string
  label: Phrase
  kind: string
  required: boolean
  default: Value
  options?: [string, Phrase][]
  fields?: Field[]
  min?: string | number
  max?: string | number
  hint?: Phrase
  maxLength?: number
  places?: number
  scanner?: boolean
  template?: Phrase[]
  station?: string
  readonly?: boolean
}
export type Command = {
  initial?: Values
  code: string
  title: Phrase
  preview: boolean
  style: string
  help: Phrase
}
export type Contract = Command & { version?: number; fields: Field[] }
type Scalar = Simple | Phrase
export type Formatted = { value: Scalar; to: string; hint: string; tone: string; kind: string }
export type Cell = Scalar | Formatted
export type Fact = [Phrase, Cell]
export type Visit = {
  code: string
  name: string
  lat: number
  lon: number
  action: Phrase
  time: string
  reference: string
  distance: string
  load: string
  minutes: number
  empty: boolean
  state: string
  arrived?: string
}
export type Data = {
  title: Phrase
  path?: Visit[]
  proofImage?: string
  facts?: Fact[]
  columns?: Phrase[]
  rows?: Cell[][]
  empty?: Phrase
}
export type Note = { text: Phrase; tone: string; to: string }
export type PageContent = {
  sections: Data[]
  notes: Note[]
  metrics: Fact[]
  prints: Copy[]
  extra: Record<string, unknown>
}
export type Marks = {
  master: string
  house: string
  from: string
  to: string
  ref: string
  pieces: number
}
export type Copy = {
  title: Phrase
  code: string
  sections: Data[]
  footer: Phrase
  marks?: Marks
  barcode?: string
}
export type Option = {
  title: Phrase
  why: Phrase
  tag: Phrase
  sections: Data[]
  values: Values
  target: string
}
export type Preview = { next: string; explanation: Phrase; options: Option[]; notes: Note[] }
export type Result =
  | { preview: Preview }
  | { link: string; id: number; version: number; slug: string; number: string; at: string }
export type Index = Heading & {
  context?: {
    sources: { key: string; title: Phrase; number: string; summary: string; to: string }[]
    invalid: boolean
  } | null
  count: number
  page: number
  limit: number
  commands: Command[]
  states: [string, Phrase][]
  columns: Phrase[]
  rows: { id: number; version: number; cells: Cell[] }[]
  overview: PageContent
}
export type Detail = Heading & {
  responsibility?: import("../ownership/data").Summary
  id: number
  version: number
  commands: Command[]
  downloads: { key: string; title: Phrase; name: string }[]
  heading: string
  state?: Cell
  updated: string
  content: PageContent
}
