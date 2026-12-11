import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { DispatchData } from "../api/types";
import { Bars } from "../components/charts/Bars";
import { ChaseBoard, Fold, SpeedBar, useFolds, useView, ViewSwitch } from "../components/Chase";
import { DataNotes } from "../components/Briefing";
import { DataTable } from "../components/DataTable";
import { Empty, KpiStrip, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";

const COLORS = { Dispatched: "var(--accent)", "Pending dispatch": "var(--neg)" };
const FOLD_OF: Record<string, string> = { created: "months", dispatched: "months", pending_dispatch: "transports", bilty_received: "transports", pending_bilty: "transports" };

export default function Dispatch() {
  const [view, setView] = useView("flowing-dispatch-view");
  const [month, setMonth] = useState("");
  const q = useDashboard<DispatchData>("/logistics/dispatch", { month });
  const folds = useFolds();
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const { ops, mgmt } = d;
          const sp = ops.speed;
          return (
            <>
              <PageHead
                title="Dispatch & bilty"
                lede={view === "ops"
                  ? "Bills after billing: what is still in the godown, and which transporters still owe us a bilty. Click a box, then a transporter."
                  : "How the month went: bills, dispatch speed, and how well each transporter returns its bilty."}
                meta={d.meta}
              />
              <ViewSwitch view={view} onView={setView} />
              <DataNotes notices={d.notices} />
              {view === "ops" ? (
                <ChaseBoard
                  sub="Click a box to see which transporters to chase for it. Nothing opens until you do."
                  top={
                    <div>
                      <div style={{ fontWeight: 600, marginBottom: 2 }}>How fast we dispatch</div>
                      <div className="sub" style={{ marginBottom: 8, color: "var(--muted)", fontSize: 13 }}>
                        {sp ? `Days from the bill to the day it went out, for the ${sp.n.toLocaleString("en-IN")} ${sp.label}. On average ${sp.avg_days} days.` : "Needs the 'Dispatch parcel' tab."}
                      </div>
                      {sp ? <SpeedBar s={sp} /> : <Empty>No dispatch dates to measure yet.</Empty>}
                    </div>
                  }
                  sets={[
                    { id: "dispatch", title: "Billed, not dispatched", sub: `Bills made in Easy Trade that have not gone out yet.${ops.dispatch.cancelled ? ` ${ops.dispatch.cancelled} marked cancel are left out.` : ""}`, set: ops.dispatch, party: "Transporter", item: "Bill", unit: "bills", empty: "Everything billed has been dispatched." },
                    { id: "bilty", title: "Bilty still to come", sub: `Bills that went out but the transporter has not returned the bilty, counted from the bill date. FLO WING (our own vehicle, ${ops.bilty.own_left_out} bills) is left out.`, set: ops.bilty, party: "Transporter", item: "Bill", unit: "bills", empty: "No bilty is waiting." },
                  ]}
                />
              ) : (
                <>
                  {d.months_options.length > 0 && (
                    <div className="cause-periods" role="group" aria-label="Month">
                      {d.months_options.map((m) => (
                        <button key={m.key} type="button" className={`fbtn${d.month === m.key ? " is-set" : ""}`} aria-pressed={d.month === m.key} onClick={() => setMonth(m.key)}>
                          <span className="k">{m.label}</span>
                        </button>
                      ))}
                    </div>
                  )}
                  <KpiStrip kpis={mgmt.kpis} cols={5} onPick={(id) => folds.go(FOLD_OF[id] ?? "months")} />
                  <div className="rt-grid">
                    <Panel title="Last 14 billing days" sub="Bills per day: sent in blue, still waiting to go in red.">
                      <Bars label="Bills by day" stacked unit="bills" height={220} colors={COLORS} data={mgmt.trend} />
                    </Panel>
                  </div>
                  <Panel title="More detail" sub="Open only when you need it.">
                    <Fold id="months" open={folds.opened.includes("months")} onToggle={folds.toggle} title="By month"><DataTable table={mgmt.months} name="flo-wing-dispatch-months" maxRows={14} titleCaseFirst={false} /></Fold>
                    <Fold id="speed" open={folds.opened.includes("speed")} onToggle={folds.toggle} title="Dispatch speed by month">
                      {mgmt.speed.rows.length ? <DataTable table={mgmt.speed} name="flo-wing-dispatch-speed" maxRows={14} titleCaseFirst={false} /> : <Empty>No dispatch dates yet.</Empty>}
                    </Fold>
                    <Fold id="transports" open={folds.opened.includes("transports")} onToggle={folds.toggle} title="Transporter report (selected month: bilty back %, oldest pending days)"><DataTable table={mgmt.transports} name="flo-wing-dispatch-transport" maxRows={25} titleCaseFirst={false} /></Fold>
                    <Fold id="clients" open={folds.opened.includes("clients")} onToggle={folds.toggle} title="Biggest clients (selected month)"><DataTable table={mgmt.clients} name="flo-wing-dispatch-clients" maxRows={15} titleCaseFirst={false} /></Fold>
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
