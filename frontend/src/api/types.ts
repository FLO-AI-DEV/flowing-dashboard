/* Shapes returned by the Flo-Wing API (backend/app). Copied by hand into mobile/src/lib/types.ts. */

export type Fmt = "text" | "int" | "dec" | "dec1" | "pct" | "inr" | "inr_full" | "date";
export type Tone = "good" | "alert";
export type NoticeKind = "info" | "success" | "warning" | "error";

export interface Kpi {
  id: string;
  label: string;
  value: number | string | null;
  unit: string;
  format: Fmt;
  hint?: string;
  tone?: Tone;
  parts?: { label: string; value: number }[];   // a small split under the number (e.g. Logistics | By hand | FLO WING)
}

export interface Rate {
  good: number;
  mid: number;
}

export interface Column {
  key: string;
  label: string;
  format: Fmt;
  rate?: Rate;
}

export type Cell = number | string | boolean | null;

export interface TableData {
  title: string | null;
  note: string | null;
  columns: Column[];
  rows: Cell[][];
  meta: { kind: "total" | "ref" | null; muted: boolean }[];
  key_col: string | null;
  sorted: boolean;
}

export interface Series {
  name: string;
  values: number[];
  axis?: "left" | "right";
}

export interface SeriesChart {
  categories: string[];
  series: Series[];
}

export interface Slice {
  label: string;
  value: number;
}

export interface Notice {
  kind: NoticeKind;
  text: string;
}

export interface SourceMeta {
  source: string;
  synced_at: string | null;
  version: string;
  stale: boolean;
  error: string | null;
}

export interface Meta {
  fy: string;
  fy_months: string[];
  source: "google" | "demo";
  ttl: number;
  server_time: string;
  synced_at: string | null;
  version: string;
  stale: boolean;
  sources: SourceMeta[];
}

export interface Envelope {
  meta: Meta;
}

export type Options = Record<string, string[]>;

export type Tone3 = "bad" | "warn" | "good";

export interface Action {
  who: string;
  stage: string;
  what: string;
  late: number;
  due: number;
  oldest_days: number;
  tone: Tone3;
}

export interface PipelineStep {
  key: "reply" | "po" | "bill" | "hold" | "old" | "done";
  label: string;
  owner: string;
  count: number;
  late: number;
}

export interface Wrong {
  key: "reply" | "po" | "bill" | "hold";
  label: string;
  who: string;
  backlog: number;
  today: number;
  oldest_days: number;
}

export interface CauseData extends Envelope {
  title: string;
  count: number;
  total: number;
  table: TableData;
}
export interface DailyClose {
  received: number;
  done: number;
  pending: number;
  backlog: number;
  after_cutoff: boolean;
  cutoff: string;
  by_channel: { channel: string; received: number; done: number }[];
  wrong: Wrong[];
  never_marked: number;
}

export interface HomeData extends Envelope {
  title: string;
  month: string[];
  kpis: Kpi[];
  close: DailyClose;
  pipeline: PipelineStep[];
  actions: Action[];
  channels: { channel: string; orders: number; sets: number }[];
  notices: Notice[];
  options: Options;
}

export type OrderState = "late" | "due" | "ok" | "hold" | "old" | "done";

export interface OrdersData extends Envelope {
  title: string;
  kpis: Kpi[];
  table: TableData & { states: OrderState[] };
  options: Options;
}

export interface PerfCard {
  id: string;
  label: string;
  value: number;
  of?: number;
  left?: number;
  hint?: string;
  tone?: Tone3;
  pick: string;
  cause?: string;
  group?: string;
  list?: string;
}

export interface PerformanceData extends Envelope {
  title: string;
  period: string;
  periods: { key: string; label: string }[];
  window: { start: string; end: string; days: number };
  cards: PerfCard[];
  sales: TableData;
  orders: TableData & { tags: string[][] };
  po_exec: TableData;
  bill_exec: TableData;
  pickers: TableData;
  options: Options;
}

