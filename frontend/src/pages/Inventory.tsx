import { Download, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, download, apiUrl } from "../api/client";
import { useDashboard } from "../api/hooks";
import { INVENTORY_KEYS, inventoryParams } from "../api/inventory";
import type { Highlight, InvCard, InvFamily, InventoryData, InvMgmt, InvMonth, InvOps, InvDesignRows, InvPerDesign, InvShopsData, Notice, SeriesChart } from "../api/types";
import { DataNotes } from "../components/Briefing";
import { Bars } from "../components/charts/Bars";
import { HBars } from "../components/charts/HBars";
import { Lines } from "../components/charts/Lines";
import { BarList } from "../components/charts/Lists";
import { DataTable } from "../components/DataTable";
import { FilterBar, MultiSelect } from "../components/Filters";
import { Empty, KpiStrip, Panel } from "../components/ui";
import { useFilters } from "../lib/filters";
import { clockIST, fmtInt, inr } from "../lib/format";
import { PageState } from "./common";

type View = "ops" | "mgmt";
type Toggle = (key: string, value: string) => void;
const KEY = "flowing-inv-view";
const asIs = (s: string) => s;
const has = (c?: SeriesChart) => !!c && c.categories.length > 0 && c.series.some((s) => s.values.some((v) => v));

function remembered(): View {
  try {
    return localStorage.getItem(KEY) === "mgmt" ? "mgmt" : "ops";
  } catch {
    return "ops";
  }
}

/* ------------------------------------------------------------------------------------------- shared pieces */
function Briefing({ items }: { items: Highlight[] }) {
  if (!items?.length) return null;
  return (
    <ul className="inv-brief" data-reveal>
      {items.map((h, i) => (
        <li key={i} className={h.tone ? `is-${h.tone}` : undefined}>
          {h.text}
        </li>
      ))}
    </ul>
  );
}

/** A design photo from Easy Trade. Loads only when scrolled into view; a click opens it large. */
function Photo({ card, onOpen, size = "md" }: { card: { photo: string; code: string }; onOpen?: () => void; size?: "sm" | "md" }) {
  const [broken, setBroken] = useState(false);
  const img = broken ? (
    <span className="inv-ph-none">No photo</span>
  ) : (
    <img src={apiUrl(card.photo)} alt={`Design ${card.code}`} loading="lazy" decoding="async" onError={() => setBroken(true)} />
  );
  return onOpen ? (
    <button type="button" className={`inv-ph ${size}`} onClick={onOpen} aria-label={`Show design ${card.code} large`}>
      {img}
    </button>
  ) : (
    <span className={`inv-ph ${size}`}>{img}</span>
  );
}

