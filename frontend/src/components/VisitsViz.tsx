import { useState } from "react";
import type { SupplierVisit } from "../api/types";

export const GREEN = "#2e9e6a";
export const RED = "#e0675a";
export const AMBER = "#e0a93b";
export const GREY = "#8a94a6";
export const BLUE = "#4f8cff";
export const PURPLE = "#8e6bd8";

export interface Slice {
  id: string;
  label: string;
  value: number;
  color: string;
}

/** A donut you can click. The picked slice stays solid and the rest fade. */
export function Donut({ slices, picked, onPick, centre, size = 210 }: { slices: Slice[]; picked: string | null; onPick: (id: string | null) => void; centre: string; size?: number }) {
  const total = slices.reduce((a, s) => a + s.value, 0) || 1;
  const r = size / 2 - 18, c = 2 * Math.PI * r;
  let off = 0;
  return (
    <div className="dn">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Donut chart">
        <g transform={`rotate(-90 ${size / 2} ${size / 2})`}>
          {slices.map((s) => {
            const len = (s.value / total) * c;
            const el = (
              <circle
                key={s.id}
                cx={size / 2}
                cy={size / 2}
                r={r}
                fill="none"
                stroke={s.color}
                strokeWidth={picked === s.id ? 32 : 26}
                strokeDasharray={`${Math.max(len - 2, 0)} ${c}`}
                strokeDashoffset={-off}
                opacity={picked && picked !== s.id ? 0.35 : 1}
                style={{ cursor: "pointer" }}
                onClick={() => onPick(picked === s.id ? null : s.id)}
              >
                <title>{`${s.label}: ${s.value}`}</title>
              </circle>
            );
            off += len;
            return el;
          })}
        </g>
        <text x="50%" y="48%" textAnchor="middle" fontSize="30" fontWeight="700" fill="currentColor">{total}</text>
        <text x="50%" y="60%" textAnchor="middle" fontSize="12" fill="var(--muted)">{centre}</text>
      </svg>
      <div className="dn-legend">
        {slices.map((s) => (
          <button key={s.id} type="button" aria-pressed={picked === s.id} onClick={() => onPick(picked === s.id ? null : s.id)}>
            <i style={{ background: s.color }} />
            <span>{s.label}</span>
            <b>{s.value}</b>
          </button>
        ))}
      </div>
    </div>
  );
}

const lakh = (v: number) => (v >= 1e5 ? `₹${(v / 1e5).toFixed(1)}L` : `₹${Math.round(v / 1e3)}k`);
const NAME: Record<string, string> = { selected: "Selected", sent: "PO sent", waiting: "Waiting on us", rework: "Reworking", no: "Not selected", pending: "Pending" };

/** The suppliers behind whatever slice was clicked, oldest or newest first. */
export function SupplierList({ rows, title }: { rows: SupplierVisit[]; title: string }) {
  const [order, setOrder] = useState<"old" | "new">("old");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [limit, setLimit] = useState(10);
  const shown = rows
    .filter((r) => r.supplier.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => (order === "old" ? a.date.localeCompare(b.date) : b.date.localeCompare(a.date)));
  const col = (r: SupplierVisit) => (r.status === "waiting" ? RED : r.status === "sent" ? GREEN : r.status === "rework" ? AMBER : r.status === "pending" ? PURPLE : GREY);
  const what = (r: SupplierVisit) =>
    r.status === "waiting" ? r.step : r.status === "rework" ? "Reworking samples" : r.status === "pending" ? "Visited, not marked yet" : r.status === "no" ? "Not selected" : r.et && r.et.pos ? "PO in Easy Trade" : "PO not in Easy Trade";
  return (
    <div>
      <div className="calls-bar">
        <b>{title} · {shown.length}</b>
        <input className="calls-search" placeholder="Search supplier…" value={q} onChange={(e) => { setQ(e.target.value); setLimit(10); }} />
        <span className="calls-sort">
          Show first:
          <button type="button" aria-pressed={order === "old"} onClick={() => setOrder("old")}>Oldest</button>
          <button type="button" aria-pressed={order === "new"} onClick={() => setOrder("new")}>Newest</button>
        </span>
      </div>
      {shown.length === 0 && <p className="vchip-note">Nobody here.</p>}
      <div className="sl">
        {shown.slice(0, limit).map((r, i) => {
          const id = `${r.supplier}${r.date}${i}`;
          const on = open === id;
          return (
            <div key={id} className={`sl-row${on ? " open" : ""}`}>
              <div className="sl-line" role="button" tabIndex={0} onClick={() => setOpen(on ? null : id)} onKeyDown={(e) => e.key === "Enter" && setOpen(on ? null : id)}>
                <i className="sl-dot" style={{ background: col(r) }} />
                <span className="sl-name">{r.supplier}<small>{r.city}</small></span>
                <span className="sl-what" style={{ color: col(r) }}>{what(r)}</span>
                <span className="sl-days">{r.days} days ago</span>
              </div>
              {on && (
                <div className="sl-more">
                  <span>Visited {r.visited}</span>
                  {r.remarks && <span>Note: “{r.remarks}”</span>}
                  {r.status === "sent" && (
                    <span style={{ color: r.et && r.et.pos ? GREEN : RED }}>
                      {r.et && r.et.pos ? `In Easy Trade: ${r.et.pos} PO${r.et.pos > 1 ? "s" : ""}, ${r.et.pcs.toLocaleString("en-IN")} pcs, ${lakh(r.et.value)}` : "PO sent, but no PO in Easy Trade yet"}
                    </span>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
      {shown.length > limit && (
        <button type="button" className="sl-more-btn" onClick={() => setLimit(limit + 10)}>Show 10 more ({shown.length - limit} left)</button>
      )}
    </div>
  );
}

export { NAME };
