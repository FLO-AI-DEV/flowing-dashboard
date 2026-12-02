import { Fragment, createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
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
  /** how far in front of (+) or behind (-) the wall this carton sits, so the pile is staggered in depth */
  z: number;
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
        // most cartons sit on the wall; some are pushed back into the godown, a few stand proud toward the camera
        z: (() => {
          const d = Math.random();
          return d < 0.28 ? rnd(-240, -140) : d < 0.78 ? rnd(-30, 30) : rnd(70, 150);
        })(),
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

/** A whole carton in CSS 3D: the printed front, the taped top flaps, two sides, the back and the bottom, each cut
 *  from the same kraft board and lit differently, so it reads as a solid box from any angle while it tumbles. */
export function Carton3D({ w, h, d, logo, tx = 0, ty = 0, tone = 1, label = null, style }: { w: number; h: number; d: number; logo: string; tx?: number; ty?: number; tone?: number; label?: "left" | "right" | null; style?: React.CSSProperties }) {
  const vars = { "--w": `${w}px`, "--h": `${h}px`, "--d": `${d}px`, "--tx": `${tx}px`, "--ty": `${ty}px`, "--tone": tone, ...style } as React.CSSProperties;
  return (
    <div className="c3" style={vars}>
      <div className="c3-face c3-back" />
      <div className="c3-face c3-bottom" />
      <div className="c3-face c3-left">
        <span className="c3-edge" />
      </div>
      <div className="c3-face c3-right">
        <span className="c3-edge" />
      </div>
      <div className="c3-face c3-top">
        <span className="c3-flap-seam" />
        <span className="c3-top-tape" />
      </div>
      <div className="c3-face c3-front carton">
        <Carton logo={logo} tx={tx} ty={ty} label={label} />
      </div>
    </div>
  );
}

function BoxRain({ fast, onCovered, onDone }: { fast: boolean; onCovered: () => void; onDone: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  const [{ w, h, boxes }] = useState(() => layout(window.innerWidth, window.innerHeight));
  const d = Math.round(h * 0.72);
  const cb = useRef({ onCovered, onDone });
  cb.current = { onCovered, onDone };

  useEffect(() => {
    const el = root.current!;
    const items = gsap.utils.toArray<HTMLElement>(".rain-box", el);
    const shadows = gsap.utils.toArray<HTMLElement>(".rain-shadow", el);
    const vh = window.innerHeight;
    const rnd = gsap.utils.random;
    const k = fast ? 0.8 : 1;
    const ctx = gsap.context(() => {
      const tl = gsap.timeline();
      let landed = 0;
      items.forEach((b, i) => {
        const box = boxes[i];
        const at = (box.row * 0.1 + Math.random() * 0.2) * k;
        const fall = (0.62 + Math.random() * 0.14) * k;
        landed = Math.max(landed, at + fall);
        gsap.set([b, shadows[i]], { z: box.z });
        // its shadow on whatever is below: wide and faint while it is high, tight and dark as it lands
        tl.fromTo(shadows[i], { opacity: 0, scaleX: 1.7, scaleY: 2.2 }, { opacity: 1, scaleX: 1, scaleY: 1, duration: fall, ease: "power2.in" }, at);
        // each carton tumbles in 3D on the way down and lands square on the one below
        tl.fromTo(b, { y: -(box.y + h * 2 + Math.random() * vh * 0.3) }, { y: 0, duration: fall, ease: "power2.in" }, at)
          .fromTo(b, { rotationX: rnd(-75, 75), rotationY: rnd(-80, 80), rotation: rnd(-25, 25) }, { rotationX: 0, rotationY: 0, rotation: box.tilt, duration: fall, ease: "power1.inOut" }, at)
          // the thud: the board gives a little, then settles
          .to(b, { scaleY: 0.95, scaleX: 1.02, duration: 0.08, ease: "power1.out", transformOrigin: "50% 100%" }, at + fall)
          .to(b, { scaleY: 1, scaleX: 1, duration: 0.45, ease: "elastic.out(1, 0.55)" }, at + fall + 0.08);
      });
      // a backdrop behind the pile, so the gaps between cartons never show the page being swapped
      tl.to(".rain-back", { opacity: 1, duration: 0.3, ease: "power1.in" }, landed - 0.35);
      // swap the page the moment the last carton lands, then clear straight away
      tl.add(() => cb.current.onCovered(), landed);
      tl.addLabel("drop", landed + 0.12);
      tl.to(".rain-back", { opacity: 0, duration: 0.3, ease: "power1.out" }, "drop");
      tl.to(shadows, { opacity: 0, duration: 0.2, ease: "power1.out" }, "drop");
      items.forEach((b, i) => {
        const box = boxes[i];
        tl.to(
          b,
          { y: `+=${vh + h * 2.5}`, x: `+=${rnd(-80, 80)}`, rotationX: rnd(-70, 70), rotationY: rnd(-60, 60), rotation: rnd(-35, 35), duration: (0.62 + Math.random() * 0.2) * k, ease: "power2.in" },
          `drop+=${(box.row * 0.04 + Math.random() * 0.1) * k}`,
        );
      });
      tl.add(() => cb.current.onDone());
    }, el);
    return () => ctx.revert();
  }, [boxes, h, fast]);

  const mid = window.innerWidth / 2;
  return (
    <div className="box-rain" ref={root} aria-hidden="true">
      <div className="rain-back" />
      {boxes.map((b, i) => {
        // nearer cartons are drawn over farther ones; within a depth, higher rows and cartons nearer the middle
        // come first: that is how the sides overlap in perspective
        const layer = b.z < -100 ? 0 : b.z > 60 ? 2 : 1;
        const z = layer * 100000 + b.row * 1000 + 900 - Math.round(Math.abs(b.x + w / 2 - mid) / 4);
        // the far ones sit in the godown's gloom, the near ones catch more light
        const tone = b.tone * (b.z < -100 ? 0.8 : b.z > 60 ? 1.06 : 1);
        return (
          <Fragment key={i}>
            <div className="rain-shadow" style={{ left: b.x - w * 0.06, top: b.y + h * 0.82, width: w * 1.12, height: h * 0.42, zIndex: z - 1 }} />
            <div className="rain-box" style={{ left: b.x, top: b.y, width: w, height: h, zIndex: z }}>
              <Carton3D w={w} h={h} d={d} logo={b.logo} tx={b.tx} ty={b.ty} tone={tone} label={b.label} />
            </div>
          </Fragment>
        );
      })}
    </div>
  );
}