export interface TeamData extends Envelope {
  title: string;
  sales: TableData;
  owners: TableData;
  fixes: TableData;
  options: Options;
}

export interface ClientsData extends Envelope {
  title: string;
  kpis: Kpi[];
  table: TableData;
  options: Options;
}

export interface PaymentsData extends Envelope {
  title: string;
  kpis: Kpi[];
  members: TableData;
  pending: TableData & { states?: OrderState[] };
  notices: Notice[];
  options: Options;
}

export interface SourceStatus {
  name: string;
  ok: boolean;
  error: string | null;
  stale: boolean;
  synced_at: string | null;
  version: string;
  tabs: string[];
}

export interface StatusData {
  source: "google" | "demo";
  ttl: number;
  fy: string;
  server_time: string;
  sources: Record<string, SourceStatus>;
}

export interface Health {
  ok: boolean;
  version: string;
  source: "google" | "demo";
  ttl: number;
  auth_required: boolean;
}

export interface NudgeWho {
  enabled: boolean;
  test_mode: boolean;
  who: Record<string, string[]>;
  error?: string;
}

export interface NudgePreview {
  count: number;
  to: string[];
  message: string;
  already_sent_minutes: number | null;
  test_mode: boolean;
  sent?: boolean;
  sent_at?: string;
}

export interface EnquiryCause {
  key: string;
  label: string;
  open: number;
  today: number;
  older: number;
  oldest_days: number;
}
export interface EnquiriesData extends Envelope {
  kpis: Kpi[];
  today: { received: number; status: Record<string, number> };
  causes: EnquiryCause[];
  by_source: { source: string; open: number; total: number }[];
  total_open: number;
  auto_categorised: number;
  notices: Notice[];
}
export interface EnquiryPerformance extends Envelope {
  title: string;
  period: string;
  periods: { key: string; label: string }[];
  window: { start: string; end: string; days: number };
  cards: PerfCard[];
  list: TableData & { tags: string[][] };
  tabs: TableData | null;
  topics: TableData | null;
  uncategorised: number;
}
export interface PoBucket { key: string; label: string; count: number; amount: number }
export interface PoPersonStat {
  name: string; pos: number; open: number; on_track: number; open_amt: number; due_soon: number; overdue: number; past_limit: number;
  past_limit_amt: number; not_sent: number; paid: number; paid_amt: number; paid_pct: number; cancelled: number;
  cancelled_amt: number; days_to_pay: number | null; todo: number; todo_clients: number; done_today: number; paid_today_amt: number;
  never: number; fix: number; stale: number;
  l1: number; l2: number; l3: number; at_risk: number; at_risk_amt: number; cancel_pct: number;
  fu_expected: number; fu_done: number; fu_missed: number; compliance: number;
  calls_per_client: number; calls_per_po: number;
}
export interface PoEscalationRow {
  client: string; so: string; amount: number; day: number; level: "L2" | "L3"; timer: string; owner: string;
  sales_person: string; calls: number; missed: number; note: string; held: boolean;
}
export interface PoEscalation { levels: PoBucket[]; rows: PoEscalationRow[]; total: number }
export interface PoCallsToday {
  date: string; total: number; orders: number;
  columns: { key: string; label: string }[];
  totals: Record<string, number>;
  paid: number; collected: number;
  people: ({ name: string; calls: number; orders: number; last: string; paid: number; collected: number } & Record<string, number | string>)[];
}
export interface PoOverview extends Envelope {
  title: string;
  calls_today: PoCallsToday | null;
  kpis: Kpi[];
  buckets: PoBucket[];
  callers: TableData;
  sales: TableData;
  people: { crm: PoPersonStat[]; sp: PoPersonStat[] };
  escalation: PoEscalation;
  not_sent: { count: number; amount: number; rows: { client: string; so: string; amount: number; day: number; owner: string; sales_person: string; made: string }[] };
  window: { key: string; label: string; start: string; rows: number; log_rows: number; older_open: number };
  period: string;
  bucket: string;
  periods: { key: string; label: string; count: number; amount: number }[];
  windows: { key: string; label: string }[];
  rules: { due_days: number; limit_days: number };
  notices: Notice[];
}
export interface PoPerson extends Envelope {
  role: "crm" | "sp";
  role_label: string;
  name: string;
  kpis: Kpi[];
  stats: PoPersonStat;
  table: TableData & { states: string[]; done: boolean[]; todo: boolean[] };
  count: number;
  todo: number;
  progress: { done: number; total: number };
  call_clients: { client: string; pos: number; so: string[]; amount: number; phone: string; day: number }[];
}

