import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, getToken, setToken, tokenExpiry } from "./api/client";
import { useHealth, useStatus } from "./api/hooks";
import { preloadInventory } from "./api/inventory";
import { Assistant } from "./components/assistant/Assistant";
import { Wordmark } from "./components/Brand";
import { Preloader } from "./components/Preloader";
import { Shell } from "./components/shell/Shell";
import { PageSkeleton } from "./components/ui";
import { BoxRainProvider } from "./landing/BoxRain";
import { hasEntered, markEntered } from "./landing/labels";
import Home from "./pages/Home";

const Orders = lazy(() => import("./pages/Orders"));
const Team = lazy(() => import("./pages/Team"));
const Clients = lazy(() => import("./pages/Clients"));
const Enquiries = lazy(() => import("./pages/Enquiries"));
const Payments = lazy(() => import("./pages/Payments"));
const Returns = lazy(() => import("./pages/Returns"));
const Vendors = lazy(() => import("./pages/Vendors"));
const PoTracker = lazy(() => import("./pages/PoTracker"));
const BillsNoPo = lazy(() => import("./pages/BillsNoPo"));
const PurchaseTracker = lazy(() => import("./pages/PurchaseTracker"));
const Inventory = lazy(() => import("./pages/Inventory"));
const Dispatch = lazy(() => import("./pages/Dispatch"));
const Parcels = lazy(() => import("./pages/Parcels"));
const Landing = lazy(() => import("./landing/Landing"));

function SignIn({ onDone }: { onDone: () => void }) {
  const [code, setCode] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const r = await api<{ token: string }>("/auth/login", undefined, { method: "POST", body: JSON.stringify({ passcode: code }) });
      setToken(r.token);
      onDone();
    } catch (e2) {
      setErr((e2 as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <main className="signin">
      <form onSubmit={submit}>
        <Wordmark variant="letters" height={30} />
        <h1>Operations dashboard</h1>
        <p>Enter the passcode to see live orders and who needs to act.</p>
        <input className="field" type="password" autoComplete="current-password" placeholder="Passcode" value={code} onChange={(e) => setCode(e.target.value)} autoFocus aria-label="Passcode" />
        {err && <div className="err" role="alert">{err}</div>}
        <button className="btn primary" type="submit" disabled={busy || !code}>
          {busy ? "Checking…" : "Sign in"}
        </button>
      </form>
    </main>
  );
}

/** The intro plays on the first visit of a browser session; ?nointro skips it (automated checks). */
function introWanted(): boolean {
  try {
    if (new URLSearchParams(window.location.search).has("nointro")) return false;
    return sessionStorage.getItem("flowing-intro") !== "1";
  } catch {
    return true;
  }
}

function noIntroParam(): boolean {
  return new URLSearchParams(window.location.search).has("nointro");
}

/** The landing page: the preloader hands over to it on the first visit of a session. */
function Welcome() {
  const status = useStatus();
  const [loading, setLoading] = useState(introWanted);
  const finish = () => {
    try {
      sessionStorage.setItem("flowing-intro", "1");
    } catch {
      /* ignore */
    }
    setLoading(false);
  };
  return (
    <>
      <Suspense fallback={null}>
        <Landing ready={!loading} />
      </Suspense>
      {loading && <Preloader exit="page" status={status.data ?? (status.error ? ({ sources: {} } as never) : undefined)} onDone={finish} />}
    </>
  );
}

/** "/" opens the landing page until the person has opened the dashboard once this session. Links straight to a
 *  page, and ?nointro (automated checks), go to the dashboard directly. */
function Gate() {
  const loc = useLocation();
  if (loc.pathname === "/" && !hasEntered() && !noIntroParam()) return <Navigate to="/welcome" replace />;
  return <Dashboard />;
}

function Dashboard() {
  const status = useStatus();
  const qc = useQueryClient();
  const [loading, setLoading] = useState(introWanted);
  useEffect(() => markEntered(), []);
  // The Inventory report is the heaviest page: load its data and code in the background once the dashboard is up,
  // so it opens instantly (the server keeps the same answer ready, see /api/warm).
  useEffect(() => {
    const id = window.setTimeout(() => preloadInventory(qc), 2500);
    return () => window.clearTimeout(id);
  }, [qc]);
  const finish = () => {
    try {
      sessionStorage.setItem("flowing-intro", "1");
    } catch {
      /* ignore */
    }
    setLoading(false);
  };
  return (
    <>
    <Shell>
      <Suspense fallback={<div className="page"><PageSkeleton /></div>}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/orders" element={<Orders />} />
          <Route path="/team" element={<Team />} />
          <Route path="/clients" element={<Clients />} />
          <Route path="/enquiries" element={<Enquiries />} />
          <Route path="/payments" element={<Payments />} />
          <Route path="/returns" element={<Returns />} />
          <Route path="/vendors" element={<Vendors />} />
          <Route path="/po-tracker" element={<PoTracker />} />
          <Route path="/bills-no-po" element={<BillsNoPo />} />
          <Route path="/purchase" element={<PurchaseTracker />} />
          <Route path="/inventory" element={<Inventory />} />
          <Route path="/dispatch" element={<Dispatch />} />
          <Route path="/parcels" element={<Parcels />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </Shell>
    {!loading && <Assistant />}
    {loading && <Preloader status={status.data ?? (status.error ? ({ sources: {} } as never) : undefined)} onDone={finish} />}
    </>
  );
}

/** A saved token counts only until it expires (the server issues them for TOKEN_HOURS, 24 h in production). */
function hasLiveToken(): boolean {
  const token = getToken();
  if (!token) return false;
  if (tokenExpiry(token) > Date.now()) return true;
  setToken(null);
  return false;
}

export default function App() {
  const health = useHealth();
  const qc = useQueryClient();
  const [signedIn, setSignedIn] = useState(hasLiveToken);
  useEffect(() => {
    const out = () => {
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "/health" });   // no data is kept after sign-out
      setToken(null);
      setSignedIn(false);
    };
    window.addEventListener("flo:signed-out", out);
    return () => window.removeEventListener("flo:signed-out", out);
  }, [qc]);
  // A tab left open past the token's expiry asks for the password again, without waiting for a failed request.
  useEffect(() => {
    if (!signedIn) return;
    const exp = tokenExpiry(getToken());
    if (!exp) return;
    const id = window.setTimeout(() => window.dispatchEvent(new Event("flo:signed-out")), Math.max(0, Math.min(exp - Date.now(), 2 ** 31 - 1)));
    return () => window.clearTimeout(id);
  }, [signedIn]);
  // Decide nothing until the server says whether a password is needed, so the preloader never shows before it.
  if (health.isPending) return null;
  if (health.data?.auth_required && !signedIn) {
    return (
      <SignIn
        onDone={() => {
          try {
            sessionStorage.removeItem("flowing-intro"); // the preloader plays right after every sign-in
          } catch {
            /* ignore */
          }
          setSignedIn(true);
        }}
      />
    );
  }
  return (
    <BoxRainProvider>
      <Routes>
        <Route path="/welcome" element={<Welcome />} />
        <Route path="*" element={<Gate />} />
      </Routes>
    </BoxRainProvider>
  );
}
