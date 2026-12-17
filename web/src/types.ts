// SPDX-FileCopyrightText: 2026 yangbobo2021
export type Lang = "zh" | "en"
export type ModelProvider = "openai" | "bigmodel"
export type Role =
  | "admin"
  | "manager"
  | "ops"
  | "sales"
  | "finance"
  | "viewer"
  | "customs"
  | "warehouse"
  | "dispatch"
  | "accountant"
  | "auditor"
  | "service"
  | "pricing"
  | "hr"
  | "counter"
  | "handler"
  | "gate"
  | "driver"
export type Geography = {
  countries: Record<string, { zh: string; en: string; currency: string | null; zones: string[] }>
  zones: string[]
  currencies: Record<string, { zh: string; en: string; precision: number }>
}
export type Navigation = {
  rail: {
    key: string
    group: string
    name: [string, string]
    path: string
    count: "mail" | "urgent" | ""
  }[]
  panels: { id: string; pattern: string }[]
  ledger: { name: [string, string]; path: string }[]
  collections: Kind[]
  records: Record<string, string>
  subjects: string[]
  sections: Record<string, string>
}
export type Workspace = {
  navigation: Navigation
  code: string
  parent: number | null
  version: number
  country: string
  base_currency: string
  language: Lang | ""
  time_zone: string
  entity_type: "company" | "branch"
  id: number
  name: string
  role: Role
  roles: Role[]
  extensions: string[]
  training: boolean
  payment_review: boolean
  fee_policy: "warn" | "ar" | "both"
  ai: boolean
  chat_scope: string
  vision: boolean
  provider: boolean
  ai_provider: ModelProvider | ""
  ai_training_only: boolean
  ai_local_setup: boolean
  ai_reconfirm: boolean
  model: string
}
export type User = { id: number; username: string; name: string }
export type Session = {
  joined?: { kind: "workspace" | "portal"; id: number }
  sandbox?: string
  portals?: import("./client/scope").CustomerGrant[]
  user: User | null
  workspaces?: Workspace[]
  setup: boolean
  csrf: string
}
export type Member = User & { user: number; role: Role; active: boolean; version?: number }
export type Port = { zh: string; en: string; lon: number; lat: number }
export type Ports = Record<string, Port>
export type Kind =
  | "inbox"
  | "customers"
  | "rates"
  | "quotes"
  | "shipments"
  | "consols"
  | "containers"
  | "documents"
  | "tasks"
  | "rules"
  | "charges"
  | "audit"
export type Page<T> = { count: number; next?: string | null; previous?: string | null; results: T[] }
export type Ref = { kind: Kind; id: number; number: string; label?: string; url?: string }
export type Conflict = { field: string; values: { source: string; value: string }[] }
export type Decision = {
  responsibility?: import("./ownership/data").Summary
  kind: string
  group: string
  key: string
  number: string
  id: number
  priority: number
  due?: string
  at?: string
  utc_offset?: string
  window: "late" | "today" | "future" | "none"
  title?: string
  customer?: string
  shipment?: number
  issues?: Conflict[]
  path: string
  step: [string, string]
  label: [string, string]
  why: [string, string]
  owner?: number
  mine: boolean
  managed?: boolean
  review: boolean
  refs: string[]
  proposal?: { shipment?: number; source?: number; bill?: number }
  focus?: string
  booking?: { number: string; path: string }
  task?: { path: string; id: number; number: string; title: string; due: string }
  plan?: { path: string; id: number; number: string }
}
export type RouteTotal = { origin: string; destination: string; count: number; sea: number }
export type Balance = {
  ar: string
  ap: string
  paid_ar: string
  paid_ap: string
  unpaid_ar: string
  unpaid_ap: string
  margin: string
}
export type Totals = Record<string, Balance>
export type Overview = {
  first_job: {
    customers?: boolean
    inbox?: boolean
    quotes?: boolean
    rates?: boolean
    reviewer?: boolean
    single: Partial<Record<"customers" | "inbox" | "quotes", { id: number; number: string }>>
  } | null
  date: string
  active: number
  sea: number
  boxes: number
  tasks: number
  due: number
  departures: number
  routes: RouteTotal[]
  new: number
  mail: number
  review: number
  alerts: Decision[]
  scopes: Record<string, number>
  windows: Record<string, number>
  as_of: string
  attention: number
  urgent: number
  totals: Totals
  previous: Totals
}
export type Analytics = {
  start: string
  end: string
  totals: Totals
  all: Totals
  new: number
  departed: number
  trend: { day: string; new: number; departed: number }[]
  routes: (RouteTotal & { boxes: number })[]
  customers: {
    currency: string
    shipment__customer_name: string
    shipment__customer_id: number
    ar: string
    ap: string
  }[]
}

