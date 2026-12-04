import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { Notice, PoTrackerData, PoTrackerMgmt, PoTrackerOps, TableData } from "../api/types";
import { Bars } from "../components/charts/Bars";
import { HBars } from "../components/charts/HBars";
import { Lines } from "../components/charts/Lines";
import { DataTable } from "../components/DataTable";
import { FilterBar, MultiSelect } from "../components/Filters";
import { BandTiles, Exceptions, Timeline, VendorTable, type Band } from "../components/PoChase";
import { BLUE, GREEN, MixPanel, MoneyBar, RED, ReportCards, UnitSwitch, type Unit } from "../components/PoMgmt";
import { DataNotes } from "../components/Briefing";
import { Empty, KpiStrip, Panel } from "../components/ui";
import { useFilters } from "../lib/filters";
import { PageHead, PageState } from "./common";

type View = "ops" | "mgmt";
type Toggle = (key: string, value: string) => void;
const KEY = "flowing-po-view";
const KEYS = ["vendor", "city", "omonth", "dmonth", "dept", "fabric", "pattern", "age", "week"];
const asIs = (s: string) => s;
const COLORS: Record<string, string> = {
  "Order value": "var(--accent)",
  Pieces: "var(--series-pale)",
  Lines: "var(--neg)",
  "Pieces due": "var(--accent)",
  "Still to come": "var(--accent)",
  "Already in": "var(--series-grey)",
};

function remembered(): View {
  try {
    return localStorage.getItem(KEY) === "mgmt" ? "mgmt" : "ops";
  } catch {
    return "ops";
  }
}

function Fold({ label, table, name, rows = 15, empty, open = false }: { label: string; table: TableData; name: string; rows?: number; empty: string; open?: boolean }) {
  const n = table.rows.length;
  return (
    <details className="po-more" open={open}>
      <summary>{`${label} (${n})`}</summary>
      {n ? <DataTable table={table} name={name} maxRows={rows} titleCaseFirst={false} /> : <Empty>{empty}</Empty>}
    </details>
  );
}

function Operations({ d, notices, toggle, values }: { d: PoTrackerOps; notices: Notice[]; toggle: Toggle; values: Record<string, string[]> }) {
  const [open, setOpen] = useState<string | null>(null);
  const [band, setBand] = useState<Band | null>(null);
  const [checks, setChecks] = useState(false);
  const pos = d.pos ?? [];
  const nChecks = (d.exceptions_by_vendor ?? []).reduce((a, v) => a + v.count, 0);
  return (
    <>
      <DataNotes notices={notices} />
      <Panel title="Where we stand" sub="Each order is one purchase order (PO) sent to a vendor. Click a box to see which vendors to call; click it again to hide them.">
        <BandTiles pos={pos} band={band} onBand={(b) => { setBand(b); if (b) setChecks(false); }} checks={nChecks} checksOpen={checks} onChecks={() => { setChecks(!checks); if (!checks) setBand(null); }} />
      </Panel>
      {checks && (
        <Panel title="Needs checking" sub="Open lines where the PO rate is 0 or the bill is at a different rate. Once checked, close the line in Easy Trade and it leaves this list at the next sync. Click a vendor, then an order.">
          {nChecks ? <Exceptions list={d.exceptions_by_vendor} /> : <Empty>Nothing to check.</Empty>}
        </Panel>
      )}
      {band && <Panel title="Vendors to call" sub="Click a vendor to see its orders, then an order to see which designs are missing. Oldest shows the longest delay first.">
        {pos.some((p) => p.status === "late" || p.status === "soon") ? <VendorTable pos={pos} band={band} picked={open} onOpen={setOpen} onVendor={(v) => toggle("vendor", v)} vendors={values.vendor ?? []} /> : <Empty>Nothing is late or due soon.</Empty>}
      </Panel>}
      <Panel title="What is coming" sub="Pieces vendors promised, week by week. Click a week to see which vendors and orders are due.">
        {d.timeline?.buckets.length ? <Timeline t={d.timeline} /> : <Empty>Nothing is scheduled.</Empty>}
      </Panel>
    </>
  );
}

