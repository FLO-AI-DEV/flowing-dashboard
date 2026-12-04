import { useState } from "react";
import type { PoCard, PoTrackerOps } from "../api/types";

const inr = (v: number) => (v >= 1e5 ? `₹${(v / 1e5).toFixed(v >= 1e6 ? 0 : 1)}L` : `₹${Math.round(v / 1e3)}k`);
const full = (v: number) => `₹${Math.round(v).toLocaleString("en-IN")}`;
const tone = (p: PoCard) => (p.status === "late" ? "var(--neg)" : p.status === "soon" ? "#d9a441" : "var(--accent)");
const when = (p: PoCard) => (p.status === "late" ? `${p.days_late}d late` : p.due_in != null ? `due in ${p.due_in}d` : "no date");

export type Band = "month" | "weeks" | "week" | "soon";
export const BANDS: { id: Band; label: string; color: string; test: (p: PoCard) => boolean }[] = [
  { id: "month", label: "Late: over 30 days", color: "#c0392b", test: (p) => p.status === "late" && p.days_late > 30 },
  { id: "weeks", label: "Late: 8 to 30 days", color: "#e67e5a", test: (p) => p.status === "late" && p.days_late >= 8 && p.days_late <= 30 },
  { id: "week", label: "Late: 1 to 7 days", color: "#e8b04a", test: (p) => p.status === "late" && p.days_late <= 7 },
  { id: "soon", label: "Due in the next 7 days", color: "var(--accent)", test: (p) => p.status === "soon" },
];

/** Big tiles: how many orders in each state. Click one to see just those orders below. The last tile opens the lines that need checking. */
export function BandTiles({ pos, band, onBand, checks, checksOpen, onChecks }: { pos: PoCard[]; band: Band | null; onBand: (b: Band | null) => void; checks: number; checksOpen: boolean; onChecks: () => void }) {
  return (
    <div className="band-tiles">
      {BANDS.map((b) => {
        const ps = pos.filter(b.test);
        const val = ps.reduce((a, p) => a + p.value, 0);
        const vend = new Set(ps.map((p) => p.vendor)).size;
        return (
          <button key={b.id} type="button" className="band-tile" aria-pressed={band === b.id} style={{ borderTopColor: b.color }} onClick={() => onBand(band === b.id ? null : b.id)}>
            <span className="band-label">{b.label}</span>
            <span className="band-count" style={{ color: b.color }}>{ps.length}<small> orders</small></span>
            <span className="band-val">{inr(val)} · {vend} vendor{vend === 1 ? "" : "s"}</span>
          </button>
        );
      })}
      <button type="button" className="band-tile" aria-pressed={checksOpen} style={{ borderTopColor: "#9b6bd6" }} onClick={onChecks}>
        <span className="band-label">Needs checking</span>
        <span className="band-count" style={{ color: "#9b6bd6" }}>{checks}<small> lines</small></span>
        <span className="band-val">to check, then close in Easy Trade</span>
      </button>
    </div>
  );
}

