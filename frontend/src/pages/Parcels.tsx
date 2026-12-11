import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { ParcelsData } from "../api/types";
import { Bars } from "../components/charts/Bars";
import { BarList } from "../components/charts/Lists";
import { ChaseBoard, Fold, useFolds, useView, ViewSwitch } from "../components/Chase";
import { DataNotes } from "../components/Briefing";
import { DataTable } from "../components/DataTable";
import { Empty, KpiStrip, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";

const COLORS = { "Goods Return": "var(--accent)", Purchase: "var(--series-grey)", Other: "var(--warn)", "Transfer out / other kinds": "var(--neg)" };
const FOLD_OF: Record<string, string> = { period: "latest", goods_return: "latest", purchase: "senders", per_day: "latest" };

export default function Parcels() {
  const [view, setView] = useView("flowing-parcels-view");
  const [win, setWin] = useState("30d");
  const q = useDashboard<ParcelsData>("/logistics/parcels", { window: win });
  const folds = useFolds();
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const { ops, mgmt } = d;
          return (
            <>
              <PageHead
                title="Parcels inward"
                lede={view === "ops"
                  ? "What reached the gate, and which goods returns the GR department has not taken yet. Click a box, then a sender."
                  : "Volume at the gate: by day, type, transport, station and sender."}
                meta={d.meta}
              />
              <ViewSwitch view={view} onView={setView} />
              <DataNotes notices={d.notices} />
              {view === "ops" ? (
                <>
                  <ChaseBoard
                    sub="Click a box to see which senders to chase for it. Nothing opens until you do."
                    top={
                      <div className="rt-big" style={{ marginBottom: 0 }}>
                        <button type="button" className={folds.opened.includes("today") ? "is-open" : ""} onClick={() => folds.go("today")}>
                          <small>Parcels at the gate today</small><b className="num">{ops.today.parcels}</b><small>{ops.today.entries} entries{ops.today.by_type.length ? ` · ${ops.today.by_type.map((t) => `${t.value} ${t.label.toLowerCase()}`).join(", ")}` : ""}</small><span className="go">Open today's list ↓</span>
                        </button>
                      </div>
                    }
                    sets={[{ id: "gr", title: "Goods returns waiting for the GR department", sub: `Goods-return parcels of the last 30 days where "Received in" is still empty, counted from the day they reached the gate.${ops.older ? ` ${ops.older} older ones were never marked and are not chased.` : ""}`, set: ops, party: "Sender", item: "Return", unit: "returns", money: false, empty: "Every goods return of the last 30 days is marked received." }]}
                  />
                  <Fold id="today" open={folds.opened.includes("today")} onToggle={folds.toggle} title="At the gate today">
                    {ops.today.table.rows.length ? <DataTable table={ops.today.table} name="flo-wing-parcels-today" maxRows={15} titleCaseFirst={false} /> : <Empty>Nothing has been booked in yet today.</Empty>}
                  </Fold>
                </>
              ) : (
                <>
                  <div className="cause-periods" role="group" aria-label="Period">
                    {d.windows.map((w) => (
                      <button key={w.key} type="button" className={`fbtn${win === w.key ? " is-set" : ""}`} aria-pressed={win === w.key} onClick={() => setWin(w.key)}>
                        <span className="k">{w.label}</span>
                      </button>
                    ))}
                  </div>
                  <KpiStrip kpis={mgmt.kpis} cols={4} onPick={(id) => folds.go(FOLD_OF[id] ?? "latest")} />
                  <div className="rt-grid">
                    <Panel title="Parcels per day" sub="Latest 14 days of the period, by type.">
                      <Bars label="Parcels per day" stacked unit="parcels" height={220} colors={COLORS} data={mgmt.trend} />
                    </Panel>
                    <Panel title="By type" sub="Parcels in the period.">
                      {mgmt.types.length ? <BarList label="Parcels by type" unit="parcels" items={mgmt.types} /> : <Empty>Nothing booked in this period.</Empty>}
                    </Panel>
                    <Panel title="Top transports" sub="Parcels in the period.">
                      {mgmt.transports.length ? <BarList label="Parcels by transport" unit="parcels" share={false} items={mgmt.transports} /> : <Empty>Nothing booked in this period.</Empty>}
                    </Panel>
                    <Panel title="Top stations" sub="Where the parcels were sent from.">
                      {mgmt.stations.length ? <BarList label="Parcels by station" unit="parcels" share={false} items={mgmt.stations} /> : <Empty>Nothing booked in this period.</Empty>}
                    </Panel>
                  </div>
                  <Panel title="Full lists" sub="Open only when you need the detail.">
                    <Fold id="latest" open={folds.opened.includes("latest")} onToggle={folds.toggle} title="Latest entries"><DataTable table={mgmt.latest} name="flo-wing-parcels-latest" maxRows={20} titleCaseFirst={false} /></Fold>
                    <Fold id="senders" open={folds.opened.includes("senders")} onToggle={folds.toggle} title="Senders with the most parcels"><DataTable table={mgmt.senders} name="flo-wing-parcels-senders" maxRows={15} titleCaseFirst={false} /></Fold>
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
