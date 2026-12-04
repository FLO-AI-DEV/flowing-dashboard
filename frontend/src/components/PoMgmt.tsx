import { useState } from "react";
import type { PoTrackerMgmt, VendorCard } from "../api/types";

export const GREEN = "#2e9e6a";
export const RED = "#e0675a";
export const BLUE = "#4f8cff";
export const AMBER = "#e0a93b";
const NOFILL = "#4a5470";
const shown = (name: string) => (name.startsWith("(no ") ? "Not filled in Easy Trade" : name);
const PALETTE = [BLUE, GREEN, AMBER, "#9b6bd6", "#2bb3c0", "#d9759f", RED, "#8a94a6"];

const cr = (v: number) => (v >= 1e7 ? `₹${(v / 1e7).toFixed(2)} Cr` : v >= 1e5 ? `₹${(v / 1e5).toFixed(1)} lakh` : `₹${Math.round(v / 1e3)}k`);
const pct = (a: number, b: number) => (b ? Math.max(0, (a / b) * 100) : 0);

/** One bar, three colours: the whole order book split into what has arrived, what is late and what is still coming on time. */
export type Unit = "money" | "pcs";
const pcsTxt = (v: number) => `${Math.round(v).toLocaleString("en-IN")} pcs`;

export function UnitSwitch({ unit, onUnit }: { unit: Unit; onUnit: (u: Unit) => void }) {
  return (
    <span className="calls-sort unit-sw">
      Show in:
      <button type="button" aria-pressed={unit === "money"} onClick={() => onUnit("money")}>₹ Value</button>
      <button type="button" aria-pressed={unit === "pcs"} onClick={() => onUnit("pcs")}>Pieces</button>
    </span>
  );
}

