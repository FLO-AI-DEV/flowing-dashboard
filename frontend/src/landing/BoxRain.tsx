import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { LABELS, logoUrl } from "./labels";
import { gsap, reduced } from "./motion";
import "./landing.css";

/*
  The move between the landing page and the dashboard: cardboard boxes, each printed with one FLO label picked at
  random, drop from the top and stack up until the screen is full; the route changes behind the pile, then the
  whole pile falls away and the new page is there. It plays both ways (landing -> dashboard and back), and also
  when the browser's back / forward buttons cross between the two.
*/

interface Rain {
  go: (to: string) => void;
  /** true while boxes are on screen: the landing waits for them to clear before its entrance */
  active: boolean;
}

const Ctx = createContext<Rain>({ go: () => undefined, active: false });

export const useBoxRain = () => useContext(Ctx);

const isLanding = (path: string) => path.startsWith("/welcome");

interface Run {
  id: number;
  to: string | null; // null: the route already changed (back / forward), just play over it
}

export function BoxRainProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const loc = useLocation();
  const navType = useNavigationType();
  const [run, setRun] = useState<Run | null>(null);
  const busy = useRef(false);
  const last = useRef(loc.pathname);

  const go = useCallback(
    (to: string) => {
      if (busy.current) return;
      if (reduced()) {
        navigate(to);
        return;
      }
      busy.current = true;
      setRun({ id: Date.now(), to });
    },
    [navigate],
  );

  // the browser's back / forward between the landing and the dashboard gets the boxes too
  useEffect(() => {
    const prev = last.current;
    last.current = loc.pathname;
    if (navType !== "POP" || busy.current || reduced()) return;
    if (isLanding(prev) !== isLanding(loc.pathname)) {
      busy.current = true;
      setRun({ id: Date.now(), to: null });
    }
  }, [loc.pathname, navType]);

  const covered = useCallback(() => {
    if (run?.to) navigate(run.to);
    window.scrollTo(0, 0);
  }, [run, navigate]);

  const done = useCallback(() => {
    busy.current = false;
    setRun(null);
  }, []);

  const value = useMemo(() => ({ go, active: run !== null }), [go, run]);
  return (
    <Ctx.Provider value={value}>
      {children}
      {run && <BoxRain key={run.id} fast={run.to === null} onCovered={covered} onDone={done} />}
    </Ctx.Provider>
  );
}

interface Box {
  x: number;
  y: number;
  row: number;
  logo: string;
  tilt: number;
  /** texture offset, tone and wear, so no two cartons look alike */
  tx: number;
  ty: number;
  tone: number;
  label: "left" | "right" | null;
}

function layout(vw: number, vh: number): { w: number; h: number; boxes: Box[] } {
  const w = Math.round(Math.min(230, Math.max(124, vw / 6.4)));
  const h = Math.round(w * 0.76); // a shipping carton, wider than tall
  const cols = Math.ceil(vw / w) + 1;
  const rows = Math.ceil(vh / h) + 1;
  const offX = (vw - cols * w) / 2;
  const rnd = gsap.utils.random;
  const boxes: Box[] = [];
  for (let r = 0; r < rows; r++) {
    // a brick bond: every other row shifted half a carton, the way they are stacked in a godown
    const shift = r % 2 ? w / 2 : 0;
    for (let c = -1; c < cols; c++) {
      const l = LABELS[Math.floor(Math.random() * LABELS.length)];
      const lr = Math.random();
      boxes.push({
        x: offX + c * w + shift + rnd(-3, 3),
        y: vh - (r + 1) * h + r * 3,
        row: r,
        logo: l.slug,
        tilt: rnd(-2.2, 2.2),
        tx: rnd(0, 700),
        ty: rnd(0, 700),
        tone: rnd(0.88, 1.06),
        label: lr < 0.4 ? "left" : null,
      });
    }
  }
  return { w, h, boxes };
}

/** One carton, front face: kraft board, the crease of the top fold, tape over the flaps, the label's logo printed
 *  in ink, handling marks, and on some a shipping label. Shared by the box rain and the route's carton. */
