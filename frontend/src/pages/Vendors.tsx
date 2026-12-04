import { useState } from "react";
import { useDashboard } from "../api/hooks";
import type { Notice, TableData, VendorsData, VendorsMgmt, VendorsOps } from "../api/types";
import { Bars } from "../components/charts/Bars";
import { BarList } from "../components/charts/Lists";
import { DataTable } from "../components/DataTable";
import { DataNotes } from "../components/Briefing";
import { Empty, KpiStrip, Panel } from "../components/ui";
import { BLUE, Donut, GREEN, GREY, AMBER, NAME, PURPLE, RED, SupplierList, type Slice } from "../components/VisitsViz";
import { PageHead, PageState } from "./common";

type View = "ops" | "mgmt";
const KEY = "flowing-visits-view";

function remembered(): View {
  try {
    return localStorage.getItem(KEY) === "mgmt" ? "mgmt" : "ops";
  } catch {
    return "ops";
  }
}

function Fold({ label, table, name, rows = 15, empty, open = false }: { label: string; table: TableData; name: string; rows?: number; empty: string; open?: boolean }) {
  const n = table.rows.length;
  return (
    <details className="po-more" open={open}>
      <summary>{`${label} (${n})`}</summary>
      {n ? <DataTable table={table} name={name} maxRows={rows} titleCaseFirst={false} /> : <Empty>{empty}</Empty>}
    </details>
  );
}

function Operations({ d, notices }: { d: VendorsOps; notices: Notice[] }) {
  const [status, setStatus] = useState<string | null>("selected");
  const [step, setStep] = useState<string | null>(null);
  const sup = d.suppliers ?? [];
  const count = (s: string) => sup.filter((r) => r.status === s).length;
  const nSel = count("waiting") + count("sent");
  const slices: Slice[] = [
    { id: "selected", label: "Selected", value: nSel, color: GREEN },
    { id: "pending", label: "Pending", value: count("pending"), color: PURPLE },
    { id: "no", label: "Not selected", value: count("no"), color: GREY },
    { id: "rework", label: "Reworking", value: count("rework"), color: AMBER },
  ];
  const steps = ["PO details received", "Order placed", "PO issued", "PO sent to vendor"];
  const stepColors = [RED, "#e8825a", AMBER, BLUE];
  const stepSlices: Slice[] = steps.map((n, i) => ({ id: n, label: n, value: sup.filter((r) => r.status === "waiting" && r.step === n).length, color: stepColors[i] })).filter((x) => x.value > 0);
  const inSel = (r: { status: string }) => r.status === "waiting" || r.status === "sent";
  const rows = sup.filter((r) => (status === "selected" ? inSel(r) : status ? r.status === status : true) && (step ? r.step === step : true));
  const missing = sup.filter((r) => r.status === "sent" && !(r.et && r.et.pos)).length;
  const title = step ? `Waiting for: ${step}` : status ? NAME[status] : "Everyone contacted";
  return (
    <>
      <DataNotes notices={notices} />
      <div className="rt-grid">
        <Panel title="Where every supplier stands" sub="Everyone we have contacted, as marked in the sheet. Click a slice to see exactly which suppliers are in it.">
          <Donut slices={slices} picked={status} onPick={(id) => { setStatus(id); setStep(null); }} centre="suppliers contacted" />
        </Panel>
        <Panel title="What the waiting suppliers need from us" sub="Suppliers we selected but have not finished. Click a slice to see who is waiting for that step.">
          {stepSlices.length ? <Donut slices={stepSlices} picked={step} onPick={(id) => { setStep(id); if (id) setStatus("waiting"); }} centre="waiting on a step" /> : <Empty>Nobody is waiting on a step.</Empty>}
        </Panel>
      </div>
      {missing > 0 && (
        <p className="vchip-note" style={{ color: RED }}>
          ⚠ {missing} supplier{missing > 1 ? "s" : ""} marked "PO sent" {missing > 1 ? "have" : "has"} no purchase order in Easy Trade yet. Click <b>PO sent</b> above to see which.
        </p>
      )}
      {status && ["selected", "sent", "waiting"].includes(status) && (
        <p className="vchip-note">
          Selected suppliers:{" "}
          {[["selected", `All ${nSel}`], ["sent", `PO sent ${count("sent")}`], ["waiting", `Waiting on us ${count("waiting")}`]].map(([id, lab]) => (
            <button key={id} style={{ marginRight: 6, padding: "3px 10px", borderRadius: 999, cursor: "pointer", border: "1px solid var(--border)", background: status === id ? GREEN : "transparent", color: status === id ? "#fff" : "inherit" }} onClick={() => { setStatus(id); setStep(null); }}>{lab}</button>
          ))}
        </p>
      )}
      <Panel title="Suppliers" sub="Pick a slice above to change this list. Click the same slice again to go back to the full list.">
        <SupplierList rows={rows} title={title} />
      </Panel>
    </>
  );
}

