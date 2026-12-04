import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { MissingGroup, PurchaseData, PurchaseSplit } from "../api/types";
import { DataNotes } from "../components/Briefing";
import { FilterBar, MultiSelect } from "../components/Filters";
import { AMBER, GREEN, MixPanel, RED, UnitSwitch, type Unit } from "../components/PoMgmt";
import { Empty, Panel } from "../components/ui";
import { useFilters } from "../lib/filters";
import { PageHead, PageState } from "./common";

type Mode = "total" | "with" | "without";
const KEY = "flowing-purchase-mode";
const KEYS = ["vendor", "city", "month", "dept", "fabric", "pattern"];
const asIs = (s: string) => s;
const cr = (v: number) => (v >= 1e7 ? `₹${(v / 1e7).toFixed(2)} Cr` : v >= 1e5 ? `₹${(v / 1e5).toFixed(1)} lakh` : `₹${Math.round(v / 1e3)}k`);
const n = (v: number) => Math.round(v).toLocaleString("en-IN");
const MODES: { id: Mode; label: string }[] = [
  { id: "total", label: "Total purchase" },
  { id: "with", label: "With PO" },
  { id: "without", label: "Without PO" },
];

function remembered(): Mode {
  try {
    const v = localStorage.getItem(KEY);
    return v === "with" || v === "without" ? v : "total";
  } catch {
    return "total";
  }
}

/** The coloured parts of one purchase: green on a PO, amber a PO exists but the bill is not linked, red no PO. */
function parts(s: PurchaseSplit, mode: Mode, pc: boolean) {
  const g = (k: "with" | "link" | "no") => (pc ? s[k].pcs : s[k].value);
  const all = [
    { label: "With a PO", v: g("with"), c: GREEN, note: "bill is linked to its PO" },
    { label: "PO exists, not linked", v: g("link"), c: AMBER, note: "a PO is open, the bill only needs linking" },
    { label: "No PO", v: g("no"), c: RED, note: "no PO found for these bills" },
  ];
  return mode === "with" ? all.slice(0, 1) : mode === "without" ? all.slice(1) : all;
}


const FIXES: { key: string; label: string; what: string }[] = [
  { key: "fabric", label: "Fabric", what: "fabric" },
  { key: "pattern", label: "Cut / pattern", what: "cut / pattern" },
  { key: "dept", label: "Range", what: "range" },
];

/** Designs bought with an empty fabric / cut / range in Easy Trade, with the bills and POs they came on, so the team can fill the design master. */
function FixList({ missing, tab, money }: { missing: Record<string, MissingGroup>; tab: string; money: (v: number) => string }) {
  const [find, setFind] = useState("");
  const [more, setMore] = useState(false);
  const g = missing[tab];
  const what = FIXES.find((f) => f.key === tab)?.what ?? tab;
  const q = find.trim().toLowerCase();
  const rows = (g?.rows ?? []).filter((r) => !q || `${r.design} ${r.item} ${r.vendor} ${r.bills.map((b) => `${b.bill} ${b.po} ${b.et}`).join(" ")}`.toLowerCase().includes(q));
  const list = more || q ? rows : rows.slice(0, 20);
  return (
    <div>
      {!g || g.designs === 0 ? (
        <Empty>Nothing is missing here. Every design in this view has its {what} filled in.</Empty>
      ) : (
        <>
          <p className="mg-lead">
            <b>{n(g.designs)} designs</b> ({money(g.value)}, {n(g.pcs)} pcs) have no {what} in Easy Trade. Fill it in once in the design master and it is fixed for every bill.
          </p>
          <input className="fx-find" type="search" placeholder="Search design, vendor, bill or PO number" value={find} onChange={(e) => setFind(e.target.value)} />
          <div className="fx">
            {list.map((r) => (
              <div key={r.design} className="fx-row">
                <div className="fx-main">
                  <b>{r.design}</b>
                  <small>{r.item} · {r.vendor}</small>
                </div>
                <div className="fx-num">{money(r.amount)}<small>{n(r.qty)} pcs</small></div>
                <div className="fx-bills">
                  {r.bills.map((b) => (
                    <span key={b.et} className="fx-chip" style={{ borderColor: b.kind === "with" ? GREEN : b.kind === "link" ? AMBER : RED }} title={`Easy Trade purchase ${b.et}, ${b.date}`}>
                      Bill {b.bill || b.et}{b.kind === "with" ? ` · PO ${b.po || "linked"}` : b.kind === "link" ? " · PO exists, not linked" : " · no PO"}
                    </span>
                  ))}
                  {r.n_bills > r.bills.length && <span className="fx-more">+{r.n_bills - r.bills.length} more bills</span>}
                </div>
              </div>
            ))}
            {!list.length && <Empty>Nothing matches your search.</Empty>}
          </div>
          {!q && rows.length > 20 && <button type="button" className="sl-more-btn" onClick={() => setMore(!more)}>{more ? "Show fewer" : `Show ${rows.length > 300 ? "the biggest 300" : `all ${rows.length}`}`}</button>}
          {g.designs > g.rows.length && <p className="wrong-note">Showing the biggest {g.rows.length} of {n(g.designs)} designs. Use the Vendor or Month filter to narrow it down.</p>}
        </>
      )}
    </div>
  );
}