function Lightbox({ card, onClose }: { card: InvCard | null; onClose: () => void }) {
  useEffect(() => {
    if (!card) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [card, onClose]);
  if (!card) return null;
  return (
    <div className="inv-lightbox" role="dialog" aria-modal="true" aria-label={`Design ${card.code}`} onClick={onClose}>
      <figure onClick={(e) => e.stopPropagation()}>
        <button type="button" className="btn icon ghost inv-lb-x" onClick={onClose} aria-label="Close">
          <X />
        </button>
        <img src={apiUrl(card.photo)} alt={`Design ${card.code}`} />
        <figcaption>
          <strong>{card.code}</strong>
          {card.colour && <> · {card.colour}</>}
          {card.vno && card.vno !== card.code && <span className="muted"> · vendor no. {card.vno}</span>}
          <div className="muted">
            {card.vendor} · {card.outfit} · {inr(card.rate)} · {fmtInt(card.sold)} sold of {fmtInt(card.kept)} · {fmtInt(card.stock)} in stock · {card.shops} shops
          </div>
          <div className="muted">
            Came in {card.first_in ?? "-"}
            {card.last_in && card.last_in !== card.first_in && <>, last lot {card.last_in}</>} · last sale {card.last_sale ?? "never"}
          </div>
        </figcaption>
      </figure>
    </div>
  );
}

/** Photo cards: what a design is, and the one line that matters for this list. */
function Cards({ cards, line, onOpen, max = 24 }: { cards: InvCard[]; line: (c: InvCard) => ReactNode; onOpen: (c: InvCard) => void; max?: number }) {
  const [all, setAll] = useState(false);
  const shown = all ? cards : cards.slice(0, max);
  return (
    <>
      <div className="inv-cards">
        {shown.map((c) => (
          <article key={c.id} className="inv-card">
            <Photo card={c} onOpen={() => onOpen(c)} />
            <div className="inv-card-t" title={c.code}>{c.code}</div>
            <div className="inv-card-s">
              {c.colour || c.outfit} · {inr(c.rate)}
            </div>
            <div className="inv-card-l">{line(c)}</div>
            <div className="inv-card-s" title={c.vendor}>{c.vendor}</div>
          </article>
        ))}
      </div>
      {cards.length > max && (
        <button type="button" className="btn sm ghost inv-more" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${cards.length}`}
        </button>
      )}
    </>
  );
}

const LIST_STEP = 200;
const listParams = (v: Record<string, string[]>) => ({ vendor: v.vendor ?? [], city: v.city ?? [], outfit: v.outfit ?? [], fabric: v.fabric ?? [], dept: v.dept ?? [], band: v.band ?? [], month: v.month ?? [] });
type ListRow = InvDesignRows["rows"][number];
type SortKey = "sold_pct" | "sold" | "s30" | "stock" | "share" | "value" | "idle" | "age";
const TAG_LABEL: Record<string, { label: string; tone: string; hint: string }> = {
  good: { label: "Selling well", tone: "pos", hint: "At least 20 sold, 70% or more of what we had, and a sale in the last 60 days." },
  zero: { label: "0% sold", tone: "neg", hint: "Nothing sold since it came in." },
  low: { label: "Under 30% sold", tone: "neg", hint: "Last lot is over 30 days old and less than 30% of it has sold." },
  stuck60: { label: "No sale for 60 days", tone: "neg", hint: "Pieces in stock and no sale for 60 days or more." },
  piling: { label: "Piling up", tone: "warn", hint: "20+ pieces, more than 3 months of what the design sells." },
  new: { label: "New", tone: "", hint: "Came in during the last 30 days: too early to judge." },
};

/** Downloads one of the design lists as an Excel file (a tiny photo on each row, a filter on each column). */
function ExcelButton({ kind, rank, params }: { kind: "biggest" | "stuck"; rank: "pieces" | "sold"; params: Record<string, string[]> }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    setErr(null);
    try {
      await download("/inventory/designs.xlsx", { kind, rank, ...params }, kind === "stuck" ? "Stuck_stock.xlsx" : "Biggest_stock.xlsx");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" className="btn sm" onClick={go} disabled={busy} title="Every design of this list in Excel, with a tiny photo on each row">
        <Download aria-hidden="true" />
        {busy ? "Making the Excel…" : "Download Excel"}
      </button>
      {err && <span className="inv-err" role="alert">{err}</span>}
    </>
  );
}

/** Designs as a table: a tiny photo when there are fewer than 300. Click a column heading to sort it up or down (% sold, pieces left, value ...). */
function DesignTable({ rows, pcs, first, onOpen }: { rows: ListRow[]; pcs: boolean; first: { key: SortKey; asc: boolean }; onOpen: (id: number) => void }) {
  const [find, setFind] = useState("");
  const [sort, setSort] = useState(first);
  const [shown, setShown] = useState(LIST_STEP);
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const dir = sort.asc ? 1 : -1;
  const ordered = [...rows].sort((a, b) => (a[sort.key] - b[sort.key]) * dir || b.value - a.value);
  const found = words.length ? ordered.filter((r) => words.every((w) => `${r.code} ${r.vno} ${r.colour}`.toLowerCase().includes(w))) : ordered;
  const photos = rows.some((r) => r.photo);
  const head = (key: SortKey, label: string, title?: string) => (
    <th className="num" title={title} aria-sort={sort.key === key ? (sort.asc ? "ascending" : "descending") : "none"}>
      <button type="button" className="inv-sort" onClick={() => { setSort({ key, asc: sort.key === key ? !sort.asc : key === "sold_pct" }); setShown(LIST_STEP); }}>
        {label}{sort.key === key ? (sort.asc ? " ▲" : " ▼") : ""}
      </button>
    </th>
  );
  return (
    <div className="inv-list">
      <input className="field sm" type="search" placeholder="Find a design number or colour" value={find} aria-label="Find a design" onChange={(e) => { setFind(e.target.value); setShown(LIST_STEP); }} />
      <div className="inv-rows-wrap">
        <table className="inv-rows" aria-label="Designs">
          <thead>
            <tr>
              <th>Design</th>
              {head("sold", "Sold of came in", "Pieces sold out of the pieces that came in (and were kept): out of in")}
              {head("sold_pct", "% sold")}
              {head("s30", "Last 30 days", "Pieces sold in the last 30 days")}
              {head("stock", "Pieces left")}
              {head("share", "% of stock", "Share of all the pieces in stock for the filters picked: 25% means this design holds a quarter of the stock")}
              {pcs && head("value", "Value")}
              {head("idle", "No sale for (days)", "Days since the last sale (since it came in, if it never sold)")}
              {head("age", "Lot age (days)", "Days since the last lot came in")}
              <th>How it is doing</th>
            </tr>
          </thead>
          <tbody>
            {found.slice(0, shown).map((r) => (
              <tr key={r.id} className="inv-row" onClick={() => onOpen(r.id)}>
                <td>
                  <button type="button" className="inv-design" aria-label={`Open design ${r.vno}`} onClick={(e) => { e.stopPropagation(); onOpen(r.id); }}>
                    {photos && (r.photo ? <Photo card={{ photo: r.photo, code: r.code }} size="sm" /> : <span className="inv-ph sm"><span className="inv-ph-none">–</span></span>)}
                    <div><strong>{r.vno}</strong><div className="muted">{[r.vno !== r.code ? r.code : "", r.colour].filter(Boolean).join(" · ")}</div></div>
                  </button>
                </td>
                <td className="num">{fmtInt(r.sold)} of {fmtInt(r.kept)}</td>
                <td className="num">{r.sold_pct.toFixed(0)}%</td>
                <td className="num">{fmtInt(r.s30)}</td>
                <td className="num">{fmtInt(r.stock)}</td>
                <td className="num">{(r.share ?? 0).toFixed(1)}%</td>
                {pcs && <td className="num">{inr(r.value)}</td>}
                <td className="num">{r.idle}</td>
                <td className="num">{r.age}</td>
                <td>{(r.tags ?? []).length ? r.tags.map((id) => { const t = TAG_LABEL[id]; return t ? <span key={id} className={`inv-tag ${t.tone}`} title={t.hint}>{t.label}</span> : null; }) : <span className="muted">Slow</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {found.length === 0 && <p className="inv-rest-note">No design matches.</p>}
      <p className="inv-rest-note">Showing {fmtInt(Math.min(shown, found.length))} of {fmtInt(found.length)}{words.length ? " found" : " designs"}.
        {found.length > shown && <button type="button" className="sl-more-btn" onClick={() => setShown(shown + LIST_STEP)}>Show {fmtInt(Math.min(LIST_STEP, found.length - shown))} more</button>}
      </p>
    </div>
  );
}

/** Biggest stock: every design of the list, fetched when opened. */
function DesignList({ kind, params, pcs, onOpen }: { kind: "biggest" | "stuck"; params: Record<string, string[]>; pcs: boolean; onOpen: (id: number) => void }) {
  const q = useDashboard<InvDesignRows>("/inventory/designs", { kind, ...params });
  if (!q.data) return <p className="inv-rest-note">{q.error ? "Could not load the list. Try again." : "Loading the list…"}</p>;
  return <DesignTable rows={q.data.rows} pcs={pcs} first={{ key: "stock", asc: false }} onOpen={onOpen} />;
}

/** Stuck stock, fetched when opened: two views of the same designs, by pieces stuck or by % sold (least sold first). Photos for the top 30% (at most 10), then every design in a table (one vendor). */
function StuckDesigns({ params, single, onOpen, onOpenId }: { params: Record<string, string[]>; single: boolean; onOpen: (c: InvCard) => void; onOpenId: (id: number) => void }) {
  const [rank, setRank] = useState<"pieces" | "sold">("pieces");
  const q = useDashboard<InvDesignRows>("/inventory/designs", { kind: "stuck", rank, table: single ? 1 : 0, ...params });
  const d = q.data;
  const others = d ? d.designs - d.top.length : 0;
  return (
    <>
      <div className="seg" role="group" aria-label="Stuck stock by">
        <button type="button" aria-pressed={rank === "pieces"} onClick={() => setRank("pieces")}>By pieces stuck</button>
        <button type="button" aria-pressed={rank === "sold"} onClick={() => setRank("sold")}>By % sold (least first)</button>
      </div>
      <ExcelButton kind="stuck" rank={rank} params={params} />
      {!d ? <p className="inv-rest-note">{q.error ? "Could not load the list. Try again." : "Loading the list…"}</p> : (
        <>
          <p className="inv-rest-note"><b>{fmtInt(d.designs)} {d.designs === 1 ? "design" : "designs"}</b> · {fmtInt(d.pieces)} pieces · {inr(d.value)} at purchase rate</p>
          <Cards cards={d.top} max={d.top.length} onOpen={onOpen} line={(c) => <><b>{fmtInt(c.stock)} pcs</b> stuck · {c.sold_pct.toFixed(0)}% sold · {c.idle} days no sale</>} />
          {!single && others > 0 && <p className="inv-rest-note">{fmtInt(others)} more designs. Pick one vendor above to list every one of them.</p>}
          {single && d.rows.length > 0 && <DesignTable key={rank} rows={d.rows} pcs={false} first={rank === "sold" ? { key: "sold_pct", asc: true } : { key: "stock", asc: false }} onOpen={onOpenId} />}
        </>
      )}
    </>
  );
}

/** A design list: the first few designs with their photo; the other designs open as a searchable table (single vendor only). */
function PerDesign({ d, onOpen, onOpenId, none, single, kind, params }: { d: InvPerDesign; onOpen: (c: InvCard) => void; onOpenId: (id: number) => void; none: string; single: boolean; kind: "biggest" | "stuck"; params: Record<string, string[]> }) {
  const pcs = d.show_pieces !== false;
  const [listOpen, setListOpen] = useState(false);
  if (!d.designs) return <Empty>{none}</Empty>;
  const others = d.designs - d.top.length;
  return (
    <>
      <p className="inv-rest-note">
        {pcs ? <><b>{fmtInt(d.pieces)} pieces</b> in {fmtInt(d.designs)} {d.designs === 1 ? "design" : "designs"}</> : <b>{fmtInt(d.designs)} {d.designs === 1 ? "design" : "designs"}</b>} · {inr(d.value)} at purchase rate
      </p>
      <Cards cards={d.top} max={d.top.length} onOpen={onOpen}
        line={(c) => pcs ? <><b>{fmtInt(c.stock)} pcs</b> · {inr(c.value)}{d.stuck_min != null && <> · {c.sold_pct.toFixed(0)}% sold</>}</> : <><b>{c.age} days</b> since last lot · {c.sold_pct.toFixed(0)}% sold</>} />
      {!single && others > 0 && <p className="inv-rest-note">{fmtInt(others)} more designs. Pick one vendor above to list every one of them.</p>}
      {d.new_excluded ? <p className="inv-rest-note">{fmtInt(d.new_excluded)} designs that came in during the last 30 days are not counted here: see Just in below.</p> : null}
      {d.designs > 0 && <ExcelButton kind={kind} rank="pieces" params={params} />}
      {single && d.designs > 0 && (
        <>
          <button type="button" className="sl-more-btn" aria-expanded={listOpen} onClick={() => setListOpen(!listOpen)}>
            {listOpen ? "Hide" : "Show"} all {fmtInt(d.designs)} designs in a table
          </button>
          {listOpen && <DesignList kind={kind} params={params} pcs={pcs} onOpen={onOpenId} />}
        </>
      )}
    </>
  );
}

type Col = { label: string; cell: (c: InvCard) => ReactNode; num?: boolean };

/** A list of designs with a small photo in each row. */
function DesignRows({ rows, cols, onOpen, max = 20, name }: { rows: InvCard[]; cols: Col[]; onOpen: (c: InvCard) => void; max?: number; name: string }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, max);
  return (
    <>
      <div className="inv-rows-wrap">
        <table className="inv-rows" aria-label={name}>
          <thead>
            <tr>
              <th>Design</th>
              {cols.map((c) => (
                <th key={c.label} className={c.num ? "num" : undefined}>
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.id}>
                <td>
                  <div className="inv-design">
                    <Photo card={r} size="sm" onOpen={() => onOpen(r)} />
                    <div>
                      <strong>{r.code}</strong>
                      <div className="muted">
                        {[r.colour, r.vno && r.vno !== r.code ? `vendor no. ${r.vno}` : "", r.vendor].filter(Boolean).join(" · ")}
                      </div>
                    </div>
                  </div>
                </td>
                {cols.map((c) => (
                  <td key={c.label} className={c.num ? "num" : undefined}>
                    {c.cell(r)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > max && (
        <button type="button" className="btn sm ghost inv-more" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${rows.length}`}
        </button>
      )}
    </>
  );
}