export interface Row {
  responsibility?: import("./ownership/data").Summary
  directory?: import("./directory/data").Slots
  id: number
  number: string
  version: number
  created_at: string
  updated_at: string
}
export interface Customer extends Row {
  local_name: string
  registration: string
  country: string
  phone_country: string
  locale: string
  aliases: string[]
  relations: string[]
  segments: string[]
  international: string
  parent: number | null
  duplicate_of: number | null
  name: string
  contact: string
  email: string
  phone: string
  address: string
  terms_days: number
  notes: string
  active: boolean
  shipment_count: number
}
export type Airport = Port & {
  code: string
  iata: string
  icao: string
  time_zone: string
  city: string
  country: string
}
export interface FreightProfile {
  mode: string
  direction: string
}
export type WeightBand = { threshold: string; buy: string; sell: string; higher: boolean }
export type RatedWeight = Record<
  "buy" | "sell",
  { units: string; unit: string; threshold: string; higher: boolean; floor: boolean; total: string }
>
export interface Tariff extends FreightProfile {
  category: string
  basis: string
  divisor: number
  increment: string
  breaks: WeightBand[]
  minimum_buy: string
  minimum_sell: string
}
export interface Pricing extends Row, Tariff {
  origin: string
  destination: string
  carrier: string
  equipment: string
  currency: string
  buy: string
  sell: string
  valid_until: string
  notes: string
}
export interface ContractRate {
  id: number
  number: string
  customer: number | null
  customer_name: string
  pool: string
  reference: string
  revision: number
  state: string
  measure: string
  remaining: string
  extras: Surcharge[]
}
export type QuotaBasis = {
  quota: number
  number: string
  pool: string
  customer: number | null
  revision: number
  measure: string
  amount: string
  remaining: string
  after: string
  departure: string
  arrival: string
  latest: string | null
  within: boolean
  capacity_ok: boolean
  extras_count: number
  schedule: {
    origin: string
    destination: string
    service: string
    start: string
    depart: string
    arrive: string
    calendar: string
  }[]
}
export interface Rate extends Pricing {
  imported_from?: { row: number; source_id: number; source__filename: string } | null
  contract?: ContractRate | null
  transit_days: number
  valid_from: string
  active: boolean
}
export type RateBasis = Partial<Tariff> & { contract?: ContractRate | null } & Pick<
    Rate,
    | "id"
    | "version"
    | "origin"
    | "destination"
    | "equipment"
    | "carrier"
    | "currency"
    | "buy"
    | "sell"
    | "valid_until"
  >
