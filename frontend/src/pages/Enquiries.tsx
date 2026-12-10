import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { EnquiryPerformance, PerfCard, TableData } from "../api/types";
import { DataTable } from "../components/DataTable";
import { SendPanel, useNudgeWho } from "../components/SendPanel";
import { Empty, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";

const fmt = (n: number) => n.toLocaleString("en-IN");

function Card({ c, on, onPick }: { c: PerfCard; on: boolean; onPick: (k: string) => void }) {
  return (
    <button type="button" className={`perf-card tone-${c.tone ?? "plain"}${on ? " is-set" : ""}`} aria-pressed={on} onClick={() => onPick(c.pick)}>
      <b className="num">
        {fmt(c.value)}
        {c.of !== undefined && <small> of {fmt(c.of)}</small>}
      </b>
      <span>{c.label}</span>
      {c.hint && <em>{c.hint}</em>}
    </button>
  );
}

/** Keeps only the rows tagged with the tapped card and, when a sheet tab is chosen, only that tab's rows. */
function pickRows(t: EnquiryPerformance["list"], tag: string, tab: string): TableData {
  const src = t.columns.findIndex((c) => c.key === "Source");
  const keep = t.rows.map((r, i) => t.tags[i].includes(tag) && (!tab || r[src] === tab));
  return { ...t, rows: t.rows.filter((_, i) => keep[i]), meta: t.meta.filter((_, i) => keep[i]) };
}

/** Customer-care enquiries, laid out like the Orders page: cards that read "done of total", the list behind the card you
 *  tap, then one line per sheet tab and per topic. */
export default function Enquiries() {
  const [period, setPeriod] = useState("today");
  const [pick, setPick] = useState("open");
  const [tab, setTab] = useState("");
  const q = useDashboard<EnquiryPerformance>("/enquiries/performance", { period });
  const who = useNudgeWho();
  const toggle = (k: string) => setPick((p) => (p === k ? "open" : k));
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const chosen = d.cards.find((c) => c.pick === pick);
          const rows = pickRows(d.list, pick, tab);
          const tabs = d.tabs ? d.tabs.rows.map((r) => String(r[0])) : [];
          const names = chosen?.group && !tab && who.data?.enabled ? who.data.who["enquiry"] ?? [] : [];
          return (
            <>
              <PageHead title="Enquiries" lede="What customers asked about, and what is still open. Each card shows done of total. Tap a card to see its enquiries." meta={d.meta} />
              <Panel
                title="Enquiry sheet KPIs"
                sub={`${d.window.start} to ${d.window.end} · ${d.window.days} day${d.window.days === 1 ? "" : "s"}. The first three cards follow the period; the other three are how things stand right now.`}
                right={
                  <div className="perf-filters" role="group" aria-label="Period">
                    {d.periods.map((p) => (
                      <button key={p.key} type="button" className={`fbtn${period === p.key ? " is-set" : ""}`} aria-pressed={period === p.key} onClick={() => setPeriod(p.key)}>
                        <span className="k">{p.label}</span>
                      </button>
                    ))}
                  </div>
                }
              >
                <div className="perf-cards three">
                  {d.cards.map((c) => <Card key={c.id} c={c} on={pick === c.pick} onPick={toggle} />)}
                </div>
              </Panel>
              <Panel
                title={`${chosen?.list ?? chosen?.label ?? "Enquiries"}: ${rows.rows.length} enquir${rows.rows.length === 1 ? "y" : "ies"}`}
                sub={chosen?.hint}
                right={
                  tabs.length > 1 ? (
                    <div className="perf-filters" role="group" aria-label="Sheet tab">
                      {["", ...tabs].map((t) => (
                        <button key={t || "all"} type="button" className={`fbtn${tab === t ? " is-set" : ""}`} aria-pressed={tab === t} onClick={() => setTab(t)}>
                          <span className="k">{t || "All tabs"}</span>
                        </button>
                      ))}
                    </div>
                  ) : undefined
                }
                flush
              >
                {names.length > 0 && (
                  <div className="perf-send">
                    <SendPanel cause="enquiry" group={chosen!.group} noun="enquiry" names={names} testMode={!!who.data?.test_mode} startScope={chosen!.group === "v-old" ? "older" : "week"} />
                  </div>
                )}
                {rows.rows.length ? <DataTable table={rows} name="flo-wing-enquiries" maxRows={20} titleCaseFirst={false} /> : <Empty title="Nothing here">Every enquiry behind this card is done.</Empty>}
              </Panel>
              {d.tabs && (
                <Panel title="By sheet tab" sub="Received and solved follow the period above; the rest is open right now." flush>
                  <DataTable table={d.tabs} name="flo-wing-enquiries-tabs" maxRows={10} titleCaseFirst={false} />
                </Panel>
              )}
              {d.topics && (
                <Panel
                  title="Open, by topic"
                  sub={d.uncategorised > 0 ? `${d.uncategorised} open enquiries have no category written in the sheet, so they sit under “Not categorised yet”.` : "The CATEGORY written in the sheet."}
                  flush
                >
                  <DataTable table={d.topics} name="flo-wing-enquiries-topics" maxRows={12} titleCaseFirst={false} />
                </Panel>
              )}
            </>
          );
        }}
      </PageState>
    </div>
  );
}