export interface PoReport extends Envelope {
  role: "crm" | "sp"; role_label: string; name: string;
  open: { count: number; amount: number }; late: { count: number; amount: number };
  paid_pct: number; paid: { count: number; amount: number }; cancelled: { count: number; amount: number };
  days_to_pay: number | null;
  recent: { sent: number; sent_amount: number; paid: number; paid_amount: number; paid_pct: number };
  ages: { key: string; label: string; count: number; amount: number }[];
  followup: { not_followed_up: number; never_called: number; status_not_updated: number; avg_calls: number; calls_per_client: number; calls_per_po: number; on_hold: number };
  worst: { client: string; so: string; amount: number; day: number; calls: number; note: string }[];
  clients: { client: string; open: number; amount: number; oldest: number }[];
  split: { name: string; open: number; amount: number; stale: number; late: number }[];
  split_label: string;
  cancellations: {
    count: number; amount: number; rate_pct: number; pos: number; at_risk: { count: number; amount: number };
    recent: { client: string; so: string; amount: number; made: string; note: string }[];
  };
  discipline: {
    expected: number; done: number; missed: number; compliance_pct: number; escalated: { l1: number; l2: number; l3: number };
    worst: { client: string; so: string; missed: number; expected: number; state: string }[];
  };
  summary: string;
}

export interface NudgeAllItem { name: string; group: string; count: number; ready: boolean; message: string; already_sent_minutes: number | null }
export interface NudgeAllPreview { items: NudgeAllItem[]; ready: number; missing: string[]; test_mode: boolean }
export interface NudgeAllResult { sent: string[]; skipped_recent: string[]; missing: string[]; sent_at: string; test_mode: boolean }

export interface ReturnsData extends Envelope {
  title: string;
  ops: { calls: ChaseSet; qc: ChaseSet };
  kpis: Kpi[];
  notices: Notice[];
  policy_days: number;
  box: string;
  windows: { key: string; label: string }[];
  window: { key?: string; label?: string; start?: string; rows?: number; log_rows?: number };
  boxes: { key: string; label: string; count: number; pcs: number; amount: number }[];
  reasons: { reason: string; pcs: number }[];
  pending: TableData;
  pending_total?: number;
  months: TableData;
  clients: TableData;
  policy: TableData;
  ratios?: { pass_pct: number; fail_pct: number; called_pct: number; policy_pct: number };
  trend: SeriesChart;
  top_clients: SeriesChart;
}

export interface SupplierVisit {
  supplier: string;
  city: string;
  date: string;
  visited: string;
  days: number;
  status: "sent" | "waiting" | "rework" | "no" | "pending";
  step: string;
  remarks: string;
  pcs: number;
  via: string;
  et: { pos: number; pcs: number; value: number; pending: number } | null;
}

export interface VendorsOps {
  suppliers: SupplierVisit[];
  kpis: Kpi[];
  highlights: Highlight[];
  funnel: SeriesChart;
  stuck: SeriesChart;
  pending: TableData;
  rework: TableData;
  nopo: TableData;
}

export interface VendorsMgmt {
  convert_via: SeriesChart;
  convert_city: SeriesChart;
  sent_stats: { sent: number; with_po: number };
  kpis: Kpi[];
  highlights: Highlight[];
  months: SeriesChart;
  cities: Slice[];
  by_city: TableData;
  by_via: TableData;
  handover: TableData;
}

