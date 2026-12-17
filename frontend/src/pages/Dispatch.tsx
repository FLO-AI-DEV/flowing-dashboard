import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { DispatchData } from "../api/types";
import { Bars } from "../components/charts/Bars";
import { HBars } from "../components/charts/HBars";
import { ChaseBoard, Fold, SpeedBar, useFolds, useView, ViewSwitch } from "../components/Chase";
import { DataNotes } from "../components/Briefing";
import { DataTable } from "../components/DataTable";
import { Empty, KpiStrip, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";

const COLORS = { Dispatched: "var(--accent)", "Pending dispatch": "var(--neg)" };
const SPEED_COLORS = { "Same day": "var(--accent)", "Next day": "#e8b04a", "2+ days": "#c0392b" };
const FOLD_OF: Record<string, string> = { created: "months", dispatched: "months", pending_dispatch: "months", bilty_received: "transports", pending_bilty: "transports" };
const PERIODS: [string, string][] = [["today", "Today"], ["yesterday", "Yesterday"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["all", "All since October"]];
const asIs = (s: string) => s;
const has = (c?: { categories: string[] }) => !!c && c.categories.length > 0;

export default function Dispatch() {
  const [view, setView] = useView("flowing-dispatch-view");
  // Operations shows the current picture (no filter); management looks at a month (the newest unless chosen).
  const [mgmtMonth, setMgmtMonth] = useState("");
  const [period, setPeriod] = useState("7d");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [picked, setPicked] = useState("");
  const month = view === "ops" ? period : mgmtMonth;
  const q = useDashboard<DispatchData>("/logistics/dispatch", { month });
  const folds = useFolds();
  const pickMonth = (m: string) => setMgmtMonth(m);
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const { ops, mgmt } = d;
          const sp = ops.speed;
          const charts: Partial<typeof mgmt.charts> = mgmt.charts ?? {};   // an older cached reply has none
          const options = d.months_options;
          const current = d.month;
          const pills = (items: { key: string; label: string }[], cur: string, set: (k: string) => void, aria: string) => (
            <div className="cause-periods" role="group" aria-label={aria}>
              {items.map((m) => (
                <button key={m.key} type="button" className={`fbtn${cur === m.key ? " is-set" : ""}`} aria-pressed={cur === m.key} onClick={() => set(m.key)}>
                  <span className="k">{m.label}</span>
                </button>
              ))}
            </div>
          );
          const picker = options.length > 0 && pills(options, current, pickMonth, "Month");
          const setP = (k: string) => { setPicked(""); setPeriod(k); };
          const monthKeys = (d.history_months ?? []).map((m) => m.key);
          const range = from && to && from <= to ? `${from}_${to}` : "";
          const periodPick = (
            <div className="cause-periods" role="group" aria-label="Period" style={{ alignItems: "center" }}>
              {PERIODS.map(([key, label]) => (
                <button key={key} type="button" className={`fbtn${period === key ? " is-set" : ""}`} aria-pressed={period === key} onClick={() => setP(key)}><span className="k">{label}</span></button>
              ))}
              <select aria-label="Month" className={`fbtn${monthKeys.includes(period) ? " is-set" : ""}`} value={monthKeys.includes(period) ? period : ""} onChange={(e) => e.target.value && setP(e.target.value)} style={{ width: "auto", padding: "0 10px" }}>
                <option value="">Month…</option>
                {(d.history_months ?? []).map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
              </select>
              <span className="sub" style={{ fontSize: 13 }}>From</span>
              <input type="date" aria-label="From date" value={from} onChange={(e) => { setFrom(e.target.value); if (e.target.value && to && e.target.value <= to) setP(`${e.target.value}_${to}`); }} className="fbtn" style={{ width: "auto", padding: "0 8px" }} />
              <span className="sub" style={{ fontSize: 13 }}>to</span>
              <input type="date" aria-label="To date" value={to} onChange={(e) => { setTo(e.target.value); if (from && e.target.value && from <= e.target.value) setP(`${from}_${e.target.value}`); }} className="fbtn" style={{ width: "auto", padding: "0 8px" }} />
              {range && period !== range && <button type="button" className="fbtn" onClick={() => setP(range)}><span className="k">Apply dates</span></button>}
            </div>
          );
          return (
            <>
              <PageHead
                title="Dispatch & bilty"
                lede={view === "ops"
                  ? "The current picture: which transporters to chase for bills not sent and bilty not returned, and how far the bills have got."
                  : "How the month went: bills, dispatch speed, and how well each transporter returns its bilty."}
                meta={d.meta}
              />
              <ViewSwitch view={view} onView={(v) => { setPicked(""); setView(v); }} />
              <DataNotes notices={d.notices} />
              {view === "mgmt" && picker}
              {view === "ops" ? (
                <>
                  {d.funnel?.handover && d.funnel.handover.length > 0 && (
                    <div className="sub" role="status" style={{ display: "flex", flexWrap: "wrap", gap: "4px 22px", alignItems: "baseline", padding: "10px 16px", border: "1px solid var(--rule)", borderRadius: 12, background: "var(--surface, transparent)" }}>
                      <b style={{ color: "var(--ink)" }}>Handover to logistics</b>
                      {d.funnel.handover.map((k) => (
                        <span key={k.id} title={k.hint}>
                          {k.label.replace("Handed over ", "")}: <b className="num" style={{ color: "var(--ink)", fontSize: 16 }}>{k.value}</b>
                          {k.hint && <span style={{ marginLeft: 6, fontSize: 12 }}>({k.hint.split(" · ")[0]})</span>}
                        </span>
                      ))}
                      <span style={{ fontSize: 12 }}>handed over / ready</span>
                    </div>
                  )}
                  <ChaseBoard
                    title="Chase the transporters"
                    sub="Every open bill, whatever day it was billed. Click a box, then a transporter. Nothing opens until you do."
                    sets={[
                      { id: "dispatch", title: "Billed, not dispatched", sub: `Every bill not handed over to logistics yet (from the Bill tracker): not scanned yet, or scanned and waiting for pickup, by when it was scanned (a bill not scanned yet counts from its bill date). FLO WING (own vehicle) bills are included; hand deliveries (${ops.dispatch.hand_left_out ?? 0}) never get a pickup and are left out.${ops.dispatch.cancelled ? ` ${ops.dispatch.cancelled} cancelled are left out.` : ""}`, set: ops.dispatch, party: "Transporter", item: "Bill", unit: "bills", empty: "Everything billed has been dispatched." },
                      { id: "bilty", title: "Bilty still to come", sub: `Handed over to logistics, but no bilty or LR yet, counted from the day it was handed over (bills not handed over yet are in the box above). FLO WING and hand deliveries (${ops.bilty.own_left_out}) have no bilty and are left out.`, set: ops.bilty, party: "Transporter", item: "Bill", unit: "bills", empty: "No bilty is waiting." },
                    ]}
                  />
                  {d.funnel?.unscanned ? (
                    <>
                    <Panel title={d.funnel.title ?? "Where the bills are"} sub={d.funnel.note ?? ""}>
                      <div style={{ marginBottom: 12 }}>{periodPick}</div>
                      {d.funnel.kpis.length > 0 ? <KpiStrip kpis={d.funnel.kpis} cols={4} /> : <Empty>No bills in this period.</Empty>}
                      {d.funnel.recon && <p className="sub" style={{ margin: "10px 0 0", fontSize: 13, color: "var(--muted)", whiteSpace: "pre-line" }}>{d.funnel.recon}</p>}
                      {d.funnel.months && (
                        <details style={{ marginTop: 14 }}>
                          <summary style={{ cursor: "pointer", fontWeight: 600 }}>Month by month</summary>
                          <div style={{ marginTop: 10 }}><DataTable table={d.funnel.months} name="flo-wing-dispatch-bill-months" maxRows={14} titleCaseFirst={false} /></div>
                        </details>
                      )}
                      {d.funnel.unscanned.count > 0 && (
                        <div style={{ marginTop: 12 }}>
                          <button type="button" className="fbtn" aria-pressed={picked === "u"} onClick={() => setPicked(picked === "u" ? "" : "u")} style={{ borderColor: "var(--neg)", color: "var(--neg)", whiteSpace: "nowrap", maxWidth: "none", width: "auto", height: "auto", display: "inline-block", padding: "6px 14px", lineHeight: 1.4 }}>
                            {d.funnel.unscanned.count} handed over without being scanned: {picked === "u" ? "hide" : "show"} the bills
                          </button>
                          {picked === "u" && <div style={{ marginTop: 10 }}><DataTable table={d.funnel.unscanned.table} name="flo-wing-dispatch-unscanned" maxRows={25} titleCaseFirst={false} /></div>}
                        </div>
                      )}
                    </Panel>
                    </>
                  ) : (
                    <Panel title="Where the bills are" sub="Needs the Funnel and Bill tracker tabs, which the office-PC sync writes."><Empty>No data yet.</Empty></Panel>
                  )}
                </>
              ) : (
                <>
                  <KpiStrip kpis={mgmt.kpis} cols={5} onPick={(id) => folds.go(FOLD_OF[id] ?? "months")} />
                  <div className="rt-grid">
                    <Panel title="Bills by month" sub="Sent in blue, still waiting to go in red.">
                      {has(charts.months) ? <Bars label="Bills by month" stacked unit="bills" height={230} colors={COLORS} data={charts.months!} /> : <Empty>No months yet.</Empty>}
                    </Panel>
                    <Panel title="Last 14 billing days" sub="Bills per day: sent in blue, still waiting to go in red.">
                      <Bars label="Bills by day" stacked unit="bills" height={230} colors={COLORS} data={mgmt.trend} />
                    </Panel>
                  </div>
                  <div className="rt-grid">
                    <Panel title="Top transporters" sub="Bills carried in this period.">
                      {has(charts.carriers) ? <HBars rowLabel={asIs} label="Bills by transporter" unit="bills" data={charts.carriers!} max={10} /> : <Empty>No transporter data.</Empty>}
                    </Panel>
                    <Panel title="Bilty still pending, by transporter" sub="Own vehicle (FLO WING) has no bilty and is left out.">
                      {has(charts.pending_bilty) ? <HBars rowLabel={asIs} label="Pending bilty by transporter" unit="bills" data={charts.pending_bilty!} max={10} colors={{ "Bilty pending": "var(--neg)" }} /> : <Empty>No bilty is pending.</Empty>}
                    </Panel>
                  </div>
                  <div className="rt-grid">
                    <Panel title="Top clients by bill value" sub="Value of the bills in this period.">
                      {has(charts.clients) ? <HBars rowLabel={asIs} label="Bill value by client" money data={charts.clients!} max={10} /> : <Empty>No clients yet.</Empty>}
                    </Panel>
                    <Panel title="How fast we dispatch" sub={sp ? `Days from the bill to the day it went out, for the ${sp.n.toLocaleString("en-IN")} ${sp.label}. On average ${sp.avg_days} days.` : "Needs the 'Dispatch parcel' tab."}>
                      {sp ? <SpeedBar s={sp} /> : <Empty>No dispatch dates to measure yet.</Empty>}
                      {has(charts.speed) && (
                        <div style={{ marginTop: 14 }}>
                          <Bars label="Dispatch speed by month" stacked unit="%" height={180} colors={SPEED_COLORS} data={charts.speed!} showValues={false} />
                        </div>
                      )}
                    </Panel>
                  </div>
                  <Panel title="Tables" sub="The same figures as the team's Dashbord sheet.">
                    <div id="fold-months" style={{ marginBottom: 18 }}><div style={{ fontWeight: 600, marginBottom: 6 }}>By month</div><DataTable table={mgmt.months} name="flo-wing-dispatch-months" maxRows={14} titleCaseFirst={false} /></div>
                    <div id="fold-transports" style={{ marginBottom: 18 }}><div style={{ fontWeight: 600, marginBottom: 6 }}>Transporter report (selected month: bilty back %, oldest pending days)</div><DataTable table={mgmt.transports} name="flo-wing-dispatch-transport" maxRows={25} titleCaseFirst={false} /></div>
                    <Fold id="clients" open={folds.opened.includes("clients")} onToggle={folds.toggle} title="Biggest clients (selected month)"><DataTable table={mgmt.clients} name="flo-wing-dispatch-clients" maxRows={15} titleCaseFirst={false} /></Fold>
                    <Fold id="speed" open={folds.opened.includes("speed")} onToggle={folds.toggle} title="Dispatch speed by month">
                      {mgmt.speed.rows.length ? <DataTable table={mgmt.speed} name="flo-wing-dispatch-speed" maxRows={14} titleCaseFirst={false} /> : <Empty>No dispatch dates yet.</Empty>}
                    </Fold>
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
