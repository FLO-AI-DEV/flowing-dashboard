import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { ReturnsData } from "../api/types";
import { Bars } from "../components/charts/Bars";
import { HBars } from "../components/charts/HBars";
import { BarList, Split } from "../components/charts/Lists";
import { ChaseBoard, Fold, useFolds, useView, ViewSwitch } from "../components/Chase";
import { DataNotes } from "../components/Briefing";
import { DataTable } from "../components/DataTable";
import { Empty, KpiStrip, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";

const QC_COLORS = { "QC pass": "var(--accent)", "QC fail": "var(--neg)", "QC not written": "var(--series-grey)" };
const FOLD_OF: Record<string, string> = { pcs: "months", pass: "months", fail: "months", unmarked: "months", pending: "months", policy: "policy" };

export default function Returns() {
  const [view, setView] = useView("flowing-returns-view");
  const [win, setWin] = useState("fy");
  const q = useDashboard<ReturnsData>("/returns", { window: win });
  const folds = useFolds();
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const { calls, qc } = d.ops;
          const num = (id: string) => Number(d.kpis.find((x) => x.id === id)?.value ?? 0);
          return (
            <>
              <PageHead
                title="Sales returns"
                lede={view === "ops"
                  ? "Goods clients sent back (GR). Which clients still need a call, and which returns have no QC result. Click a box, then a client."
                  : "What quality check decided, why goods fail, and which clients send the most back."}
                meta={d.meta}
              />
              <ViewSwitch view={view} onView={setView} />
              <DataNotes notices={d.notices} />
              {view === "ops" ? (
                <ChaseBoard
                  sub="Click a box to see which clients to call. Nothing opens until you do."
                  sets={[
                    { id: "calls", title: "Clients to call", sub: "QC-pass returns: the goods are fine, so the client is called and the goods go back at the client's cost. Counted from the day they came back.", set: calls, party: "Client", item: "Return", unit: "returns", empty: "Every QC-pass return has a calling remark." },
                    ...(qc.total ? [{ id: "qc", title: "QC result missing", sub: "Pieces came back but the sheet shows neither QC pass nor QC fail, so nobody knows whether to call the client.", set: qc, party: "Client", item: "Return", unit: "returns", empty: "" }] : []),
                  ]}
                />
              ) : (
                <>
                  <div className="cause-periods" role="group" aria-label="Period">
                    {d.windows.map((w) => (
                      <button key={w.key} type="button" className={`fbtn${win === w.key ? " is-set" : ""}`} aria-pressed={win === w.key} onClick={() => setWin(w.key)}>
                        <span className="k">{w.label}</span>
                      </button>
                    ))}
                    {d.window.label && <span className="cause-count num">from {d.window.start}</span>}
                  </div>
                  <KpiStrip kpis={d.kpis} cols={3} onPick={(id) => folds.go(FOLD_OF[id] ?? "months")} />
                  <div className="rt-grid">
                    <Panel title="QC result" sub="Pieces. Pass = goods are fine, client is called. Fail = real defect, accepted.">
                      <Split label="QC result" colors={QC_COLORS} unit="pcs" items={[
                        { label: "QC pass", value: num("pass") }, { label: "QC fail", value: num("fail") }, { label: "QC not written", value: num("unmarked") },
                      ]} />
                    </Panel>
                    <Panel title="Why QC failed" sub="Pieces, grouped by the words the team wrote.">
                      {d.reasons.length ? <BarList label="QC fail reasons" unit="pcs" share={false} items={d.reasons.map((r) => ({ label: r.reason, value: r.pcs }))} /> : <Empty>No QC failures in this period.</Empty>}
                    </Panel>
                    <Panel title="Returns by month" sub="Pieces: pass in blue, fail in red.">
                      <Bars label="Returns by month" stacked unit="pcs" height={220} colors={QC_COLORS} data={d.trend} />
                    </Panel>
                    <Panel title="Clients with the most returns" sub="Top 8 by pieces: pass in blue, fail in red.">
                      {d.top_clients.categories.length ? <HBars label="Top clients" unit="pcs" colors={QC_COLORS} data={d.top_clients} /> : <Empty>No returns in this period.</Empty>}
                    </Panel>
                  </div>
                  <Panel title="Full lists" sub="Open only when you need the detail.">
                    <Fold id="months" open={folds.opened.includes("months")} onToggle={folds.toggle} title="By month"><DataTable table={d.months} name="flo-wing-returns-months" maxRows={14} titleCaseFirst={false} /></Fold>
                    <Fold id="clients" open={folds.opened.includes("clients")} onToggle={folds.toggle} title="All clients"><DataTable table={d.clients} name="flo-wing-returns-clients" maxRows={15} titleCaseFirst={false} /></Fold>
                    {d.policy.rows.length > 0 && <Fold id="policy" open={folds.opened.includes("policy")} onToggle={folds.toggle} title={`Returned after ${d.policy_days} days (${d.policy.rows.length})`}><DataTable table={d.policy} name="flo-wing-returns-policy" maxRows={15} titleCaseFirst={false} /></Fold>}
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