function Management({ d, notices, toggle, values }: { d: PoTrackerMgmt; notices: Notice[]; toggle: Toggle; values: Record<string, string[]> }) {
  const [unit, setUnit] = useState<Unit>("money");
  return (
    <>
      <DataNotes notices={notices} />
      {d.summary && (
        <Panel title="Where the money stands" sub="Everything we have ordered since 1 October, split by what has happened to it. Green is good, red needs a call, blue is on its way.">
          <UnitSwitch unit={unit} onUnit={setUnit} />
          <MoneyBar s={d.summary} unit={unit} />
        </Panel>
      )}
      <Panel title="Vendor report card" sub="Our biggest vendors. Green dot: on time. Amber: some orders late. Red: most late. Click a vendor to look at it only.">
        {d.report?.length ? <ReportCards cards={d.report} picked={values.vendor ?? []} onPick={(v) => toggle("vendor", v)} /> : <Empty>No vendors yet.</Empty>}
      </Panel>
      <Panel title="What arrives each month" sub="Pieces by the month they were promised. Green has arrived, red is late and still missing, blue is still coming on time. Click a month to filter.">
        {d.arrivals?.categories.length ? <Bars label="Pieces by delivery month" stacked unit="pcs" height={260} colors={{ Arrived: GREEN, "Late, not arrived": RED, "Coming on time": BLUE }} data={d.arrivals} onPick={(c) => toggle("dmonth", c)} picked={values.dmonth} /> : <Empty>No delivery dates yet.</Empty>}
      </Panel>
      <Panel title="What we are buying" sub="How our orders are split. Click a name to look at just that one; click Everything else to see what is inside it.">
        <UnitSwitch unit={unit} onUnit={setUnit} />
        <MixPanel mix={d.mix ?? {}} mixPcs={d.mix_pcs} unit={unit} picked={values} onPick={(k, n) => toggle(k === "dept" ? "dept" : k, n)} />
      </Panel>
      <details className="po-more">
        <summary>More detail (trend, heat map and full tables)</summary>
      <KpiStrip kpis={d.kpis} />
      <div className="rt-grid">
        <Panel title="What we are buying, month by month" sub="Order value on the left axis, pieces on the right.">
          {d.trend.categories.length ? (
            <Lines label="Order value and pieces by month" money rightUnit="pcs" height={240} onPick={(c) => toggle("omonth", c)} picked={values.omonth} categories={d.trend.categories}
              series={[{ name: "Order value", values: d.trend.series[0]?.values ?? [], fill: true, axis: "left" }, { name: "Pieces", values: d.trend.series[1]?.values ?? [], axis: "right", unit: "pcs" }]} />
          ) : (
            <Empty>No months yet.</Empty>
          )}
        </Panel>
        <Panel title="Where the money goes" sub="Top vendors by order value.">
          {d.vendors.categories.length ? <HBars label="Top vendors" money descending colors={COLORS} data={d.vendors} onPick={(c) => toggle("vendor", c)} picked={values.vendor} /> : <Empty>No vendors yet.</Empty>}
        </Panel>
      </div>
      <Panel title="Every breakdown" sub="The same seven columns each time: share of value, ordered, received and pending. Open the one you want.">
        {d.breakdowns.map((b, i) => (
          <Fold key={b.key} label={`By ${b.label.toLowerCase()}`} table={b.table} name={`flo-wing-po-${b.key}`} rows={20} empty="Nothing here." open={i === 0} />
        ))}
      </Panel>
      </details>
    </>
  );
}

export default function PoTracker() {
  const [view, setView] = useState<View>(remembered);
  const { values, set, reset, active } = useFilters(KEYS);
  const q = useDashboard<PoTrackerData>("/po-tracker", {
    vendor: values.vendor,
    city: values.city,
    omonth: values.omonth,
    dmonth: values.dmonth,
    dept: values.dept,
    fabric: values.fabric,
    pattern: values.pattern,
  });
  /** Clicking a bar adds that value to its filter, clicking it again takes it off. */
  const toggle: Toggle = (key, value) => {
    const now = values[key] ?? [];
    set(key, now.includes(value) ? now.filter((v) => v !== value) : [...now, value]);
  };
  const pick = (v: View) => {
    setView(v);
    try {
      localStorage.setItem(KEY, v);
    } catch {
      /* ignore */
    }
  };
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => (
          <>
            <PageHead
              title="PO tracker"
              lede={
                view === "ops"
                  ? "Purchase POs from Easy Trade: what is still to come in, what has slipped past its delivery date, and what to chase today."
                  : "Purchase POs from Easy Trade: where the money goes, which vendors earn more work, what lands in which month, and what we are buying."
              }
              meta={d.meta}
            />
            <div className="seg" role="group" aria-label="View" style={{ margin: "0 0 12px" }}>
              <button type="button" aria-pressed={view === "ops"} onClick={() => pick("ops")}>
                Operations
              </button>
              <button type="button" aria-pressed={view === "mgmt"} onClick={() => pick("mgmt")}>
                Management
              </button>
            </div>
            <FilterBar active={active} onReset={reset}>
              <MultiSelect label="Vendor" options={d.options.vendor ?? []} value={values.vendor} onChange={(v) => set("vendor", v)} pretty={asIs} />
              <MultiSelect label="City" options={d.options.city ?? []} value={values.city} onChange={(v) => set("city", v)} pretty={asIs} />
              <MultiSelect label="Department" options={d.options.dept ?? []} value={values.dept} onChange={(v) => set("dept", v)} pretty={asIs} />
              <MultiSelect label="Order month" options={d.options.omonth ?? []} value={values.omonth} onChange={(v) => set("omonth", v)} pretty={asIs} />
              <MultiSelect label="Delivery month" options={d.options.dmonth ?? []} value={values.dmonth} onChange={(v) => set("dmonth", v)} pretty={asIs} />
              <MultiSelect label="Fabric" options={d.options.fabric ?? []} value={values.fabric} onChange={(v) => set("fabric", v)} pretty={asIs} />
              <MultiSelect label="Cut / pattern" options={d.options.pattern ?? []} value={values.pattern} onChange={(v) => set("pattern", v)} pretty={asIs} />
            </FilterBar>
            {d.loaded && (
              <p className="wrong-note">
                {active > 0
                  ? `${d.loaded.shown.toLocaleString("en-IN")} of ${d.loaded.lines.toLocaleString("en-IN")} PO lines match your filters.`
                  : `${d.loaded.lines.toLocaleString("en-IN")} PO lines on ${d.loaded.pos} POs, ordered ${d.loaded.first} to ${d.loaded.last}.`}
              </p>
            )}
            {view === "ops" ? <Operations d={d.ops} notices={d.notices} toggle={toggle} values={values} /> : <Management d={d.mgmt} notices={d.notices} toggle={toggle} values={values} />}
          </>
        )}
      </PageState>
    </div>
  );
}