/** One row per vendor. Click a vendor to see its orders, click an order to see its designs. */
export function VendorTable({ pos, band, picked, onOpen, onVendor, vendors }: { pos: PoCard[]; band: Band | null; picked: string | null; onOpen: (po: string | null) => void; onVendor: (v: string) => void; vendors: string[] }) {
  const [sort, setSort] = useState<"old" | "new" | "money">("old");
  const [q, setQ] = useState("");
  const [openV, setOpenV] = useState<string | null>(null);
  const tests = band ? [BANDS.find((b) => b.id === band)!.test] : BANDS.map((b) => b.test);
  const by = new Map<string, PoCard[]>();
  pos.filter((p) => tests.some((t) => t(p))).forEach((p) => by.set(p.vendor, [...(by.get(p.vendor) ?? []), p]));
  const rows = [...by.entries()]
    .map(([v, ps]) => ({ v, ps, city: ps[0].city, val: ps.reduce((a, p) => a + p.value, 0), pcs: ps.reduce((a, p) => a + p.pending, 0), worst: Math.max(...ps.map((p) => p.days_late)), soon: Math.min(...ps.map((p) => p.due_in ?? 999)) }))
    .filter((r) => r.v.toLowerCase().includes(q.toLowerCase()));
  rows.sort((a, b) => (sort === "money" ? b.val - a.val : sort === "old" ? b.worst - a.worst || a.soon - b.soon : a.worst - b.worst || a.soon - b.soon));
  const delay = (days: number, due: number | null) => (days > 0 ? `${days} days late` : due != null ? `due in ${due} days` : "");
  return (
    <div className="vt">
      <div className="calls-bar">
        <input className="calls-search" placeholder="Search vendor…" value={q} onChange={(e) => setQ(e.target.value)} />
        <span className="calls-sort">
          Show first:
          <button type="button" aria-pressed={sort === "old"} onClick={() => setSort("old")}>Oldest</button>
          <button type="button" aria-pressed={sort === "new"} onClick={() => setSort("new")}>Newest</button>
          <button type="button" aria-pressed={sort === "money"} onClick={() => setSort("money")}>Biggest amount</button>
        </span>
        <span className="calls-count">{rows.length} vendors</span>
      </div>
      <div className="vt-head">
        <span>Vendor</span><span className="r">Orders</span><span className="r">Pieces missing</span><span className="r">Amount</span><span className="r">Delay</span><span />
      </div>
      {rows.length === 0 && <p className="vchip-note">No vendors to show.</p>}
      {rows.map((r) => {
        const open = openV === r.v;
        return (
          <div key={r.v} className={`vt-row${open ? " open" : ""}`}>
            <div className="vt-line" role="button" tabIndex={0} onClick={() => setOpenV(open ? null : r.v)} onKeyDown={(e) => e.key === "Enter" && setOpenV(open ? null : r.v)}>
              <span className="vt-name">
                <b>{r.v}</b>
                <small>{r.city}</small>
              </span>
              <span className="r">{r.ps.length}</span>
              <span className="r">{r.pcs.toLocaleString("en-IN")}</span>
              <span className="r">{inr(r.val)}</span>
              <span className="r" style={{ color: r.worst > 0 ? "var(--neg)" : "var(--accent)", fontWeight: 600 }}>{delay(r.worst, r.soon === 999 ? null : r.soon)}</span>
              <span className="vt-chev">{open ? "▾" : "▸"}</span>
            </div>
            {open && (
              <div className="vt-pos">
                <div className="vt-pos-head">
                  <span>Order</span><span className="r">Delay</span><span className="r">Pieces missing</span><span className="r">Amount</span><span className="r">Promised</span>
                  <button type="button" className="vt-filter" aria-pressed={vendors.includes(r.v)} onClick={() => onVendor(r.v)}>Filter page to this vendor</button>
                </div>
                {[...r.ps].sort((a, b) => (sort === "new" ? a.days_late - b.days_late : b.days_late - a.days_late)).map((p) => (
                  <div key={p.po}>
                    <div className={`vt-po${picked === p.po ? " on" : ""}`} role="button" tabIndex={0} onClick={() => onOpen(picked === p.po ? null : p.po)} onKeyDown={(e) => e.key === "Enter" && onOpen(picked === p.po ? null : p.po)}>
                      <b>{p.po.replace("FWPO-", "")}</b>
                      <span className="r" style={{ color: p.status === "late" ? "var(--neg)" : "var(--accent)" }}>{delay(p.days_late, p.due_in)}</span>
                      <span className="r">{p.pending.toLocaleString("en-IN")}</span>
                      <span className="r">{full(p.value)}</span>
                      <span className="r">{p.promised}</span>
                    </div>
                    {picked === p.po && <PoDetail p={p} onClose={() => onOpen(null)} />}
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Week-by-week timeline of what vendors promised. Click a week to see the vendors and orders due then. */
export function Timeline({ t }: { t: PoTrackerOps["timeline"] }) {
  const bs = t.buckets;
  const first = bs.findIndex((b) => b.key !== "late" && b.pcs > 0);
  const [sel, setSel] = useState<string | null>(first >= 0 ? bs[first].key : null);
  const [openV, setOpenV] = useState<string | null>(null);
  const max = Math.max(1, ...bs.filter((b) => b.key !== "late" && b.key !== "later").map((b) => b.pcs));
  const cur = bs.find((b) => b.key === sel);
  const tone = (k: string) => (k === "late" ? "#c0392b" : k === "w0" ? "#e8b04a" : k === "later" ? "#8a93a6" : "var(--accent)");
  return (
    <div>
      <div className="tl-strip">
        {bs.map((b) => {
          const h = b.key === "late" || b.key === "later" ? 100 : Math.max(6, Math.round((b.pcs / max) * 100));
          return (
            <button key={b.key} type="button" className="tl-block" aria-pressed={sel === b.key} onClick={() => { setSel(sel === b.key ? null : b.key); setOpenV(null); }} disabled={!b.pcs}>
              <span className="tl-bar"><i style={{ height: `${b.pcs ? h : 0}%`, background: tone(b.key) }} /></span>
              <b>{b.label}</b>
              <small>{b.sub}</small>
              <span className="tl-n">{b.pcs.toLocaleString("en-IN")} pcs</span>
              <small>{b.orders} orders · {inr(b.value)}</small>
            </button>
          );
        })}
      </div>
      {cur && (
        <div className="tl-detail">
          <h4>{cur.label} <small>({cur.sub}): {cur.vendors.length} vendors, {cur.orders} orders</small></h4>
          <div className="vt">
            {cur.vendors.map((v) => (
              <div key={v.vendor} className={`vt-row${openV === v.vendor ? " open" : ""}`}>
                <div className="vt-line ex-line" role="button" tabIndex={0} onClick={() => setOpenV(openV === v.vendor ? null : v.vendor)}>
                  <span className="vt-name"><b>{v.vendor}</b></span>
                  <span className="r">{v.pos.length} order{v.pos.length > 1 ? "s" : ""}</span>
                  <span className="r">{v.pcs.toLocaleString("en-IN")} pcs · {inr(v.value)}</span>
                  <span className="vt-chev">{openV === v.vendor ? "▾" : "▸"}</span>
                </div>
                {openV === v.vendor && (
                  <div className="vt-pos">
                    {v.pos.map((p) => (
                      <div key={p.po} className="vt-po tl-po">
                        <b>{p.po.replace("FWPO-", "")}</b>
                        <span className="r">promised {p.date}</span>
                        <span className="r">{p.pcs.toLocaleString("en-IN")} pcs</span>
                        <span className="r">{full(p.value)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** Lines that need a second look, vendor first, then order, then the designs. */
export function Exceptions({ list }: { list: PoTrackerOps["exceptions_by_vendor"] }) {
  const [openV, setOpenV] = useState<string | null>(null);
  return (
    <div className="vt">
      {list.map((v) => (
        <div key={v.vendor} className={`vt-row${openV === v.vendor ? " open" : ""}`}>
          <div className="vt-line ex-line" role="button" tabIndex={0} onClick={() => setOpenV(openV === v.vendor ? null : v.vendor)}>
            <span className="vt-name"><b>{v.vendor}</b></span>
            <span className="r">{v.pos.length} order{v.pos.length > 1 ? "s" : ""}</span>
            <span className="r">{v.count} line{v.count > 1 ? "s" : ""} to check</span>
            <span className="vt-chev">{openV === v.vendor ? "▾" : "▸"}</span>
          </div>
          {openV === v.vendor &&
            v.pos.map((p) => (
              <details key={p.po} className="ex-po">
                <summary>
                  <b>{p.po.replace("FWPO-", "")}</b> · {p.lines.length} line{p.lines.length > 1 ? "s" : ""} · {p.lines[0].issue}
                </summary>
                {p.lines.map((l, i) => (
                  <div key={i} className="ex-design">
                    <span>{l.design}</span>
                    <span>{l.issue}</span>
                    <span className="r">PO rate {l.rate.toLocaleString("en-IN")}{l.billed != null ? ` · billed ${l.billed.toLocaleString("en-IN")}` : ""}</span>
                    <span className="r">{l.received} of {l.ordered} received</span>
                  </div>
                ))}
              </details>
            ))}
        </div>
      ))}
    </div>
  );
}

/** The opened PO: what was ordered, what is in, what is still to come, design by design. */
export function PoDetail({ p, onClose }: { p: PoCard; onClose: () => void }) {
  return (
    <div className="po-detail">
      <div className="po-detail-head">
        <div>
          <b>{p.po}</b> · {p.vendor} · {p.city}
          <div className="po-detail-sub">
            <span style={{ color: tone(p) }}>{when(p)}</span> · promised {p.promised || "—"} · {p.pending.toLocaleString("en-IN")} of {p.ordered.toLocaleString("en-IN")} pieces still to come · {full(p.value)}
          </div>
        </div>
        <button type="button" className="po-x" onClick={onClose} aria-label="Close">✕</button>
      </div>
      <div className="po-designs">
        {p.designs.map((g, i) => (
          <div key={i} className="po-design" title={`${g.dept}`}>
            <span className="po-dname">{g.design || "—"}</span>
            <span className="po-dbar">
              <i style={{ width: `${g.ordered ? Math.min(100, (g.received / g.ordered) * 100) : 0}%` }} />
            </span>
            <span className="po-dnum">{g.received} of {g.ordered} in</span>
            <span className="po-dwhen" style={{ color: g.late ? "var(--neg)" : "var(--muted)" }}>{g.late ? `${g.late}d late` : g.promised}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
