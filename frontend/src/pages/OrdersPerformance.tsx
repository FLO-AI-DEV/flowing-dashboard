import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { PerfCard, PerformanceData, TableData } from "../api/types";
import { DataTable } from "../components/DataTable";
import { SendPanel, useNudgeWho } from "../components/SendPanel";
import { Empty, Panel } from "../components/ui";
import { PageState } from "./common";

const fmt = (n: number) => n.toLocaleString("en-IN");

function Card({ c, on, onPick }: { c: PerfCard; on: boolean; onPick: (k: string) => void }) {
  const body = (
    <>
      <b className="num">
        {fmt(c.value)}
        {c.of !== undefined && <small> of {fmt(c.of)}</small>}
      </b>
      <span>{c.label}</span>
      {c.hint && <em>{c.hint}</em>}
    </>
  );
  const cls = `perf-card tone-${c.tone ?? "plain"}${on ? " is-set" : ""}`;
  return (
    <button type="button" className={cls} aria-pressed={on} onClick={() => onPick(c.pick)}>
      {body}
    </button>
  );
}

/** Keeps only the rows tagged with `tag` (the card that was tapped). */
function onlyTagged(t: PerformanceData["orders"], tag: string): TableData {
  const keep = t.tags.map((x) => x.includes(tag));
  return { ...t, rows: t.rows.filter((_, i) => keep[i]), meta: t.meta.filter((_, i) => keep[i]) };
}

/** The order sheet's KPI page inside the Orders tab. Every card is "done of total"; tapping one lists the orders behind
 *  it right underneath, with the message for the person who handles that step (Mona, the PO team or the billing team). */
export function OrdersPerformance() {
  const [period, setPeriod] = useState("today");
  const [channel, setChannel] = useState("");
  const [pick, setPick] = useState("waiting");
  const q = useDashboard<PerformanceData>("/orders/performance", { period, channel: channel ? [channel] : [] });
  const who = useNudgeWho();
  const toggle = (k: string) => setPick((p) => (p === k ? "waiting" : k));
  return (
    <PageState q={q}>
      {(d) => {
        const chosen = d.cards.find((c) => c.pick === pick);
        const rows = onlyTagged(d.orders, pick === "all" ? "all" : pick);
        const names = chosen?.cause && who.data?.enabled ? who.data.who[chosen.cause] ?? [] : [];
        const execs: [string, TableData][] = [["PO executives", d.po_exec], ["Billing executives", d.bill_exec], ["Order pickers", d.pickers]];
        return (
          <>
            <Panel
              title="Order sheet KPIs"
              sub={`${d.window.start} to ${d.window.end} · ${d.window.days} day${d.window.days === 1 ? "" : "s"}. Each card shows done of total. Tap a card to see its orders.`}
              right={
                <div className="perf-filters" role="group" aria-label="Period and sale type">
                  {d.periods.map((p) => (
                    <button key={p.key} type="button" className={`fbtn${period === p.key ? " is-set" : ""}`} aria-pressed={period === p.key} onClick={() => setPeriod(p.key)}>
                      <span className="k">{p.label}</span>
                    </button>
                  ))}
                  {["", ...(d.options.channel ?? [])].map((c) => (
                    <button key={c || "all"} type="button" className={`fbtn${channel === c ? " is-set" : ""}`} aria-pressed={channel === c} onClick={() => setChannel(c)}>
                      <span className="k">{c || "All sales"}</span>
                    </button>
                  ))}
                </div>
              }
            >
              <div className="perf-cards">
                {d.cards.map((c) => <Card key={c.id} c={c} on={pick === c.pick} onPick={toggle} />)}
              </div>
            </Panel>
            <Panel
              title={chosen ? `${chosen.list ?? chosen.label}: ${rows.rows.length} order${rows.rows.length === 1 ? "" : "s"}` : `Still waiting: ${rows.rows.length} order${rows.rows.length === 1 ? "" : "s"}`}
              sub={chosen ? chosen.hint : "Every order in this period that is not done yet. Tap a card above to narrow it."}
              flush
            >
              {names.length > 0 && (
                <div className="perf-send">
                  <SendPanel cause={chosen!.cause!} names={names} testMode={!!who.data?.test_mode} startScope={period === "today" ? "today" : "week"} />
                </div>
              )}
              {rows.rows.length ? <DataTable table={rows} name="flo-wing-orders-kpi" maxRows={20} titleCaseFirst={false} /> : <Empty title="Nothing here">Every order behind this card is done.</Empty>}
            </Panel>
            <Panel title="Sales person KRA" sub={d.sales.note ?? undefined} flush>
              {d.sales.rows.length ? <DataTable table={d.sales} name="flo-wing-sales-kra" maxRows={30} titleCaseFirst={false} /> : <Empty title="No orders in this period">Pick a longer period.</Empty>}
            </Panel>
            <div className="perf-execs">
              {execs.filter(([, t]) => t.rows.length).map(([title, t]) => (
                <Panel key={title} title={title} flush>
                  <DataTable table={t} name={`flo-wing-${title.toLowerCase().replace(/\s+/g, "-")}`} maxRows={10} titleCaseFirst={false} />
                </Panel>
              ))}
            </div>
          </>
        );
      }}
    </PageState>
  );
}