/** The month-wise report: shown only when a month is picked in the filter bar. */
function MonthReport({ m }: { m: InvMonth }) {
  return (
    <Panel title={`Month report: ${m.label}`} sub="What was bought, sold and returned in the month, from Easy Trade's month totals. The vendor, outfit and range filters narrow it.">
      {m.empty ? (
        <Empty>Nothing was bought or sold in this month for the filters picked.</Empty>
      ) : (
        <>
          <KpiStrip kpis={m.kpis} />
          <div className="rt-grid inv-gap">
            <div>
              <div className="inv-sub">By vendor</div>
              <DataTable table={m.by_vendor} name="flo-wing-inventory-month-vendors" maxRows={15} titleCaseFirst={false} />
            </div>
            <div>
              <div className="inv-sub">By outfit</div>
              <DataTable table={m.by_outfit} name="flo-wing-inventory-month-outfits" maxRows={15} titleCaseFirst={false} />
            </div>
          </div>
        </>
      )}
    </Panel>
  );
}

const pct = (v: number) => `${Math.round(v)}%`;
function Tone({ v, good, bad, low = false }: { v: number; good: number; bad: number; low?: boolean }) {
  const cls = low ? (v <= good ? "pos" : v >= bad ? "neg" : "warn") : v >= good ? "pos" : v < bad ? "neg" : "warn";
  return <span className={`inv-tone ${cls}`}>{pct(v)}</span>;
}