export interface RateOffer extends RateBasis {
  number: string
  transit_days: number
  quantity: number
  known_quantity: boolean
  buy_total: string
  sell_total: string
  savings: string
  days_saved: number
  cheapest: boolean
  fastest: boolean
}
export interface Surcharge {
  item: string
  party: string
  currency: string
  basis: "unit" | "job" | "freight"
  buy: string
  sell: string
}
export type QuoteTotals = Record<string, { buy: string; sell: string; margin: string }>
export type ShipmentCommitment = {
  mode: string
  direction: string
  requires_boxes: boolean
  id: number
  number: string
  stage: string
  next: string | null
  enquiry: number | null
  estimated?: string | null
  requested?: string | null
  planned: string | null
  basis: string
  arrived: string | null
  delivered: string | null
  result: string
  delta: number | null
}
export type OfferEvent = {
  id: number
  client: string
  actor: number | null
  kind: string
  channel: string
  on: string
  logged_at: string
  evidence: string
  follow_on: string | null
}
export type Publication = {
  booking: { id: number; number: string; state: string } | null
  hidden_at: string | null
  id: number
  owner: number
  sent_by: number
  issued_on: string
  recipient: string
  channel: string
  digest: string
  version: number
  status: string
  last_on: string
  follow_on: string | null
  replied_on: string | null
  closed_reason: string
  abandoned_at: string | null
  events: OfferEvent[]
}
export type Edition = { id: number; number: string; state: string }
export type Exchange = {
  previous: Edition | null
  replacement: Edition | null
  risks: string[]
  digest: string | null
  source_version: number | null
  release?: Publication
}
export interface Quote extends Pricing {
  sourcing?: { number: string; supplier: string; service: string; reason: string } | null
  customer_terms: string
  estimated_on: string | null
  timing: {
    estimated?: string | null
    requested?: string | null
    basis?: string
    start?: string
    rate_version?: number | null
    days?: number | null
  }
  exchange: Exchange
  predecessor: number | null
  source_changed: boolean
  enquiry_edition: number
  opportunity?: { id: number; number: string; version: number; title: string; commitment: string } | null
  contract_snapshot?: Partial<QuotaBasis>
  weight: string | null
  volume: string | null
  breakdown: {
    item: string
    currency: string
    units: string
    buy: string
    sell: string
    rated?: RatedWeight
  }[]
  surcharges: Surcharge[]
  totals: QuoteTotals
  customer: number
  cargo_snapshot: Record<string, string>
  customer_snapshot: Pick<Customer, "name" | "email" | "address" | "contact" | "terms_days">
  enquiry: number | null
  rate: number | null
  quantity: number
  goods: string
  ready_on: string | null
  state: string
  approval_note: string
  approved_by: number | null
  approved_at: string | null
  acceptance: string
  shipment_id: number | null
}
export interface Consol extends Row, FreightProfile {
  origin: string
  destination: string
  carrier: string
  vessel: string
  voyage: string
  mbl: string
  etd: string
  eta: string
  cutoff: string | null
  shipment_count: number
  air_file?: number | null
  sea_booking?: number | null
  notes: string
}
export interface Box extends Row {
  shipment: number
  code: string
  seal: string
  returned: boolean
  equipment: string
  shipment_number: string
}
export interface Milestone extends Row {
  stage: string
  evidence: string
  occurred_on: string
  actor_name: string
}
export interface Shipment extends Row, FreightProfile {
  continuation?: {
    opened_on: string
    cutoff: string
    link?: string
    batch?: number
    source?: string
    number?: string
    task?: number | null
    row?: number
  } | null
  itinerary: string[]
  requires_boxes: boolean
  direct: boolean
  category: string
  origin: string
  destination: string
  customer: number
  customer_name: string
  consol: number | null
  sailing: Consol | null
  owner: number | null
  stage: string
  hbl: string
  booking: string
  shipper: string
  consignee: string
  goods: string
  reference: string
  equipment: string
  quantity: number
  packages: number | null
  weight: string | null
  volume: string | null
  incoterm: string
  ready_on: string | null
  quote: number | null
  notes: string
  boxes: string[]
}
export interface Followup {
  code: string
  key: string
  shipment: number
  number: string
  title: [string, string]
  owner: number | null
  notes: string
  tab: string
  due_on: string
  priority: string
  task: number | null
}
export type CargoLine = Row & {
  origin_document: number | null
  origin_row: number | null
  planned_unit: number | null
  net: string | null
  marks: string
  shipment: number
  goods: string
  category: string
  sku: string
  hs_code: string
  country: string
  package_type: string
  packages: number
  weight: string
  volume: string
  length_cm: string | null
  width_cm: string | null
  height_cm: string | null
  lot: string
  serial: string
  currency: string
  value: string | null
  temp_min: string | null
  temp_max: string | null
  clearance_ref: string
  notes: string
  void_reason: string
}
export type Leg = Row & {
  shipment: number
  mode: string
  origin: string
  destination: string
  sequence: number
  carrier: string
  service: string
  reference: string
  depart_at: string
  arrive_at: string
  departed_at: string | null
  arrived_at: string | null
  departed_by: number | null
  arrived_by: number | null
  dispatch_evidence: string
  arrival_evidence: string
  void_reason: string
}
export interface Job extends Shipment {
  capacity: {
    id: number
    number: string
    plan: number | null
    state: string
    carrier: string
    departure: string
    arrival: string
  } | null
  air_plan: import("./air/plan").AirPlan | null
  notices: import("./notices").ContactNotice[]
  broker_cases: import("./brokerage").BrokerCase[]
  carrier_orders: import("./carriage").Delegation[]
  delivery_variance: import("./carriage").DeliveryVariance | null
  sea_plan: import("./sea/plan").SeaPlan | null
  commitment: ShipmentCommitment | null
  legs: Leg[]
  cargo_lines: CargoLine[]
  cargo_summary: { lines: number; packages: number; weight: string; volume: string }
  followups: Followup[]
  milestones: Milestone[]
  discrepancies: Conflict[]
  totals: Totals
  pending_tasks: number
  documents_count: number
}
export interface Payment extends Row {
  bank_share?: { currency: string; amount: string } | null
  remittance: number | null
  remittance_number: string
  amount: string
  reference: string
  paid_on: string
  reversed_reason: string
  actor_name: string
}
export type PriorJob = { reference: string } & (
  | { state: "matched"; shipment: number; number: string }
  | { state: "returned" | "customer" | "date" | "unmatched" }
)
export interface Charge extends Row {
  cost_stage?: string
  procurement?: { number: string; link: string; revision: number } | null
  carrier_order?: { number: string; link: string; revision: number } | null
  service?: { number: string; link: string; revision: number } | null
  origin: null | {
    prior_job?: PriorJob | null
    link: string
    number: string
    held: boolean
    state?: string
    row?: number
    issued_on?: string
    cutoff?: string
  }
  shipment: number | null
  service_customer: number | null
  shipment_number: string
  direction: "AR" | "AP"
  item: string
  party: string
  currency: string
  amount: string
  paid: string
  outstanding: string
  state: string
  invoice: string
  due_on: string | null
  void_reason: string
  payments: Payment[]
}
export interface Task extends Row {
  team: number | null
  team_name: string
  target_at: string | null
  accepted_at: string | null
  work_link: string
  managed: boolean
  customer_draft: Partial<Record<Lang, string>>
  shipment: number | null
  shipment_number: string
  title: string
  notes: string
  owner: number | null
  due_on: string
  priority: string
  completed_at: string | null
  resolution: string
  source: string
}
export interface Rule extends Row {
  team: number | null
  team_name: string
  auto_assign: boolean
  title: string
  stage: string
  owner: number | null
  offset_days: number
  active: boolean
}
export interface Attachment extends Row {
  loadsheet?: import("./loadsheet/data").Sheet
  reply: number | null
  replaced_by: number | null
  kind: string
  filename: string
  mime: string
  checksum: string
}
export interface HistoryScope {
  days: number
  limit: number
  sampled: number
  limited: boolean
  similar: number
  comparable: number
  ambiguous: boolean
  conflicts: string[]
  insufficient: string[]
  copied: Record<string, number>
  disabled: Record<string, number>
}
export type HistorySetting = {
  editable: boolean
  revision: number
  keys: string[]
  copied: string[]
  disabled: string[]
  actor: string
  updated_at: string | null
  reason: string
}
export interface Recall {
  customer: { id: number; name: string }
  signature: string
  suggestions: Record<
    string,
    {
      value: string
      support?: number
      examples: {
        number: string
        id: number
        version: number
        similarity: number
        reviewed_at?: string
      }[]
    }
  >
}
export type TableNote = {
  source: string
  edition?: number
  first: number
  last: number
  status: "checked" | "layout" | "check" | "missing" | "limit" | "multiple" | "unlabelled"
  fields: string[]
}
export type ProviderCheck = {
  value: string
  certainty: "explicit" | "uncertain"
  status:
    "agrees" | "different" | "located" | "uncertain" | "image" | "unsupported" | "conflict" | "detail"
  fragment?: string
  line?: number
  original?: string | null
  decision?:
    "agrees" | "review" | "conflict" | "ignored" | "verified" | "accepted" | "corrected" | "kept"
}
export type SourceValue = {
  source: string
  value: string
  edition?: number
  checksum?: string
  fragment?: string
  line?: number
  preview_line?: number
  assumed?: string
  unit?: string
  amount?: string
  truncated?: boolean
  loadsheet?: string
}
export interface EnquiryReply extends Row {
  edition: number
  body: string
  subject: string
  sender: string
  evidence: string
  source_name: string
  source_hash: string
  received_by: number | null
  portal: number | null
  previous: Record<string, string>
}
export interface Mail extends Row {
  channel: string
  scan_review?: import("./scan/data").RecordOfScan | null
  client?: {
    contact: string
    number: string
    customer: string
    price: string
    suggestion: { zh?: string; en?: string }
    questions: { message: string; created_at: string; answered_id: number | null }[]
  } | null
  progress: {
    shipment: ShipmentCommitment | null
    quotes: (Edition & {
      version: number
      carrier: string
      valid_until: string
      decision: string | null
      changed: boolean
      predecessor: number | null
    })[]
  }

