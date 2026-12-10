import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useDashboard } from "../api/hooks";
import type { Action, BillsData, EnquiriesData, HomeData, PoOverview, PoTrackerData, PurchaseData } from "../api/types";
import { fmtKpi } from "../lib/format";
import { Notices, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";


type Stat = { label: string; value: string; hint?: string };

/** One card per sheet: a headline status, three numbers, and a link to its page. New sheets add one card. */
function SheetCard({ title, dept, to, tone, line, stats, scroll }: { title: string; dept: string; to: string; tone: "good" | "warn" | "bad"; line: string; stats: Stat[]; scroll?: boolean }) {
  return (
    <Link to={to} className={`sheet-card ${tone}`}>
      <div className="sc-top">
        <span className="sc-dept">{dept}</span>
        <ChevronRight aria-hidden="true" />
      </div>
      <div className="sc-title">{title}</div>
      <div className="sc-line">
        <span className="dot" aria-hidden="true" />
        {line}
      </div>
      <dl className={`sc-stats${scroll ? " scroll" : ""}`}>
        {stats.map((x) => (
          <div key={x.label}>
            <dt>{x.label}</dt>
            <dd className="num">{x.value}</dd>
            {x.hint && <dd className="sc-hint">{x.hint}</dd>}
          </div>
        ))}
      </dl>
    </Link>
  );
}

const cr = (v: number) => (v >= 1e7 ? `₹${(v / 1e7).toFixed(2)} Cr` : v >= 1e5 ? `₹${(v / 1e5).toFixed(1)} lakh` : `₹${Math.round(v / 1e3)}k`);
const num = (v: number) => Math.round(v).toLocaleString("en-IN");

const kv = (k: { value: number | string | null; format: never } | undefined) => {
  if (!k) return "—";
  const f = fmtKpi(k.value, k.format);
  return `${f.value}${f.unit ? ` ${f.unit}` : ""}`;
};

function actionLink(a: Action): string {
  const q = new URLSearchParams();
  if (a.stage === "Payments") {
    q.set("owner", a.who);
    return `/payments?${q}`;
  }
  if (a.stage === "Enquiries") return "/enquiries";
  if (a.stage === "Sales") q.set("sales_person", a.who);
  else q.set("stage", a.stage);
  return `/orders?${q}`;
}

const AREA = (a: Action) => (a.stage === "Payments" ? "SO follow-up" : a.stage === "Enquiries" ? "Enquiries" : "Orders");
const SHOWN = 5;

function ActionLine({ a }: { a: Action }) {
  return (
    <li>
      <Link to={actionLink(a)} className={`action ${a.tone}`}>
        <span className="dot" aria-label={a.tone === "bad" ? "Late" : a.tone === "warn" ? "Needs a look" : "On time"} />
        <span className="who">{a.who}</span>
        <span className="what">{a.what}</span>
        <span className="old">{a.oldest_days > 0 && a.tone !== "good" ? `oldest ${a.oldest_days} days` : ""}</span>
        <ChevronRight aria-hidden="true" />
      </Link>
    </li>
  );
}

/** Who must act, grouped by area (worst area first), five lines each; the rest sit behind "Show all". Green lines
 *  confirm a stage owner is clear. */
function ActionList({ items }: { items: Action[] }) {
  const [all, setAll] = useState<Record<string, boolean>>({});
  const rank = { bad: 0, warn: 1, good: 2 } as const;
  const areas = new Map<string, Action[]>();
  for (const a of items) areas.set(AREA(a), [...(areas.get(AREA(a)) ?? []), a]);
  const order = [...areas.entries()].sort((x, y) => Math.min(...x[1].map((a) => rank[a.tone])) - Math.min(...y[1].map((a) => rank[a.tone])));
  return (
    <div className="action-areas">
      {order.map(([area, rows]) => {
        const need = rows.filter((a) => a.tone !== "good").length;
        const shown = all[area] ? rows : rows.slice(0, SHOWN);
        return (
          <section key={area}>
            <h3 className="action-area">
              {area} <span>{need === 0 ? "all clear" : `${need} to act on`}</span>
            </h3>
            <ul className="actions">
              {shown.map((a, i) => <ActionLine key={`${a.who}-${a.stage}-${i}`} a={a} />)}
            </ul>
            {rows.length > SHOWN && (
              <button type="button" className="show-all" onClick={() => setAll({ ...all, [area]: !all[area] })}>
                {all[area] ? "Show fewer" : `Show all ${rows.length}`}
              </button>
            )}
          </section>
        );
      })}
    </div>
  );
}

export default function Home() {
  const q = useDashboard<HomeData>("/home", {});
  const pay = useDashboard<PoOverview>("/po", {});
  const enq = useDashboard<EnquiriesData>("/enquiries", {});
  const pot = useDashboard<PoTrackerData>("/po-tracker", {});
  const bills = useDashboard<BillsData>("/bills-no-po", {});
  const buy = useDashboard<PurchaseData>("/purchase", {});
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const c = d.close;
          const orderTone = c.backlog > 0 || (c.after_cutoff && c.pending > 0) ? "bad" : c.pending > 0 ? "warn" : "good";
          const late = d.kpis.find((k) => k.id === "late");
          const pk = (id: string) => pay.data?.kpis.find((k) => k.id === id);
          const late7 = Number(pk("late")?.value ?? 0);
          const ek = (id: string) => enq.data?.kpis.find((k) => k.id === id);
          const notPicked = Number(ek("notpicked")?.value ?? 0);
          const oldEnq = Number(ek("old")?.value ?? 0);
          const noFollow = Number(ek("nofollow")?.value ?? 0);
          return (
            <>
              <PageHead title="Today" lede="Every sheet at a glance. Tap a card to see what is behind it." meta={d.meta} />
              <Notices items={d.notices} />
              <div className="sheet-cards">
                <SheetCard
                  dept="CRM"
                  title="Orders"
                  to="/orders"
                  tone={orderTone}
                  line={c.pending === 0 && c.backlog === 0 ? "All bills done" : c.backlog > 0 ? `${c.backlog} left from earlier days` : `${c.pending} still to do today`}
                  stats={[
                    { label: "Done today", value: `${c.done} of ${c.received}` },
                    { label: "Earlier days", value: c.backlog === 0 ? "none" : String(c.backlog) },
                    { label: "Late", value: kv(late as never) },
                  ]}
                />
                {pay.data && (
                  <SheetCard
                    dept="CRM"
                    title="SO follow-up"
                    to="/payments"
                    tone={late7 > 0 ? "bad" : Number(pk("soon")?.value ?? 0) > 0 ? "warn" : "good"}
                    line={late7 > 0 ? `${late7} POs overdue for payment` : "No PO is overdue"}
                    scroll
                    stats={[
                      { label: "Open POs", value: kv(pk("open") as never), hint: pk("open")?.hint },
                      { label: "Due in 7 days", value: kv(pk("soon") as never), hint: pk("soon")?.hint },
                      { label: "Overdue", value: kv(pk("late") as never), hint: pk("late")?.hint },
                      { label: "Past 10-day limit", value: kv(pk("past") as never), hint: pk("past")?.hint },
                      { label: "Paid today", value: kv(pk("paid_today") as never), hint: pk("paid_today")?.hint },
                    ]}
                  />
                )}
                {enq.data && (
                  <SheetCard
                    dept="CRM"
                    title="Enquiries"
                    to="/enquiries"
                    tone={oldEnq > 0 ? "bad" : notPicked > 0 ? "warn" : "good"}
                    line={notPicked + oldEnq > 0 ? [notPicked > 0 ? `${notPicked} not picked up` : "", oldEnq > 0 ? `${oldEnq} open over 30 days` : ""].filter(Boolean).join(" · ") : "Every enquiry is picked up"}
                    stats={[
                      { label: "Today", value: kv(ek("today") as never) },
                      { label: "Open now", value: kv(ek("open") as never) },
                      { label: "No follow-up written", value: String(noFollow) },
                    ]}
                  />
                )}
                {pot.data && pot.data.loaded && (() => {
                  const k = (id: string) => pot.data!.ops.kpis.find((x) => x.id === id);
                  const lateN = Number(k("overdue")?.value ?? 0);
                  const check = pot.data!.ops.exceptions_by_vendor.reduce((a, v) => a + v.count, 0);
                  return (
                    <SheetCard
                      dept="Merchandise"
                      title="PO tracker"
                      to="/po-tracker"
                      tone={lateN > 0 ? "bad" : check > 0 || Number(k("soon")?.value ?? 0) > 0 ? "warn" : "good"}
                      line={lateN > 0 ? `${lateN} POs are late` : "No PO is late"}
                      stats={[
                        { label: "Late POs", value: kv(k("overdue") as never), hint: k("overdue")?.hint },
                        { label: "Due in 7 days", value: kv(k("soon") as never), hint: k("soon")?.hint },
                        { label: "Needs checking", value: check === 0 ? "none" : `${num(check)} lines` },
                      ]}
                    />
                  );
                })()}
                {bills.data && bills.data.loaded && (() => {
                  const t = bills.data!.ops.tiles;
                  const tone = t.nopo.bills > 0 ? "bad" : t.link.bills > 0 ? "warn" : "good";
                  return (
                    <SheetCard
                      dept="Merchandise"
                      title="Bills without PO"
                      to="/bills-no-po"
                      tone={tone}
                      line={t.link.bills + t.nopo.bills === 0 ? "Every bill is on a PO" : `${num(t.link.bills)} to link, ${num(t.nopo.bills)} with no PO`}
                      stats={[
                        { label: "PO exists, link it", value: `${num(t.link.bills)} bills`, hint: cr(t.link.value) },
                        { label: "No PO found", value: `${num(t.nopo.bills)} bills`, hint: cr(t.nopo.value) },
                      ]}
                    />
                  );
                })()}
                {buy.data && buy.data.loaded && (() => {
                  const s = buy.data!.summary;
                  const pct = s.total.value ? Math.round((s.with.value / s.total.value) * 100) : 0;
                  return (
                    <SheetCard
                      dept="Merchandise"
                      title="Purchase tracker"
                      to="/purchase"
                      tone={pct >= 80 ? "good" : pct >= 40 ? "warn" : "bad"}
                      line={`${pct}% of what we bought is on a PO`}
                      stats={[
                        { label: "Bought", value: cr(s.total.value), hint: `${num(s.total.pcs)} pcs` },
                        { label: "Without PO", value: cr(s.link.value + s.no.value), hint: `${num(s.link.pcs + s.no.pcs)} pcs` },
                      ]}
                    />
                  );
                })()}
              </div>
              <Panel title="Needs action" sub="Who must act, by area. Tap a line to see what is behind it.">
                <ActionList items={d.actions} />
              </Panel>
            </>
          );
        }}
      </PageState>
    </div>
  );
}