/* ------------------------------------------------------------------------------------------- operations */
function Operations({ d, notices, toggle, values, fabricKnown }: { d: InvOps; notices: Notice[]; toggle: Toggle; values: Record<string, string[]>; fabricKnown: number }) {
  const [open, setOpen] = useState<InvCard | null>(null);
  const [money, setMoney] = useState(false);
  const [showOld, setShowOld] = useState(false);
  /** A table row was clicked: fetch that design's full details and open it large. */
  const openId = (id: number) => {
    api<{ card: InvCard }>(`/inventory/design/${id}`).then((r) => setOpen(r.card)).catch(() => undefined);
  };
  return (
    <>
      <DataNotes notices={notices} />
      <KpiStrip kpis={d.kpis} only={["stuck"]} onPick={() => { setShowOld(true); setTimeout(() => document.getElementById("inv-stuck")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50); }} />
      <Briefing items={d.highlights} />
      {d.biggest_stock && (
        <Panel title="Biggest stock now" sub="Designs holding the most pieces. Photos for the ones with more than 30% of their lot still unsold; every other design follows as design number with its figures. Click a photo to see it large.">
          <PerDesign d={d.biggest_stock} onOpen={setOpen} onOpenId={openId} none="No stock." single={values.vendor?.length === 1} kind="biggest" params={listParams(values)} />
        </Panel>
      )}
      <Panel title="Trending (last 30 days)" sub="The designs that sold the most in the last 30 days.">
        {d.trending?.length ? (
          <Cards cards={d.trending} max={12} onOpen={setOpen} line={(c) => <><b>{fmtInt(c.s30)} sold</b> in 30 days · {fmtInt(c.stock)} left</>} />
        ) : (
          <Empty>Nothing sold in the last 30 days.</Empty>
        )}
      </Panel>
      <Panel title="Just in (last 30 days)" sub="Designs bought in the last 30 days and how they have started.">
        {d.arrivals.length ? (
          <Cards cards={d.arrivals} max={12} onOpen={setOpen} line={(c) => <><b>{fmtInt(c.sold)} sold</b> of {fmtInt(c.kept)} · {fmtInt(c.stock)} left</>} />
        ) : (
          <Empty>Nothing came in during the last 30 days.</Empty>
        )}
      </Panel>
      {d.stuck_designs && (
        <div id="inv-stuck" style={{ scrollMarginTop: 80 }}>
        <Panel title="Stuck stock" sub="Last lot over 30 days old, and either under 30% sold, or 10+ pieces left with no sale for 60+ days." right={
          d.stuck_designs.designs ? <button type="button" className="sl-more-btn" onClick={() => setShowOld(!showOld)}>{showOld ? "Hide" : `Show ${fmtInt(d.stuck_designs.designs)} ${d.stuck_designs.designs === 1 ? "design" : "designs"}`}</button> : undefined
        }>
          {!d.stuck_designs.designs ? <Empty>No design is stuck.</Empty> : showOld ? <StuckDesigns params={listParams(values)} single={values.vendor?.length === 1} onOpen={setOpen} onOpenId={openId} /> : <p className="inv-rest-note">Tap Show to see them: by pieces stuck, or by % sold.</p>}
        </Panel>
        </div>
      )}
      <div className="rt-grid inv-gap">
        <Panel title="What is in stock, by outfit" sub="Pieces in stock now. Click an outfit to look at it only." right={
          <div className="seg" role="group" aria-label="Show">
            <button type="button" aria-pressed={!money} onClick={() => setMoney(false)}>Pieces</button>
            <button type="button" aria-pressed={money} onClick={() => setMoney(true)}>Value</button>
          </div>
        }>
          {has(d.by_outfit) ? <HBars rowLabel={asIs} label="Stock by outfit" money={money} unit={money ? "" : "pcs"} data={money ? d.by_outfit_value : d.by_outfit} onPick={(c) => toggle("outfit", c)} picked={values.outfit} hint="Click a row to look at that outfit only." /> : <Empty>No stock.</Empty>}
        </Panel>
        <Panel title="Where the money sits" sub="Stock value (at purchase rate) by vendor. Click a vendor to look at it only.">
          {has(d.by_vendor) ? <HBars rowLabel={asIs} label="Stock value by vendor" money data={d.by_vendor} max={15} onPick={(c) => toggle("vendor", c)} picked={values.vendor} /> : <Empty>No stock.</Empty>}
        </Panel>
      </div>
      <div className="rt-grid inv-gap">
        <Panel title="How old the stock is" sub="Pieces by days since the design's last lot came in.">
          {has(d.ageing) ? <Bars label="Stock age" unit="pcs" height={230} data={d.ageing} colors={{ Pieces: "var(--accent)" }} /> : <Empty>No stock.</Empty>}
        </Panel>
        <Panel title="By price band" sub="Pieces in stock by purchase rate. Click a band to look at it only.">
          {has(d.by_band) ? <Bars label="Stock by price band" unit="pcs" height={230} data={d.by_band} colors={{ Pieces: "var(--accent)" }} onPick={(c) => toggle("band", c)} picked={values.band} /> : <Empty>No stock.</Empty>}
        </Panel>
      </div>
      <Panel title="Came in and went out, month by month" sub={`Pieces bought vs sold (net of shop returns) this year.${d.flow_partial ? " Fabric and price-band filters do not apply to this chart (Easy Trade's month totals have neither)." : ""}`}>
        {has(d.flow) ? <Bars label="Bought and sold by month" unit="pcs" height={250} data={d.flow} colors={{ Bought: "var(--series-pale)", Sold: "var(--accent)" }} /> : <Empty>No months yet.</Empty>}
      </Panel>
      <div className="rt-grid inv-gap">
        <Panel title="By range" sub="Pieces in stock by range (department). Click one to look at it only.">
          {has(d.by_dept) ? <HBars rowLabel={asIs} label="Stock by range" unit="pcs" data={d.by_dept} onPick={(c) => toggle("dept", c)} picked={values.dept} hint="Click a row to look at that range only." /> : <Empty>No stock.</Empty>}
        </Panel>
        <Panel title="By fabric" sub={`Fabric is known for about ${fabricKnown}% of designs (from the purchase sheet and design names); the rest show as Not recorded.`}>
          {has(d.by_fabric) ? <HBars rowLabel={asIs} label="Stock by fabric" unit="pcs" data={d.by_fabric} onPick={(c) => toggle("fabric", c)} picked={values.fabric} hint="Click a row to look at that fabric only." /> : <Empty>No stock.</Empty>}
        </Panel>
        <Panel title="By godown" sub={d.godown_note}>
          {d.godown.length ? <BarList label="Stock by godown" unit="pcs" items={d.godown} max={8} /> : <Empty>No godown stock.</Empty>}
        </Panel>
      </div>
      <details className="po-more">
        <summary>Stock table by outfit</summary>
        <DataTable table={d.stock_table} name="flo-wing-inventory-outfits" maxRows={30} titleCaseFirst={false} />
      </details>
      <Lightbox card={open} onClose={() => setOpen(null)} />
    </>
  );
}