export interface VendorsData extends Envelope {
  title: string;
  notices: Notice[];
  stages: string[];
  complete_upto: string | null;
  latest?: string;
  ops: VendorsOps;
  mgmt: VendorsMgmt;
}

export interface Highlight {
  text: string;
  tone?: "alert" | "good" | null;
}

export interface Breakdown {
  key: string;
  label: string;
  table: TableData;
}

export interface PoCard {
  po: string;
  vendor: string;
  city: string;
  status: "late" | "soon" | "ok";
  days_late: number;
  due_in: number | null;
  promised: string;
  ordered: number;
  received: number;
  pending: number;
  value: number;
  lines: number;
  lines_late: number;
  designs: { design: string; dept: string; ordered: number; received: number; pending: number; promised: string; late: number }[];
}

export interface PoTrackerOps {
  exceptions_by_vendor: { vendor: string; count: number; pos: { po: string; lines: { design: string; issue: string; rate: number; billed: number | null; ordered: number; received: number }[] }[] }[];
  timeline: { buckets: { key: string; label: string; sub: string; pcs: number; orders: number; value: number; vendors: { vendor: string; pcs: number; value: number; pos: { po: string; pcs: number; value: number; date: string }[] }[] }[] };
  pos: PoCard[];
  kpis: Kpi[];
  highlights: Highlight[];
  labels: { soon: string; overdue: string };
  aging: SeriesChart;
  calendar: SeriesChart;
  late_pos: TableData;
  call: TableData;
  overdue: TableData;
  due_soon: TableData;
  exceptions: TableData;
}

export interface VendorCard {
  vendor: string;
  city: string;
  value: number;
  share: number;
  arrived_pct: number;
  pos: number;
  open_pos: number;
  late_pos: number;
  late_val: number;
  worst: number;
  verdict: "ok" | "some" | "late";
}

export interface PoTrackerMgmt {
  summary: { ordered: number; arrived: number; late: number; coming: number; pos: number; vendors: number; late_pos: number; ordered_pcs: number; arrived_pcs: number; late_pcs?: number; coming_pcs?: number } | null;
  report: VendorCard[];
  arrivals: SeriesChart;
  mix: Record<string, MixRow[]>;
  mix_pcs?: Record<string, MixRow[]>;
  kpis: Kpi[];
  highlights: Highlight[];
  trend: SeriesChart;
  season: SeriesChart;
  heat: { rows: string[]; columns: string[]; values: number[][] };
  breakdowns: Breakdown[];
  cities: Slice[];
  vendors: SeriesChart;
  top: TableData;
}

export interface PoTrackerData extends Envelope {
  title: string;
  notices: Notice[];
  loaded: { lines: number; pos: number; shown: number; first: string | null; last: string | null; sample: boolean } | null;
  options: Record<string, string[]>;
  ops: PoTrackerOps;
  mgmt: PoTrackerMgmt;
}

export interface MixRow { name: string; value: number; pcs?: number; share: number; rest?: MixRow[] }

export interface BillLine {
  design: string;
  item: string;
  qty: number;
  rate: number;
  amount: number;
  po: string;
  status: "link" | "nopo";
}
export interface BillCard {
  no: string;
  vbill: string;
  date: string;
  days: number;
  pcs: number;
  value: number;
  po: string;
  lines: BillLine[];
}
export interface BillVendor {
  vendor: string;
  full: string;
  city: string;
  bills: BillCard[];
  pcs: number;
  value: number;
  days: number;
}
export interface BillTile {
  lines: number;
  bills: number;
  pcs: number;
  value: number;
  vendors: number;
}
export interface BillSplit {
  po_val: number;
  link_val: number;
  no_val: number;
  total_val: number;
  po_pcs: number;
  link_pcs: number;
  no_pcs: number;
  total_pcs: number;
  pct_val: number;
  pct_pcs: number;
}
export interface BillsData extends Envelope {
  title: string;
  notices: Notice[];
  loaded: { lines: number; first: string | null } | null;
  ops: { tiles: Record<"link" | "nopo" | "own", BillTile>; vendors: Record<"link" | "nopo" | "own", BillVendor[]> };
  mgmt?: unknown;
}