export default function PurchaseTracker() {
  const [mode, setMode] = useState<Mode>(remembered);
  const [unit, setUnit] = useState<Unit>("money");
  const { values, set, reset, active } = useFilters(KEYS);
  const q = useDashboard<PurchaseData>("/purchase", { vendor: values.vendor, city: values.city, month: values.month, dept: values.dept, fabric: values.fabric, pattern: values.pattern, mode });
  const toggle = (key: string, value: string) => {
    const now = values[key] ?? [];
    set(key, now.includes(value) ? now.filter((v) => v !== value) : [...now, value]);
  };
  const pick = (m: Mode) => {
    setMode(m);
    try {
      localStorage.setItem(KEY, m);
    } catch {
      /* ignore */
    }
  };
  const pc = unit === "pcs";
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const s = d.summary;
          const shown = parts(s, mode, pc);
          const total = shown.reduce((a, p) => a + p.v, 0);
          const fmt = (v: number) => (pc ? `${n(v)} pcs` : cr(v));
          const maxMonth = Math.max(1, ...d.months.map((m) => parts(m, mode, pc).reduce((a, p) => a + p.v, 0)));
          return (
            <>
              <PageHead title="Purchase tracker" lede="Everything we bought from Easy Trade bills since 1 October, with and without a PO. Pick Total, With PO or Without PO." meta={d.meta} />
              <div className="seg" role="group" aria-label="Show" style={{ margin: "0 0 12px" }}>
                {MODES.map((m) => (
                  <button key={m.id} type="button" aria-pressed={mode === m.id} onClick={() => pick(m.id)}>{m.label}</button>
                ))}
              </div>
              <FilterBar active={active} onReset={reset}>
                <MultiSelect label="Vendor" options={d.options.vendor ?? []} value={values.vendor} onChange={(v) => set("vendor", v)} pretty={asIs} />
                <MultiSelect label="City" options={d.options.city ?? []} value={values.city} onChange={(v) => set("city", v)} pretty={asIs} />
                <MultiSelect label="Department" options={d.options.dept ?? []} value={values.dept} onChange={(v) => set("dept", v)} pretty={asIs} />
                <MultiSelect label="Month" options={d.options.month ?? []} value={values.month} onChange={(v) => set("month", v)} pretty={asIs} />
                <MultiSelect label="Fabric" options={d.options.fabric ?? []} value={values.fabric} onChange={(v) => set("fabric", v)} pretty={asIs} />
                <MultiSelect label="Cut / pattern" options={d.options.pattern ?? []} value={values.pattern} onChange={(v) => set("pattern", v)} pretty={asIs} />
              </FilterBar>
              {d.loaded && (
                <p className="wrong-note">
                  {active > 0 ? `${n(d.loaded.shown)} of ${n(d.loaded.lines)} purchase lines match your filters.` : `${n(d.loaded.lines)} purchase lines on ${n(d.loaded.bills)} bills, ${d.loaded.first} to ${d.loaded.last}.`}
                </p>
              )}
              <DataNotes notices={d.notices} />
              {!d.loaded ? (
                <Panel><Empty>No purchase data yet. Run the Easy Trade sync.</Empty></Panel>
              ) : (
                <>
                  <Panel title="Where the money stands" sub="What we bought, split by whether the bill has a PO. Green is good, amber only needs linking, red has no PO.">
                    <UnitSwitch unit={unit} onUnit={setUnit} />
                    <p className="mg-lead">
                      We bought <b>{fmt(total)}</b>{mode === "with" ? " on a PO" : mode === "without" ? " without a linked PO" : ""}, on <b>{n(d.loaded.bills)} bills</b>.
                    </p>
                    <div className="mg-bar">
                      {shown.map((p) => (total && p.v > 0 ? <span key={p.label} style={{ width: `${(p.v / total) * 100}%`, background: p.c }} title={`${p.label}: ${fmt(p.v)}`} /> : null))}
                    </div>
                    <div className="mg-parts">
                      {shown.map((p) => (
                        <div key={p.label} className="mg-part" style={{ borderColor: p.c }}>
                          <span className="mg-part-label">{p.label}</span>
                          <span className="mg-part-val">{fmt(p.v)}</span>
                          <span className="mg-part-sub">{p.note}</span>
                        </div>
                      ))}
                    </div>
                  </Panel>
                  <Panel title="Vendors" sub="Our biggest vendors for this view. The last column shows how much of their purchase has a PO. Click a vendor to look at it only.">
                    {d.report.length ? (
                      <div className="vr">
                        <div className="vr-head"><span>Vendor</span><span className="r">Bought</span><span className="r">On a PO</span><span>Still without PO</span></div>
                        {d.report.map((r) => (
                          <button key={r.vendor} type="button" className="vr-row" aria-pressed={(values.vendor ?? []).includes(r.vendor)} onClick={() => toggle("vendor", r.vendor)} title="Click to look at this vendor only">
                            <span className="vr-name"><i style={{ background: r.po_pct >= 80 ? GREEN : r.po_pct >= 40 ? AMBER : RED }} />{r.vendor}<small>{r.city}</small></span>
                            <span className="r">{pc ? `${n(r.pcs)} pcs` : cr(r.value)}</span>
                            <span className="r">{r.po_pct}%</span>
                            <span style={{ color: r.gap_val ? RED : GREEN, fontWeight: 600 }}>{r.gap_val ? (pc ? `${n(r.gap_pcs)} pcs` : cr(r.gap_val)) : "Fully on PO"}</span>
                          </button>
                        ))}
                      </div>
                    ) : (
                      <Empty>No vendors for this view.</Empty>
                    )}
                  </Panel>
                  <Panel title="Month by month" sub="How much we bought each month. Click a month to look at it only.">
                    {d.months.map((m) => {
                      const ps = parts(m, mode, pc);
                      const t = ps.reduce((a, p) => a + p.v, 0);
                      return (
                        <button key={m.month} type="button" className="bn-row" style={{ all: "unset", cursor: "pointer", display: "grid", gridTemplateColumns: "minmax(110px,1fr) 4fr minmax(110px,1fr)", gap: 12, alignItems: "center", padding: "8px 4px", width: "100%", boxSizing: "border-box" }} aria-pressed={(values.month ?? []).includes(m.month)} onClick={() => toggle("month", m.month)}>
                          <b>{m.month}</b>
                          <div style={{ width: `${Math.max(3, (t / maxMonth) * 100)}%` }}>
                            <div className="mg-bar" style={{ height: 16 }}>{ps.map((p) => (t && p.v > 0 ? <span key={p.label} style={{ width: `${(p.v / t) * 100}%`, background: p.c }} /> : null))}</div>
                          </div>
                          <span style={{ textAlign: "right" }}>{pc ? `${n(t)} pcs` : cr(t)}</span>
                        </button>
                      );
                    })}
                  </Panel>
                  <Panel title="What we are buying" sub="How the purchase is split. Click a name to look at just that one; click Everything else or the grey Not filled in Easy Trade piece to see what is inside.">
                    <UnitSwitch unit={unit} onUnit={setUnit} />
                    <MixPanel mix={d.mix ?? {}} mixPcs={d.mix_pcs} unit={unit} picked={values} onPick={toggle}
                      fixSlot={(tab) => <FixList missing={d.missing ?? {}} tab={tab} money={(v) => cr(v)} />} />
                  </Panel>
                </>
              )}
            </>
          );
        }}
      </PageState>
    </div>
  );
}
