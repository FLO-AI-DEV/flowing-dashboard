import { Phone } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { ChaseBand, ChaseGroup, ChaseSet } from "../api/types";
import { inrShort } from "../lib/format";
import { Panel } from "./ui";

const TONE = { good: "var(--accent)", warn: "#e8b04a", bad: "#c0392b" } as const;
const n = (v: number) => Math.round(v).toLocaleString("en-IN");

/** Coloured boxes: how many are open in each state. Click one to see only those below; click it again to see all. */
export function Bands({ bands, picked, onPick, unit, money = true }: { bands: ChaseBand[]; picked: string | null; onPick: (key: string | null) => void; unit: string; money?: boolean }) {
  return (
    <div className="band-tiles">
      {bands.map((b) => (
        <button key={b.key} type="button" className="band-tile" aria-pressed={picked === b.key} style={{ borderTopColor: TONE[b.tone] }} onClick={() => onPick(picked === b.key ? null : b.key)}>
          <span className="band-label">{b.label}</span>
          <span className="band-count" style={{ color: b.count ? TONE[b.tone] : "var(--muted)" }}>{n(b.count)}<small> {unit}</small></span>
          <span className="band-val">
            {b.count ? `${money && b.amount ? `${inrShort(b.amount)} · ` : !money && b.pcs ? `${n(b.pcs)} pcs · ` : ""}${b.parties} ${b.parties === 1 ? "party" : "parties"}` : "nothing open"}
          </span>
          {b.parts && b.count > 0 && (
            <span className="kpi-parts">{b.parts.map((p) => <span key={p.label}><b className="num">{n(p.value)}</b> {p.label}</span>)}</span>
          )}
        </button>
      ))}
    </div>
  );
}

type Sort = "old" | "new" | "money" | "count";