export interface PurchasePart {
  value: number;
  pcs: number;
}
export interface PurchaseSplit {
  with: PurchasePart;
  link: PurchasePart;
  no: PurchasePart;
  total: PurchasePart;
}
export interface PurchaseData extends Envelope {
  title: string;
  mode: "total" | "with" | "without";
  notices: Notice[];
  loaded: { lines: number; shown: number; bills: number; first: string | null; last: string | null } | null;
  options: Options;
  summary: PurchaseSplit;
  mode_summary?: PurchaseSplit;
  report: { vendor: string; city: string; value: number; pcs: number; share: number; bills: number; po_pct: number; gap_val: number; gap_pcs: number }[];
  months: ({ month: string } & PurchaseSplit)[];
  mix: Record<string, MixRow[]>;
  mix_pcs?: Record<string, MixRow[]>;
  missing?: Record<string, MissingGroup>;
}
export interface MissingBill { bill: string; et: string; po: string; kind: "with" | "link" | "no"; date: string }
export interface MissingRow { design: string; item: string; vendor: string; qty: number; amount: number; n_bills: number; bills: MissingBill[] }
export interface MissingGroup { designs: number; value: number; pcs: number; rows: MissingRow[] }

/* ---------------------------------------------------------------- Inventory report (Easy Trade) */
export interface InvCard {
  id: number;
  code: string;
  vno: string;
  colour: string;
  family: string;
  vendor: string;
  outfit: string;
  fabric: string;
  range: string;
  rate: number;
  stock: number;
  value: number;
  bought: number;
  kept: number;
  sold: number;
  sold_pct: number;
  s30: number;
  s90: number;
  speed: number;
  shops: number;
  idle: number;
  age: number;
  back_pct: number;
  returned: number;
  sent_back: number;
  first_in: string | null;
  last_in: string | null;
  last_sale: string | null;
  photo: string;
  topup?: number;
}

export interface InvFamily {
  family: string;
  vendor: string;
  colours: number;
  sold: number;
  sold_pct: number;
  left: number;
  speed: number;
  photo: string;
  lead: InvCard;
  members: { code: string; colour: string; sold: number; kept: number; left: number; rate: number }[];
}

/** Pieces in stock per design: the first few with photos, the rest as design numbers (see backend pieces_per_design). */
export interface InvPerDesign {
  designs: number;
  pieces: number;
  value: number;
  show_pieces: boolean;
  stuck_min?: number | null;
  new_excluded?: number;
  top: InvCard[];
  rest: { id: number; code: string; vno: string; colour: string; stock: number; value: number; sold_pct: number; age: number }[];
  rest_more: number;
}

export interface InvOps {
  biggest_stock: InvPerDesign;
  stuck_designs: InvPerDesign;
  trending: InvCard[];
  kpis: Kpi[];
  highlights: Highlight[];
  by_outfit: SeriesChart;
  by_outfit_value: SeriesChart;
  by_dept: SeriesChart;
  by_fabric: SeriesChart;
  by_vendor: SeriesChart;
  by_band: SeriesChart;
  ageing: SeriesChart;
  ageing_value: SeriesChart;
  flow: SeriesChart;
  flow_value: SeriesChart;
  flow_partial: boolean;
  godown: Slice[];
  godown_note: string;
  biggest: InvCard[];
  arrivals: InvCard[];
  stock_table: TableData;
}