/* ------------------------------------------------------------------------------------------- management */
const MIX_TABS: { key: keyof InvMgmt["mix"]; label: string; chart?: "sold_pct_by_outfit" | "sold_pct_by_fabric" | "sold_pct_by_band"; filter?: string }[] = [
  { key: "outfit", label: "Outfit", chart: "sold_pct_by_outfit", filter: "outfit" },
  { key: "fabric", label: "Fabric", chart: "sold_pct_by_fabric", filter: "fabric" },
  { key: "band", label: "Price", chart: "sold_pct_by_band", filter: "band" },
  { key: "colour", label: "Colour" },
  { key: "dept", label: "Range", filter: "dept" },
];

function StuckControls({ o, set }: { o: InvMgmt["stuck_options"]; set: (key: string, v: string[]) => void }) {
  return (
    <div className="inv-stuck-ctl">
      <div className="seg" role="group" aria-label="No sale for">
        {o.choices.map((n) => (
          <button key={n} type="button" aria-pressed={o.idle === n} onClick={() => set("idle", [String(n)])}>
            {n}+ days
          </button>
        ))}
      </div>
      <label>
        Last lot from
        <input className="field sm" type="date" value={o.from ?? ""} max={o.to ?? undefined} onChange={(e) => set("since", e.target.value ? [e.target.value] : [])} />
      </label>
      <label>
        to
        <input className="field sm" type="date" value={o.to ?? ""} min={o.from ?? undefined} onChange={(e) => set("until", e.target.value ? [e.target.value] : [])} />
      </label>
      {(o.from || o.to || o.idle !== 60) && (
        <button type="button" className="btn sm ghost" onClick={() => { set("since", []); set("until", []); set("idle", []); }}>
          Reset period
        </button>
      )}
    </div>
  );
}