/** One row per party to call; click it for its open items. Phone numbers are call links. */
export function ChaseList({ set, band, party, item, money = true, openFirst = false }: { set: ChaseSet; band: string | null; party: string; item: string; money?: boolean; openFirst?: boolean }) {
  const [sort, setSort] = useState<Sort>("old");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const rows = set.groups
    .map((g: ChaseGroup) => {
      const its = band ? g.items.filter((i) => i.band === band) : g.items;
      return { g, its, amount: its.reduce((a, i) => a + i.amount, 0), pcs: its.reduce((a, i) => a + (i.pcs ?? 0), 0), oldest: its.reduce((a, i) => Math.max(a, i.days), 0), newest: its.reduce((a, i) => Math.min(a, i.days), Infinity) };
    })
    .filter((r) => r.its.length && (r.g.name.toLowerCase().includes(q.toLowerCase()) || r.its.some((i) => `${i.ref} ${i.line}`.toLowerCase().includes(q.toLowerCase()))));
  rows.sort((a, b) => (sort === "new" ? a.newest - b.newest : sort === "money" ? (money ? b.amount - a.amount : b.pcs - a.pcs) : sort === "count" ? b.its.length - a.its.length : b.oldest - a.oldest));
  const shown = open ?? (openFirst && rows.length ? rows[0].g.name : null);
  const late = (d: number) => (d >= 8 ? "var(--neg)" : d >= 2 ? "#d9a441" : "var(--accent)");
  const stop = (e: React.SyntheticEvent) => e.stopPropagation();
  return (
    <div className="vt">
      <div className="calls-bar">
        <input className="calls-search" placeholder={`Search ${party.toLowerCase()} or ${item.toLowerCase()}…`} value={q} onChange={(e) => setQ(e.target.value)} aria-label={`Search ${party}`} />
        <span className="calls-sort">
          Show first:
          <button type="button" aria-pressed={sort === "old" || sort === "new"} title="Click again to flip between oldest and newest first" onClick={() => setSort(sort === "old" ? "new" : "old")}>{sort === "new" ? "Newest ↑" : "Oldest ↓"}</button>
          <button type="button" aria-pressed={sort === "count"} onClick={() => setSort("count")}>Most {item.toLowerCase()}s</button>
          <button type="button" aria-pressed={sort === "money"} onClick={() => setSort("money")}>{money ? "Biggest amount" : "Most pieces"}</button>
        </span>
        <span className="calls-count">{rows.length} {party.toLowerCase()}{rows.length === 1 ? "" : "s"}</span>
      </div>
      <div className="vt-head">
        <span>{party}</span><span className="r">{item}s</span><span className="r">Pieces</span><span className="r">Amount</span><span className="r">{sort === "new" ? "Latest" : "Oldest"}</span><span />
      </div>
      {rows.length === 0 && <p className="vchip-note">Nothing open here.</p>}
      {rows.map(({ g, its, amount, pcs, oldest: oldestDays, newest }) => {
        const oldest = sort === "new" ? newest : oldestDays;
        const isOpen = shown === g.name;
        return (
          <div key={g.name} className={`vt-row${isOpen ? " open" : ""}`}>
            <div className="vt-line" role="button" tabIndex={0} onClick={() => setOpen(isOpen ? "" : g.name)} onKeyDown={(e) => e.key === "Enter" && setOpen(isOpen ? "" : g.name)}>
              <span className="vt-name">
                <b>{g.name}</b>
                {g.phone && <small><a className="po-call" style={{ marginLeft: 0 }} href={`tel:${g.phone}`} onClick={stop}><Phone aria-hidden="true" /> {g.phone}</a></small>}
              </span>
              <span className="r">{its.length}</span>
              <span className="r">{pcs ? n(pcs) : "—"}</span>
              <span className="r">{amount ? inrShort(amount) : "—"}</span>
              <span className="r" style={{ color: late(oldest), fontWeight: 600 }}>{oldest} {oldest === 1 ? "day" : "days"}</span>
              <span className="vt-chev">{isOpen ? "▾" : "▸"}</span>
            </div>
            {isOpen && (
              <div className="vt-pos">
                <div className="vt-pos-head"><span>{item}</span><span>{party === "Transporter" ? "Client" : "Detail"}</span><span>Details</span><span className="r">Waiting</span><span className="r">Amount</span></div>
                {(sort === "new" ? [...its].sort((a, b) => a.days - b.days) : its).map((i) => (
                  <div key={`${i.ref}|${i.detail}`} className="vt-po" style={{ cursor: "default" }}>
                    <b>{i.ref}</b>
                    <span>{i.line}</span>
                    <span style={{ color: "var(--muted)" }}>{i.detail}</span>
                    <span className="r" style={{ color: late(i.days), fontWeight: 600 }}>{i.days} {i.days === 1 ? "day" : "days"}</span>
                    <span className="r">{i.amount ? inrShort(i.amount) : i.pcs ? `${n(i.pcs)} pcs` : "—"}</span>
                    {i.phone && i.phone !== g.phone && <a className="po-call" style={{ gridColumn: "1/-1", marginLeft: 0 }} href={`tel:${i.phone}`}><Phone aria-hidden="true" /> {i.phone}</a>}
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

export interface BoardSet { id: string; title: string; sub?: ReactNode; set: ChaseSet; party: string; item: string; unit: string; money?: boolean; empty: string }

/** "Where we stand": every set's coloured boxes together at the top. A list opens below only when a box is clicked, and shows just that box. */
export function ChaseBoard({ sets, top, title = "Where we stand", sub }: { sets: BoardSet[]; top?: ReactNode; title?: string; sub?: ReactNode }) {
  const [pick, setPick] = useState<{ id: string; band: string } | null>(null);
  const cur = pick ? sets.find((s) => s.id === pick.id) : undefined;
  const band = cur?.set.bands.find((b) => b.key === pick?.band);
  return (
    <>
      <Panel title={title} sub={sub}>
        {top}
        {sets.map((s) => (
          <div key={s.id} style={{ marginTop: top || s !== sets[0] ? 18 : 0 }}>
            <div style={{ fontWeight: 600, marginBottom: 2 }}>{s.title}</div>
            {s.sub && <div className="sub" style={{ marginBottom: 8, color: "var(--muted)", fontSize: 13 }}>{s.sub}</div>}
            {s.set.total ? (
              <Bands bands={s.set.bands} picked={pick?.id === s.id ? pick.band : null} onPick={(k) => setPick(k ? { id: s.id, band: k } : null)} unit={s.unit} money={s.money ?? true} />
            ) : (
              <p className="vchip-note">{s.empty}</p>
            )}
          </div>
        ))}
      </Panel>
      {cur && band && (
        <Panel title={`${cur.title}: ${band.label}`} sub={`${band.count} ${cur.unit} · ${band.parties} ${band.parties === 1 ? cur.party.toLowerCase() : `${cur.party.toLowerCase()}s`}. Click a ${cur.party.toLowerCase()} for its ${cur.item.toLowerCase()}s.`}>
          <ChaseList set={cur.set} band={pick!.band} party={cur.party} item={cur.item} money={cur.money ?? true} />
        </Panel>
      )}
    </>
  );
}

export type View = "ops" | "mgmt";

/** Operations / Management switch, remembered per page (like the PO tracker). */
export function useView(key: string): [View, (v: View) => void] {
  const [view, setView] = useState<View>(() => {
    try {
      return localStorage.getItem(key) === "mgmt" ? "mgmt" : "ops";
    } catch {
      return "ops";
    }
  });
  const pick = (v: View) => {
    setView(v);
    try {
      localStorage.setItem(key, v);
    } catch {
      /* ignore */
    }
  };
  return [view, pick];
}

export function ViewSwitch({ view, onView }: { view: View; onView: (v: View) => void }) {
  return (
    <div className="seg" role="group" aria-label="View" style={{ margin: "0 0 12px" }}>
      <button type="button" aria-pressed={view === "ops"} onClick={() => onView("ops")}>Operations</button>
      <button type="button" aria-pressed={view === "mgmt"} onClick={() => onView("mgmt")}>Management</button>
    </div>
  );
}

/** A fold-away block that a headline number can open and scroll to. */
export function Fold({ id, open, onToggle, title, children }: { id: string; open: boolean; onToggle: (id: string, open: boolean) => void; title: string; children: React.ReactNode }) {
  return (
    <details id={`fold-${id}`} className="po-more" open={open} onToggle={(e) => onToggle(id, e.currentTarget.open)}>
      <summary>{title}</summary>
      {children}
    </details>
  );
}

export function useFolds(): { opened: string[]; toggle: (id: string, open: boolean) => void; go: (id: string) => void } {
  const [opened, setOpened] = useState<string[]>([]);
  return {
    opened,
    toggle: (id, open) => setOpened((o) => (open ? (o.includes(id) ? o : [...o, id]) : o.filter((x) => x !== id))),
    go: (id) => {
      setOpened((o) => (o.includes(id) ? o : [...o, id]));
      window.setTimeout(() => document.getElementById(`fold-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
    },
  };
}

/** Three-part bar: share of bills sent the same day, the next day, or later. */
export function SpeedBar({ s }: { s: { same_day: number; next_day: number; slow: number } }) {
  const parts = [["Same day", s.same_day, "var(--accent)"], ["Next day", s.next_day, "#e8b04a"], ["2+ days", s.slow, "#c0392b"]] as const;
  return (
    <div>
      <div style={{ display: "flex", height: 14, borderRadius: 7, overflow: "hidden", background: "var(--border)" }} role="img" aria-label={parts.map(([l, v]) => `${l} ${v}%`).join(", ")}>
        {parts.map(([l, v, c]) => <span key={l} style={{ width: `${v}%`, background: c }} title={`${l}: ${v}%`} />)}
      </div>
      <div style={{ display: "flex", gap: 22, marginTop: 8, flexWrap: "wrap" }}>
        {parts.map(([l, v, c]) => <span key={l} style={{ fontSize: 13 }}><i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 3, background: c, marginRight: 6 }} /><b className="num">{v}%</b> {l.toLowerCase()}</span>)}
      </div>
    </div>
  );
}
