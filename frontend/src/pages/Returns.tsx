import { useState, type ReactNode } from "react";
import { useDashboard } from "../api/hooks";
import type { ReturnsData } from "../api/types";
import { Bars } from "../components/charts/Bars";
import { HBars } from "../components/charts/HBars";
import { BarList, Split } from "../components/charts/Lists";
import { DataTable } from "../components/DataTable";
import { Empty, Panel } from "../components/ui";
import { PageHead, PageState } from "./common";

const QC_COLORS = { "QC pass": "var(--accent)", "QC fail": "var(--neg)", "QC not written": "var(--series-grey)", Pending: "var(--neg)" };

function More({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="po-more">
      <summary>{title}</summary>
      {children}
    </details>
  );
}

export default function Returns() {
  const [win, setWin] = useState("fy");
  const [box, setBox] = useState("");
  const q = useDashboard<ReturnsData>("/returns", { window: win, box });
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => {
          const k = (id: string) => d.kpis.find((x) => x.id === id);
          const num = (id: string) => Number(k(id)?.value ?? 0);
          const waiting = d.boxes.reduce((a, b) => a + b.count, 0);
          const late = d.boxes.find((b) => b.key === "16+")?.count ?? 0;
          return (
            <>
              <PageHead title="Sales returns" lede="Goods clients sent back (GR). What quality check decided, and which clients still need a call." meta={d.meta} />
              <div className="cause-periods" role="group" aria-label="Period">
                {d.windows.map((w) => (
                  <button key={w.key} type="button" className={`fbtn${win === w.key ? " is-set" : ""}`} aria-pressed={win === w.key} onClick={() => { setWin(w.key); setBox(""); }}>
                    <span className="k">{w.label}</span>
                  </button>
                ))}
                {d.window.label && <span className="cause-count num">from {d.window.start}</span>}
              </div>
              {d.notices.map((n, i) => <p key={i} className="wrong-note">{n.text}</p>)}

              <div className="rt-big">
                <div><small>Pieces returned</small><b className="num">{num("pcs").toLocaleString("en-IN")}</b><small>{k("pcs")?.hint}</small></div>
                <div className={late ? "bad" : ""}><small>Clients still to call</small><b className="num">{waiting}</b><small>{late} waiting 16+ days</small></div>
                <div><small>Came back after {d.policy_days} days</small><b className="num">{num("policy")}</b><small>outside the return policy</small></div>
              </div>

              <div className="rt-grid">
                <Panel title="QC result" sub="Pieces. Pass = goods are fine, client is called. Fail = real defect, accepted.">
                  <Split label="QC result" colors={QC_COLORS} unit="pcs" items={[
                    { label: "QC pass", value: num("pass") }, { label: "QC fail", value: num("fail") }, { label: "QC not written", value: num("unmarked") },
                  ]} />
                </Panel>
                <Panel title="Calls waiting" sub="Days since the goods came back. The right-hand bars are late.">
                  <Bars label="Calls waiting by age" unit="calls" height={190} colors={QC_COLORS}
                    data={{ categories: d.boxes.map((b) => `${b.key} days`), series: [{ name: "Pending", values: d.boxes.map((b) => b.count) }] }} />
                </Panel>
                <Panel title="Why QC failed" sub="Pieces, grouped by the words the team wrote.">
                  {d.reasons.length ? <BarList label="QC fail reasons" unit="pcs" share={false} items={d.reasons.map((r) => ({ label: r.reason, value: r.pcs }))} /> : <Empty>No QC failures in this period.</Empty>}
                </Panel>
                <Panel title="Returns by month" sub="Pieces: pass in blue, fail in red.">
                  <Bars label="Returns by month" stacked unit="pcs" height={220} colors={QC_COLORS} data={d.trend} />
                </Panel>
              </div>
              <Panel title="Clients with the most returns" sub="Top 8 by pieces: pass in blue, fail in red.">
                {d.top_clients.categories.length ? <HBars label="Top clients" unit="pcs" colors={QC_COLORS} data={d.top_clients} /> : <Empty>No returns in this period.</Empty>}
              </Panel>

              <Panel title="Full lists" sub="Open only when you need the detail.">
                <More title={`Calls still to be made (${waiting})`}>
                  <div className="cause-periods" role="group" aria-label="Days since the goods came back">
                    {d.boxes.map((b) => (
                      <button key={b.key} type="button" className={`fbtn${box === b.key ? " is-set" : ""}`} aria-pressed={box === b.key} onClick={() => setBox(box === b.key ? "" : b.key)}>
                        <span className="k">{b.label}: {b.count}</span>
                      </button>
                    ))}
                  </div>
                  {d.pending.rows.length ? <DataTable table={d.pending} name="flo-wing-returns-calls" maxRows={20} titleCaseFirst={false} /> : <Empty>No calls pending in this selection.</Empty>}
                </More>
                <More title="By month"><DataTable table={d.months} name="flo-wing-returns-months" maxRows={14} titleCaseFirst={false} /></More>
                <More title="All clients"><DataTable table={d.clients} name="flo-wing-returns-clients" maxRows={15} titleCaseFirst={false} /></More>
                {d.policy.rows.length > 0 && <More title={`Returned after ${d.policy_days} days (${d.policy.rows.length})`}><DataTable table={d.policy} name="flo-wing-returns-policy" maxRows={15} titleCaseFirst={false} /></More>}
              </Panel>
            </>
          );
        }}
      </PageState>
    </div>
  );
}