export function MoneyBar({ s, unit }: { s: NonNullable<PoTrackerMgmt["summary"]>; unit: Unit }) {
  const pc = unit === "pcs";
  const total = pc ? s.ordered_pcs : s.ordered;
  const fmt = pc ? pcsTxt : cr;
  const parts = [
    { label: "Arrived", v: pc ? s.arrived_pcs : s.arrived, c: GREEN, note: pc ? `worth ${cr(s.arrived)}` : `${s.arrived_pcs.toLocaleString("en-IN")} pieces in` },
    { label: "Late, not arrived", v: pc ? s.late_pcs ?? 0 : s.late, c: RED, note: `${s.late_pos} orders past their date` },
    { label: "Coming on time", v: pc ? s.coming_pcs ?? 0 : s.coming, c: BLUE, note: "still within the promised date" },
  ];
  return (
    <div>
      <p className="mg-lead">
        We have ordered <b>{fmt(total)}</b> from <b>{s.vendors} vendors</b> on {s.pos} orders.
      </p>
      <div className="mg-bar" role="img" aria-label="Order split by arrived, late and coming">
        {parts.map((p) => (
          <span key={p.label} style={{ width: `${Math.max(pct(p.v, total), 0.8)}%`, background: p.c }} title={`${p.label}: ${fmt(p.v)}`} />
        ))}
      </div>
      <div className="mg-parts">
        {parts.map((p) => (
          <div key={p.label} className="mg-part" style={{ borderLeftColor: p.c }}>
            <span className="mg-part-label">{p.label}</span>
            <span className="mg-part-val" style={{ color: p.c }}>{fmt(p.v)}</span>
            <span className="mg-part-sub">{pct(p.v, total).toFixed(0)}% of {pc ? "the pieces ordered" : "the order value"} · {p.note}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

const VERDICT = { ok: { t: "On track", c: GREEN }, some: { t: "Some late", c: AMBER }, late: { t: "Mostly late", c: RED } };

/** A report card per vendor: green when their open orders are on time, amber when some are late, red when most are. */
export function ReportCards({ cards, picked, onPick }: { cards: VendorCard[]; picked: string[]; onPick: (v: string) => void }) {
  const [all, setAll] = useState(false);
  const rows = all ? cards : cards.slice(0, 8);
  return (
    <div className="vr">
      <div className="vr-head"><span>Vendor</span><span className="r">We ordered</span><span className="r">Arrived</span><span>Late orders</span></div>
      {rows.map((c) => {
        const v = VERDICT[c.verdict];
        return (
          <button key={c.vendor} type="button" className="vr-row" aria-pressed={picked.includes(c.vendor)} onClick={() => onPick(c.vendor)} title="Click to look at this vendor only">
            <span className="vr-name"><i style={{ background: v.c }} />{c.vendor}<small>{c.city}</small></span>
            <span className="r">{cr(c.value)}</span>
            <span className="r">{c.arrived_pct}%</span>
            <span style={{ color: c.late_pos ? RED : GREEN, fontWeight: 600 }}>{c.late_pos ? `${c.late_pos} of ${c.open_pos} late` : "None late"}</span>
          </button>
        );
      })}
      {cards.length > 8 && (
        <button type="button" className="sl-more-btn" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${cards.length}`}</button>
      )}
      {cards.some((c) => c.vendor.toLowerCase() === "flo") && <p className="vchip-note">FLO may be our own unit, so check before ranking it as a vendor.</p>}
    </div>
  );
}

const MIX_TABS = [
  { key: "dept", label: "Range" },
  { key: "fabric", label: "Fabric" },
  { key: "pattern", label: "Cut" },
  { key: "city", label: "City" },
];

/** One coloured strip showing how the money is split, with a legend underneath. Click a name to filter the page to it. */
export function MixPanel({ mix, mixPcs, unit, picked, onPick, fixSlot }: { mix: PoTrackerMgmt["mix"]; mixPcs?: PoTrackerMgmt["mix"]; unit: Unit; picked: Record<string, string[]>; onPick: (key: string, name: string) => void; fixSlot?: (tab: string) => React.ReactNode }) {
  const [fixOpen, setFixOpen] = useState(false);
  const [tab, setTab] = useState("dept");
  const [rest, setRest] = useState(false);
  const [all, setAll] = useState(false);
  const pc = unit === "pcs";
  const rows = ((pc ? mixPcs : mix) ?? {})[tab] ?? [];
  const num = (r: { value: number; pcs?: number }) => (pc ? pcsTxt(r.pcs ?? 0) : cr(r.value));
  const other = rows.find((r) => r.name === "Everything else");
  const restRows = other?.rest ?? [];
  const max = Math.max(1, ...restRows.map((r) => (pc ? r.pcs ?? 0 : r.value)));
  return (
    <div>
      <div className="calls-sort" style={{ marginBottom: 10 }}>
        Split by:
        {MIX_TABS.map((t) => (
          <button key={t.key} type="button" aria-pressed={tab === t.key} onClick={() => { setTab(t.key); setRest(false); setAll(false); }}>{t.label}</button>
        ))}
      </div>
      <div className="mg-bar tall" role="img" aria-label="Share of what we order">
        {rows.map((r, i) => (
          <span key={r.name} style={{ width: `${r.share}%`, background: r.name.startsWith("(no ") ? NOFILL : PALETTE[i % PALETTE.length] }} title={`${shown(r.name)}: ${r.share}%`}>
            {r.share >= 8 ? `${r.share.toFixed(0)}%` : ""}
          </span>
        ))}
      </div>
      <div className="mg-legend">
        {rows.map((r, i) => {
          const isRest = r.name === "Everything else";
          const isBlank = !!fixSlot && tab !== "city" && r.name.startsWith("(no ");
          return (
            <button key={r.name} type="button" aria-pressed={isRest ? rest : isBlank ? fixOpen : (picked[tab] ?? []).includes(r.name)} onClick={() => (isRest ? setRest(!rest) : isBlank ? setFixOpen(!fixOpen) : onPick(tab, r.name))}>
              <i style={{ background: r.name.startsWith("(no ") ? NOFILL : PALETTE[i % PALETTE.length] }} />
              <span>{shown(r.name)}{isRest ? (rest ? " ▾" : " ▸") : isBlank ? (fixOpen ? " ▾" : " ▸") : ""}</span>
              <b>{num(r)}</b>
              <em>{r.share.toFixed(1)}%</em>
            </button>
          );
        })}
      </div>
      {fixOpen && fixSlot && tab !== "city" && <div className="mix-fix">{fixSlot(tab)}</div>}
      {rest && restRows.length > 0 && (
        <div className="mix-rest">
          <p className="mix-rest-head">Inside “Everything else” ({restRows.length}). Click one to look at just that.</p>
          {(all ? restRows : restRows.slice(0, 12)).map((r) => (
            <button key={r.name} type="button" className="mix-rest-row" aria-pressed={(picked[tab] ?? []).includes(r.name)} onClick={() => onPick(tab, r.name)}>
              <span className="mix-rest-name">{r.name}</span>
              <span className="mix-rest-bar"><i style={{ width: `${Math.max(((pc ? r.pcs ?? 0 : r.value) / max) * 100, 1)}%` }} /></span>
              <span className="mix-rest-num">{num(r)}</span>
              <em>{r.share.toFixed(1)}%</em>
            </button>
          ))}
          {restRows.length > 12 && <button type="button" className="sl-more-btn" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${restRows.length}`}</button>}
        </div>
      )}
    </div>
  );
}