  edition: number
  replies: EnquiryReply[]
  requests: {
    id: number
    title: string
    number: string
    completed_at: string | null
    due_on: string
    owner_id: number | null
  }[]
  outdated: { id: number; number: string; state: string; enquiry_edition: number }[]
  opportunity?: { id: number; number: string; phase: string; version: number } | null
  recall: Recall | null
  history_scope?: HistoryScope | null
  history_setting?: HistorySetting | null
  subject: string
  sender: string
  body: string
  fields: Record<string, string>
  state: string
  customer: number | null
  attachments: Attachment[]
  source_name: string
  source_hash: string
  reviewed_by: number | null
  reviewed_at: string | null
  table_notes?: TableNote[]
  candidates: Record<string, SourceValue[]>
  conflicts: string[]
  customer_matches: { id: number; name: string; number: string }[]
}
export interface Doc extends Attachment {
  handoff?: {
    number: string
    to: string
    revision: number
    case: { number: string; to: string; resume: boolean } | null
  } | null
  scan_review?: import("./scan/data").RecordOfScan | null
  table_notes?: TableNote[]
  shipment: number
  shipment_number: string
  fields: Record<string, string>
  method: string
  archived_reason: string
  reviewed_by: number | null
  text: string
}
export interface EventRow extends Row {
  model_call?: {
    stage?: string | null
    diagnostic?: string | null
    failure?: string | null
    served_model?: string
    elapsed_ms?: number | null
    usage?: { input: number; cached: number | null; output: number }
    estimate?: { currency: string; edition: string; amount: string }
    id: number
    actor: string
    start: string
    end: string | null
    purpose: string
    scope: string
    status: string
    model: string
    source: string
    source_id: number
    version: number
  }
  actor: string
  action: string
  resource: string
  target: number
  label: string
  changes: Record<string, unknown>
}
export interface Records {
  shipments: Shipment
  customers: Customer
  quotes: Quote
  consols: Consol
  rates: Rate
  containers: Box
  charges: Charge
  tasks: Task
  rules: Rule
  inbox: Mail
  documents: Doc
  audit: EventRow
}
export type AnyRow = Records[Kind]
export type Draft = Record<string, string | number | boolean | null | undefined>