function Management({ d, ops, notices }: { d: VendorsMgmt; ops: VendorsOps; notices: Notice[] }) {
  const [by, setBy] = useState<"via" | "city">("via");
  const st = d.sent_stats ?? { sent: 0, with_po: 0 };
  const gap = st.sent - st.with_po;
  const lost = (ops.suppliers ?? []).filter((r) => r.status === "sent" && !(r.et && r.et.pos));
  const chart = by === "via" ? d.convert_via : d.convert_city;
  return (
    <>
      <KpiStrip kpis={d.kpis} />
      <DataNotes notices={notices} />
      <Panel title="Which suppliers turn into orders" sub="For each way we find suppliers: how many we contacted, how many we selected, and how many got a PO sent. The taller the green bar, the better that route works.">
        <div className="calls-sort" style={{ marginBottom: 10 }}>
          Group by:
          <button type="button" aria-pressed={by === "via"} onClick={() => setBy("via")}>How we found them</button>
          <button type="button" aria-pressed={by === "city"} onClick={() => setBy("city")}>City</button>
        </div>
        {chart.categories.length ? <Bars label="Contacted, selected, PO sent" unit="suppliers" height={280} colors={{ Contacted: "#9db8e8", Selected: BLUE, "PO sent": GREEN }} data={chart} /> : <Empty>No visits yet.</Empty>}
      </Panel>
      <Panel title="Did the sent POs reach Easy Trade?" sub="When a supplier is marked PO sent, a purchase order should appear in Easy Trade. If it does not, the order may never have been entered.">
        <div className="mg-bar">
          <span style={{ width: `${st.sent ? (st.with_po / st.sent) * 100 : 0}%`, background: GREEN }}>{st.with_po ? `${st.with_po} found` : ""}</span>
          {gap > 0 && <span style={{ width: `${(gap / st.sent) * 100}%`, background: RED }}>{gap} missing</span>}
        </div>
        {lost.length > 0 && (
          <div className="po-chips-row">
            {lost.map((r) => (
              <span key={r.supplier + r.date} className="po-chip">{r.supplier}<em>{r.visited}</em></span>
            ))}
          </div>
        )}
      </Panel>
      <div className="rt-grid">
        <Panel title="Visits by month" sub="Green selected, amber reworking, grey not selected.">
          <Bars label="Visits by month" stacked unit="suppliers" height={230} colors={{ Selected: GREEN, Reworking: AMBER, "Not selected": GREY }} data={d.months} />
        </Panel>
        <Panel title="By city" sub="Suppliers contacted.">
          {d.cities.length ? <BarList label="Suppliers by city" unit="" share={false} items={d.cities} /> : <Empty>No visits yet.</Empty>}
        </Panel>
      </div>
      <details className="po-more">
        <summary>See the numbers behind these charts</summary>
        <Fold label="By how the supplier was found" table={d.by_via} name="flo-wing-vendors-via" empty="No routes yet." open />
        <Fold label="By city" table={d.by_city} name="flo-wing-vendors-city" empty="No cities yet." />
        <Fold label="Every sent PO against Easy Trade" table={d.handover} name="flo-wing-vendors-handover" rows={20} empty="No PO has been sent yet." />
      </details>
    </>
  );
}

export default function Vendors() {
  const q = useDashboard<VendorsData>("/vendors", {});
  const [view, setView] = useState<View>(remembered);
  const pick = (v: View) => {
    setView(v);
    try {
      localStorage.setItem(KEY, v);
    } catch {
      /* ignore */
    }
  };
  return (
    <div className="page">
      <PageState q={q}>
        {(d) => (
          <>
            <PageHead
              title="Vendor visits"
              lede={
                view === "ops"
                  ? "Every supplier visit or contact, how far each one has got, and who is waiting on us. Once the PO is sent the work moves to the PO tracker."
                  : "Which cities and which ways of finding a supplier actually turn into orders, and what the sent POs became in Easy Trade."
              }
              meta={d.meta}
            />
            <div className="seg" role="group" aria-label="View" style={{ margin: "0 0 12px" }}>
              <button type="button" aria-pressed={view === "ops"} onClick={() => pick("ops")}>
                Operations
              </button>
              <button type="button" aria-pressed={view === "mgmt"} onClick={() => pick("mgmt")}>
                Management
              </button>
            </div>
            <p className="wrong-note">
              Log complete up to {d.complete_upto ?? "—"}
              {d.latest ? ` · latest row ${d.latest}` : ""}
            </p>
            {view === "ops" ? <Operations d={d.ops} notices={d.notices} /> : <Management d={d.mgmt} ops={d.ops} notices={d.notices} />}
          </>
        )}
      </PageState>
    </div>
  );
}