function Families({ list, onOpen }: { list: InvFamily[]; onOpen: (c: InvCard) => void }) {
  return (
    <div className="inv-cards">
      {list.map((f) => (
        <article key={f.family} className="inv-card">
          <Photo card={{ photo: f.photo, code: f.family }} onOpen={() => onOpen(f.lead)} />
          <div className="inv-card-t">{f.family}</div>
          <div className="inv-card-s">{f.colours} colours · {fmtInt(f.speed)} pcs/mo</div>
          <div className="inv-card-l">
            <b className="pos">{f.left === 0 ? `sold out, ${fmtInt(f.sold)} pcs` : `${fmtInt(f.sold)} sold, ${fmtInt(f.left)} left`}</b>
          </div>
          <div className="inv-card-s" title={f.members.map((m) => `${m.colour || m.code}: ${m.sold}/${m.kept}`).join(", ")}>
            {f.members.slice(0, 4).map((m) => m.colour || "-").join(", ")}
          </div>
        </article>
      ))}
    </div>
  );
}

function Management({ d, notices, toggle, values, set }: { d: InvMgmt; notices: Notice[]; toggle: Toggle; values: Record<string, string[]>; set: (key: string, v: string[]) => void }) {
  const [open, setOpen] = useState<InvCard | null>(null);
  const [mix, setMix] = useState<(typeof MIX_TABS)[number]["key"]>("outfit");
  const tab = MIX_TABS.find((t) => t.key === mix)!;
  const chart = tab.chart ? d[tab.chart] : undefined;
  const shops = useDashboard<InvShopsData>("/inventory/shops", { vendor: values.vendor ?? [], outfit: values.outfit ?? [], fabric: values.fabric ?? [], dept: values.dept ?? [], band: values.band ?? [], month: values.month ?? [] });
  return (
    <>
      <DataNotes notices={notices} />
      <KpiStrip kpis={d.kpis} />
      <Briefing items={d.highlights} />

      <Panel id="inv-repeat" title={`Repeat these: fast movers (${fmtInt(d.repeat_count)})`}
        sub={`Sold 20+ pieces and 80%+ of what we kept, still selling (10+ in the last 30 days) and short of stock. "Top up" = two months of the design's own speed minus stock, rounded to 10. About ${fmtInt(d.repeat_topup)} pcs in all.`}>
        {d.repeat.length ? (
          <>
            {has(d.fast) && <HBars rowLabel={asIs} label="Fastest designs (pieces a month)" unit="pcs/mo" data={d.fast} max={15} />}
            <DesignRows name="Designs to repeat" rows={d.repeat} onOpen={setOpen} cols={[
              { label: "Rate", cell: (r) => inr(r.rate), num: true },
              { label: "Sold", cell: (r) => fmtInt(r.sold), num: true },
              { label: "Speed", cell: (r) => `${Math.round(r.speed)}/mo`, num: true },
              { label: "Last 90 days", cell: (r) => fmtInt(r.s90), num: true },
              { label: "Shops", cell: (r) => r.shops, num: true },
              { label: "In stock", cell: (r) => fmtInt(r.stock), num: true },
              { label: "Top up", cell: (r) => <b>{fmtInt(r.topup ?? 0)} pcs</b>, num: true },
            ]} />
          </>
        ) : (
          <Empty>No design is selling fast with little left.</Empty>
        )}
      </Panel>

      <Panel title="Best design families" sub="One design in its colours, sold 60%+ and still moving. The photo is the best-selling colour.">
        {d.families.length ? <Families list={d.families} onOpen={setOpen} /> : <Empty>No family has sold enough yet.</Empty>}
      </Panel>

      {d.slow_band && (
        <Panel title={`The slowest price band: Rs ${d.slow_band.band}`} sub={`It sold ${d.slow_band.sold_pct.toFixed(0)}% of what we kept against ${d.slow_band.best_pct.toFixed(0)}% for Rs ${d.slow_band.best_band}, and holds ${inr(d.slow_band.value)} of our stock. The designs with the most money left in it:`}>
          {d.slow_band.cards.length ? (
            <Cards cards={d.slow_band.cards} max={d.slow_band.cards.length} onOpen={setOpen} line={(c) => <><b>{fmtInt(c.stock)} pcs left</b> · {c.idle} days idle · {inr(c.value)}</>} />
          ) : (
            <Empty>No stock in this band.</Empty>
          )}
        </Panel>
      )}

      <Panel id="inv-stuck" title={`What is stuck (${fmtInt(d.stuck_count)} designs, ${fmtInt(d.stuck_pcs)} pcs, ${inr(d.stuck_value)})`}
        sub={`${d.stuck_options.min_left}+ pieces left and no sale for the period picked (never sold: counted from when it came in). Narrow it to lots that came in between two dates.`}>
        <StuckControls o={d.stuck_options} set={set} />
        {d.stuck.length ? (
          <>
            <div className="rt-grid inv-gap">
              <div>
                <div className="inv-sub">Money stuck by days without a sale</div>
                {has(d.stuck_by_idle) ? <Bars label="Stuck value by idle days" money height={200} data={d.stuck_by_idle} colors={{ Value: "var(--neg)" }} /> : null}
              </div>
              <div>
                <div className="inv-sub">By vendor (click to look at one)</div>
                <HBars rowLabel={asIs} label="Stuck value by vendor" money data={d.stuck_by_vendor} max={8} colors={{ Value: "var(--neg)" }} onPick={(c) => toggle("vendor", c)} picked={values.vendor} />
              </div>
              <div>
                <div className="inv-sub">By outfit</div>
                <HBars rowLabel={asIs} label="Stuck value by outfit" money data={d.stuck_by_outfit} max={8} colors={{ Value: "var(--neg)" }} onPick={(c) => toggle("outfit", c)} picked={values.outfit} hint="Click a row to look at that outfit only." />
              </div>
            </div>
            <DesignRows name="Stuck designs" rows={d.stuck} onOpen={setOpen} cols={[
              { label: "Rate", cell: (r) => inr(r.rate), num: true },
              { label: "Bought", cell: (r) => fmtInt(r.bought), num: true },
              { label: "Sold", cell: (r) => fmtInt(r.sold), num: true },
              { label: "Sold %", cell: (r) => <Tone v={r.sold_pct} good={70} bad={40} />, num: true },
              { label: "Left", cell: (r) => fmtInt(r.stock), num: true },
              { label: "Value stuck", cell: (r) => inr(r.value), num: true },
              { label: "No sale for", cell: (r) => `${r.idle} days`, num: true },
              { label: "Last lot", cell: (r) => r.last_in ?? "-" },
            ]} />
            {d.stuck_count > d.stuck.length && <p className="wrong-note">The {d.stuck.length} with the most money stuck are listed; the PDF report has the same order.</p>}
          </>
        ) : (
          <Empty>Nothing is stuck for this period.</Empty>
        )}
      </Panel>

      <Panel title="What sells: outfit, fabric, price, colour" sub="Sold % = pieces sold out of pieces kept. Speed = pieces a typical design in the group sells a month."
        right={
          <div className="seg" role="group" aria-label="Break down by">
            {MIX_TABS.map((t) => (
              <button key={t.key} type="button" aria-pressed={mix === t.key} onClick={() => setMix(t.key)}>
                {t.label}
              </button>
            ))}
          </div>
        }>
        {chart && has(chart) && (
          <Bars label={`Sold % by ${tab.label.toLowerCase()}`} unit="%" height={220} data={chart} colors={{ "Sold %": "var(--accent)" }}
            onPick={tab.filter ? (c) => toggle(tab.filter!, c) : undefined} picked={tab.filter ? values[tab.filter] : undefined} />
        )}
        <DataTable table={d.mix[mix]} name={`flo-wing-inventory-${mix}`} maxRows={20} titleCaseFirst={false} />
      </Panel>

      <div className="rt-grid inv-gap">
        <Panel title="Bought vs sold, month by month (Rs)" sub="Purchases and sales this year, at Easy Trade's amounts.">
          {has(d.trend) ? (
            <Lines label="Bought and sold value by month" money height={240} categories={d.trend.categories}
              series={d.trend.series.map((s, i) => ({ name: s.name, values: s.values, fill: i === 1 }))} />
          ) : (
            <Empty>No months yet.</Empty>
          )}
        </Panel>
        <Panel title="Speed by outfit" sub="Pieces sold a month, all designs of the outfit together.">
          {has(d.speed_by_outfit) ? <HBars rowLabel={asIs} label="Speed by outfit" unit="pcs/mo" data={d.speed_by_outfit} onPick={(c) => toggle("outfit", c)} picked={values.outfit} hint="Click a row to look at that outfit only." /> : <Empty>Nothing sold yet.</Empty>}
        </Panel>
      </div>

      <Panel title={`Designs that come back (${fmtInt(d.returns_count)})`} sub="A fifth or more of the lot came back: sent back to the vendor plus returned by shops. Take these only with an exchange promise.">
        {d.returns.length ? (
          <DesignRows name="Designs that come back" rows={d.returns} onOpen={setOpen} max={10} cols={[
            { label: "Bought", cell: (r) => fmtInt(r.bought), num: true },
            { label: "Sent back", cell: (r) => fmtInt(r.sent_back), num: true },
            { label: "Shop returns", cell: (r) => fmtInt(r.returned), num: true },
            { label: "Total back", cell: (r) => <Tone v={r.back_pct} good={10} bad={20} low />, num: true },
            { label: "Shops", cell: (r) => r.shops, num: true },
            { label: "In stock", cell: (r) => fmtInt(r.stock), num: true },
          ]} />
        ) : (
          <Empty>No design had a fifth or more of the lot come back.</Empty>
        )}
      </Panel>

      <Panel title="Vendors" sub="How each vendor's designs sell, come back and sit in stock.">
        <DataTable table={d.vendors} name="flo-wing-inventory-vendors" maxRows={15} titleCaseFirst={false} />
      </Panel>
      <Panel title="Who buys" sub="The shops that bought the most of these designs this year.">
        {shops.isLoading ? <Empty>Loading the shops...</Empty> : shops.data?.shops?.length ? (
          <div className="vt">
            <div className="vt-head" style={{ gridTemplateColumns: "minmax(0,2.4fr) repeat(5, minmax(0,1fr))" }}>
              <span>Shop</span><span className="r">Pieces</span><span className="r">Value</span><span className="r">Designs</span><span className="r">Last bought</span><span className="r">Returned</span>
            </div>
            {shops.data.shops.map((s) => (
              <div key={s.shop} className="vt-line" style={{ gridTemplateColumns: "minmax(0,2.4fr) repeat(5, minmax(0,1fr))", cursor: "default" }}>
                <span className="vt-name"><b>{s.shop}</b></span>
                <span className="r">{fmtInt(s.pcs)}</span><span className="r">{inr(s.value)}</span><span className="r">{fmtInt(s.designs)}</span><span className="r">{s.last_bought}</span><span className="r">{fmtInt(s.returned)}</span>
              </div>
            ))}
          </div>
        ) : (
          <Empty>Shop figures are not available right now.</Empty>
        )}
      </Panel>
      {d.rules?.length > 0 && (
        <Panel title="Rules to remember" sub="How the numbers on this page are worked out.">
          <div className="inv-rules">
            {d.rules.map((r) => <div key={r.title}><b>{r.title}</b><p>{r.text}</p></div>)}
          </div>
        </Panel>
      )}
      <Lightbox card={open} onClose={() => setOpen(null)} />
    </>
  );
}