export interface InvMgmt {
  kpis: Kpi[];
  highlights: Highlight[];
  repeat: InvCard[];
  repeat_count: number;
  repeat_topup: number;
  fast: SeriesChart;
  speed_by_outfit: SeriesChart;
  families: InvFamily[];
  stuck: InvCard[];
  stuck_count: number;
  stuck_pcs: number;
  stuck_value: number;
  stuck_by_idle: SeriesChart;
  stuck_by_vendor: SeriesChart;
  stuck_by_outfit: SeriesChart;
  stuck_options: { idle: number; choices: number[]; from: string | null; to: string | null; min_left: number };
  returns: InvCard[];
  returns_count: number;
  slow_band: { band: string; sold_pct: number; best_band: string; best_pct: number; value: number; cards: InvCard[] } | null;
  rules: { title: string; text: string }[];
  mix: Record<"outfit" | "fabric" | "band" | "colour" | "dept", TableData>;
  sold_pct_by_outfit: SeriesChart;
  sold_pct_by_fabric: SeriesChart;
  sold_pct_by_band: SeriesChart;
  vendors: TableData;
  trend: SeriesChart;
}

export interface InvMonth {
  label: string;
  kpis: Kpi[];
  by_vendor: TableData;
  by_outfit: TableData;
  empty: boolean;
}

export interface InvDesignRows extends Envelope {
  kind: "biggest" | "stuck";
  rank: "pieces" | "sold";
  designs: number;
  pieces: number;
  value: number;
  top: InvCard[];
  rows: { id: number; code: string; vno: string; colour: string; rate: number; stock: number; value: number; kept: number; sold: number; sold_pct: number; s30: number; s60: number | null; idle: number; age: number; last_in: string | null; share: number; tags: string[]; photo: string | null }[];
}

export interface InvShopsData extends Envelope {
  shops: { shop: string; pcs: number; value: number; designs: number; last_bought: string; returned: number }[] | null;
}

export interface InventoryData extends Envelope {
  title: string;
  month: InvMonth | null;
  loaded: { designs: number; shown: number; in_stock: number; fabric_known_pct: number; as_of: string } | null;
  options: Options;
  notices: Notice[];
  ops: InvOps;
  mgmt: InvMgmt;
}

export interface DispatchData extends Envelope {
  title: string;
  notices: Notice[];
  month: string;
  months_options: { key: string; label: string }[];
  history_months?: { key: string; label: string }[];
  funnel: { kpis: Kpi[]; recon?: string; handover?: Kpi[]; unscanned: { count: number; table: TableData }; title?: string; note?: string; months?: TableData | null } | null;
  ops: {
    dispatch: ChaseSet & { cancelled: number; hand_left_out?: number };
    bilty: ChaseSet & { own_left_out: number };
    speed: SpeedStat | null;
  };
  mgmt: { kpis: Kpi[]; trend: SeriesChart; charts: Record<"months" | "carriers" | "clients" | "pending_bilty" | "speed", SeriesChart>; months: TableData; speed: TableData; transports: TableData; clients: TableData };
}

export interface ParcelsData extends Envelope {
  title: string;
  notices: Notice[];
  windows: { key: string; label: string }[];
  window: { key: string; label: string };
  ops: ChaseSet & { older: number; today: { parcels: number; entries: number; by_type: { label: string; value: number }[]; table: TableData } };
  mgmt: {
    kpis: Kpi[]; trend: SeriesChart;
    types: { label: string; value: number }[]; transports: { label: string; value: number }[]; stations: { label: string; value: number }[];
    senders: TableData; latest: TableData;
  };
}

/** The "who to chase" shape shared by dispatch, parcels and returns (see backend dashboards/chase.py). */
export interface ChaseBand { key: string; label: string; tone: "good" | "warn" | "bad"; count: number; amount: number; pcs: number; parties: number; sub: string; parts?: { label: string; value: number }[] }
export interface ChaseItem { ref: string; line: string; detail: string; days: number; band: string; amount: number; pcs?: number; phone: string; kind?: string }
export interface ChaseGroup { name: string; phone: string; oldest: number; items: ChaseItem[] }
export interface ChaseSet { bands: ChaseBand[]; groups: ChaseGroup[]; total: number }
export interface SpeedStat { n: number; same_day: number; next_day: number; slow: number; avg_days: number; label: string }
