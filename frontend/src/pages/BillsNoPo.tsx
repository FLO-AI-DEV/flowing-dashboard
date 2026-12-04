import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { BillsData, BillVendor } from "../api/types";
import { DataNotes } from "../components/Briefing";
import { GREEN, RED } from "../components/PoMgmt";
import { Empty, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";

type Kind = "link" | "nopo" | "own";
const inr = (v: number) => (v >= 1e7 ? `₹${(v / 1e7).toFixed(2)} Cr` : v >= 1e5 ? `₹${(v / 1e5).toFixed(1)} lakh` : `₹${Math.round(v / 1e3)}k`);
const full = (v: number) => `₹${Math.round(v).toLocaleString("en-IN")}`;
const n = (v: number) => Math.round(v).toLocaleString("en-IN");

const KINDS: { id: Kind; label: string; sub: string; color: string }[] = [
  { id: "link", label: "PO exists, link it", sub: "a matching PO is open, the bill only needs linking", color: GREEN },
  { id: "nopo", label: "No PO found", sub: "needs a reason, or a PO raised", color: RED },
  { id: "own", label: "Own unit: FLO Jaipur", sub: "kept apart from vendors", color: "#4f8cff" },
];

function VendorList({ vendors, kind }: { vendors: BillVendor[]; kind: Kind }) {
  const [sort, setSort] = useState<"old" | "new" | "money">("old");
  const [q, setQ] = useState("");
  const [openV, setOpenV] = useState<string | null>(null);
  const [openB, setOpenB] = useState<string | null>(null);
  const rows = vendors.filter((v) => v.vendor.toLowerCase().includes(q.toLowerCase()));
  rows.sort((a, b) => (sort === "money" ? b.value - a.value : sort === "old" ? b.days - a.days : a.days - b.days));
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
        <span>Vendor</span><span className="r">Bills</span><span className="r">Pieces</span><span className="r">Amount</span><span className="r">Waiting</span><span />
      </div>
      {rows.length === 0 && <p className="vchip-note">No vendors to show.</p>}
      {rows.map((v) => {
        const open = openV === v.full;
        return (
          <div key={v.full} className={`vt-row${open ? " open" : ""}`}>
            <div className="vt-line" role="button" tabIndex={0} onClick={() => setOpenV(open ? null : v.full)} onKeyDown={(e) => e.key === "Enter" && setOpenV(open ? null : v.full)}>
              <span className="vt-name"><b>{v.vendor}</b><small>{v.city}</small></span>
              <span className="r">{v.bills.length}</span>
              <span className="r">{n(v.pcs)}</span>
              <span className="r">{inr(v.value)}</span>
              <span className="r" style={{ color: v.days > 30 ? "var(--neg)" : undefined, fontWeight: 600 }}>{v.days} days</span>
              <span className="vt-chev">{open ? "▾" : "▸"}</span>
            </div>
            {open && (
              <div className="vt-pos">
                <div className="vt-pos-head"><span>Bill</span><span className="r">Entered</span><span className="r">Pieces</span><span className="r">Amount</span><span className="r">{kind === "link" ? "Link to PO" : "Waiting"}</span></div>
                {[...v.bills].sort((a, b) => (sort === "new" ? a.days - b.days : sort === "money" ? b.value - a.value : b.days - a.days)).map((b) => {
                  const id = `${v.full}|${b.no}|${b.vbill}`;
                  return (
                    <div key={id}>
                      <div className={`vt-po${openB === id ? " on" : ""}`} role="button" tabIndex={0} onClick={() => setOpenB(openB === id ? null : id)} onKeyDown={(e) => e.key === "Enter" && setOpenB(openB === id ? null : id)}>
                        <b>{b.vbill || b.no}<small style={{ color: "var(--muted)", fontWeight: 400 }}> · {b.no}</small></b>
                        <span className="r">{b.date}</span>
                        <span className="r">{n(b.pcs)}</span>
                        <span className="r">{full(b.value)}</span>
                        <span className="r" style={{ color: b.po ? GREEN : undefined }}>{b.po ? b.po.replace("FWPO-", "") : `${b.days} days`}</span>
                      </div>
                      {openB === id && (
                        <div className="ex-po" style={{ marginLeft: 8 }}>
                          {b.lines.map((l, i) => (
                            <div key={i} className="ex-design">
                              <span>{l.design}</span>
                              <span>{l.item}</span>
                              <span className="r">{n(l.qty)} pcs at {n(l.rate)}</span>
                              <span className="r" style={{ color: l.po ? GREEN : undefined }}>{l.po ? `PO ${l.po.replace("FWPO-", "")}` : "No PO"}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function Operations({ d }: { d: BillsData }) {
  const [kind, setKind] = useState<Kind>("link");
  const t = d.ops.tiles;
  const k = KINDS.find((x) => x.id === kind)!;
  return (
    <>
      <DataNotes notices={d.notices} />
      <Panel title="Where we stand" sub="Bills entered in Easy Trade that are not linked to a PO. Click a box to see those bills below.">
        <div className="band-tiles">
          {KINDS.map((x) => (
            <button key={x.id} type="button" className="band-tile" aria-pressed={kind === x.id} style={{ borderTopColor: x.color }} onClick={() => setKind(x.id)}>
              <span className="band-label">{x.label}</span>
              <span className="band-count" style={{ color: x.color }}>{t[x.id].bills}<small> bills</small></span>
              <span className="band-val">{inr(t[x.id].value)} · {t[x.id].vendors} vendor{t[x.id].vendors === 1 ? "" : "s"}</span>
            </button>
          ))}
        </div>
      </Panel>
      <Panel title={k.label} sub={`${k.sub}. Click a vendor, then a bill to see its designs.`}>
        {d.ops.vendors[kind].length ? <VendorList key={kind} vendors={d.ops.vendors[kind]} kind={kind} /> : <Empty>{kind === "link" ? "Nothing to link. Every bill with a matching PO is already linked." : "Nothing here."}</Empty>}
      </Panel>
    </>
  );
}

export default function BillsNoPo() {
  const q = useDashboard<BillsData>("/bills-no-po", {});
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => (
          <>
            <PageHead title="Bills without PO" lede="Purchase bills that are not linked to a PO. Link them in Easy Trade and they leave this list." meta={d.meta} />
            <Operations d={d} />
          </>
        )}
      </PageState>
    </div>
  );
}