/* ------------------------------------------------------------------------------------------- page */
export default function Inventory() {
  const [view, setView] = useState<View>(remembered);
  const { values, set, reset, active } = useFilters(INVENTORY_KEYS);
  const q = useDashboard<InventoryData>("/inventory", inventoryParams(values));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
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
  const report = async () => {
    setBusy(true);
    setErr(null);
    try {
      await download("/inventory/report.pdf", inventoryParams(values), "Inventory_report.pdf");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const filterCount = ["vendor", "city", "outfit", "fabric", "dept", "band", "month"].reduce((n, k) => n + (values[k]?.length ? 1 : 0), 0);
  return (
    <div className="page inv-page">
      <PageState q={q}>
        {(d) => (
          <>
            <div className="page-head">
              <div>
                <h1>Inventory report</h1>
                <p className="lede">
                  {view === "ops"
                    ? "Live stock from Easy Trade: how much we hold, in what, from whom, and how old it is."
                    : "Live from Easy Trade: what to repeat, what is stuck, and what sells by outfit, fabric, price and colour."}
                </p>
              </div>
              <div className="stamp" title="When the stock was last read from Easy Trade (India time). It is re-read every half hour in working hours.">
                Easy Trade read at {clockIST(d.meta.synced_at)}
                {d.meta.stale && <span className="demo"> · updating</span>}
              </div>
            </div>
            <div className="inv-bar">
              <div className="seg" role="group" aria-label="View">
                <button type="button" aria-pressed={view === "ops"} onClick={() => pick("ops")}>
                  Operations
                </button>
                <button type="button" aria-pressed={view === "mgmt"} onClick={() => pick("mgmt")}>
                  Management
                </button>
              </div>
              <button type="button" className="btn primary" onClick={report} disabled={busy} aria-describedby="inv-report-hint">
                <Download aria-hidden="true" />
                {busy ? "Making the report…" : "Download report"}
              </button>
            </div>
            <span id="inv-report-hint" hidden>A PDF of what to buy and what to skip, for the filters picked here.</span>
            {err && <p className="inv-err" role="alert">{err}</p>}
            <FilterBar active={filterCount} onReset={() => { reset(); }}>
              <MultiSelect label="Month" options={d.options.month ?? []} value={values.month} onChange={(v) => set("month", v)} pretty={asIs} />
              <MultiSelect label="City" options={d.options.city ?? []} value={values.city} onChange={(v) => set("city", v)} pretty={asIs} />
              <MultiSelect label="Vendor" options={d.options.vendor ?? []} value={values.vendor} onChange={(v) => set("vendor", v)} pretty={asIs} />
              <MultiSelect label="Outfit" options={d.options.outfit ?? []} value={values.outfit} onChange={(v) => set("outfit", v)} pretty={asIs} />
              <MultiSelect label="Fabric" options={d.options.fabric ?? []} value={values.fabric} onChange={(v) => set("fabric", v)} pretty={asIs} />
              <MultiSelect label="Range" options={d.options.dept ?? []} value={values.dept} onChange={(v) => set("dept", v)} pretty={asIs} />
              <MultiSelect label="Price band" options={d.options.band ?? []} value={values.band} onChange={(v) => set("band", v)} pretty={asIs} />
            </FilterBar>
            {d.loaded && (
              <p className="wrong-note">
                {filterCount > 0
                  ? `${fmtInt(d.loaded.shown)} of ${fmtInt(d.loaded.designs)} designs match your filters.`
                  : `${fmtInt(d.loaded.in_stock)} designs in stock, out of ${fmtInt(d.loaded.designs)} that moved this year (stock as of ${d.loaded.as_of}).`}
                {active > filterCount && view === "ops" && " The stuck period you picked applies on Management."}
              </p>
            )}
            {d.month && <MonthReport m={d.month} />}
            {view === "ops" ? (
              <Operations d={d.ops} notices={d.notices} toggle={toggle} values={values} fabricKnown={d.loaded?.fabric_known_pct ?? 0} />
            ) : (
              <Management d={d.mgmt} notices={d.notices} toggle={toggle} values={values} set={set} />
            )}
          </>
        )}
      </PageState>
    </div>
  );
}