export function Carton({ logo, tx = 0, ty = 0, tone = 1, label = null }: { logo: string; tx?: number; ty?: number; tone?: number; label?: "left" | "right" | null }) {
  const mask = `url(${logoUrl(logo)})`;
  return (
    <>
      <span className="ct-face" style={{ backgroundPosition: `${tx}px ${ty}px`, filter: `brightness(${tone})` }} />
      <span className="ct-crease" />
      <span className="ct-tape" />
      <span className="ct-print" style={{ WebkitMaskImage: mask, maskImage: mask }} />
      <span className="ct-marks">
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M7 20V6M4 9l3-3 3 3M17 20V6M14 9l3-3 3 3M3 22h18" />
        </svg>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M8 3h8l-1 7a3 3 0 0 1-6 0zM12 13v7M9 21h6" />
        </svg>
      </span>
      {label && (
        <span className={`ct-label ${label}`}>
          <b>FLO INDIA</b>
          <i>JAIPUR → DISPATCH</i>
          <span className="ct-barcode" />
        </span>
      )}
      <span className="ct-light" />
    </>
  );
}

function BoxRain({ fast, onCovered, onDone }: { fast: boolean; onCovered: () => void; onDone: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  const [{ w, h, boxes }] = useState(() => layout(window.innerWidth, window.innerHeight));
  const cb = useRef({ onCovered, onDone });
  cb.current = { onCovered, onDone };

  useEffect(() => {
    const el = root.current!;
    const items = gsap.utils.toArray<HTMLElement>(".rain-box", el);
    const vh = window.innerHeight;
    const k = fast ? 0.75 : 1;
    const ctx = gsap.context(() => {
      const tl = gsap.timeline();
      items.forEach((b, i) => {
        const box = boxes[i];
        const at = (box.row * 0.14 + Math.random() * 0.26) * k;
        const fall = (0.78 + Math.random() * 0.2) * k;
        tl.fromTo(b, { y: -(box.y + h * 1.8 + Math.random() * vh * 0.35), rotation: gsap.utils.random(-24, 24) }, { y: 0, rotation: box.tilt, duration: fall, ease: "power2.in" }, at)
          // the thud: cardboard gives a little as it lands on the carton below, then settles
          .to(b, { scaleY: 0.94, scaleX: 1.025, duration: 0.1, ease: "power1.out", transformOrigin: "50% 100%" }, at + fall)
          .to(b, { scaleY: 1, scaleX: 1, duration: 0.6, ease: "elastic.out(1, 0.5)" }, at + fall + 0.1);
      });
      // a backdrop behind the pile, so the gaps between boxes never show the page being swapped
      tl.to(".rain-back", { opacity: 1, duration: 0.4, ease: "power1.in" }, ">-0.6");
      tl.add(() => cb.current.onCovered(), "+=0.05");
      // let the new page paint under the pile before it falls away
      tl.to({}, { duration: 0.5 });
      tl.addLabel("drop");
      tl.to(".rain-back", { opacity: 0, duration: 0.5, ease: "power1.out" }, "drop");
      items.forEach((b, i) => {
        const box = boxes[i];
        tl.to(b, { y: `+=${vh + h * 2}`, rotation: gsap.utils.random(-40, 40), x: `+=${gsap.utils.random(-60, 60)}`, duration: (0.95 + Math.random() * 0.3) * k, ease: "power2.in" }, `drop+=${(box.row * 0.075 + Math.random() * 0.18) * k}`);
      });
      tl.add(() => cb.current.onDone());
    }, el);
    return () => ctx.revert();
  }, [boxes, h, fast]);

  return (
    <div className="box-rain" ref={root} aria-hidden="true">
      <div className="rain-back" />
      {boxes.map((b, i) => (
        <div key={i} className="rain-box carton" style={{ left: b.x, top: b.y, width: w, height: h }}>
          <Carton logo={b.logo} tx={b.tx} ty={b.ty} tone={b.tone} label={b.label} />
        </div>
      ))}
    </div>
  );
}
