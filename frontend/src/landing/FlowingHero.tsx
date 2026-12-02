import { Compass, Earth, Globe, Landmark, Map as MapIcon, MapPin, Navigation, Plane, Ship, type LucideIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type SVGProps } from "react";
import { gsap, reduced, useGSAP } from "./motion";

/*
  The big FLOWING of the landing page, built letter by letter before it settles into plain type:
    F  from numbers that fly in and scramble until they land (the dashboard is numbers first)
    L  from 3D cardboard cartons, stamped with the FLO mark, that drop and stack (dispatch)
    O  from clients, who spiral in and close the ring (customers)
    WING  from currencies, country codes, globes, maps, pins, planes and ships that fly in along trade routes (export)
  Each letter turns into solid type as soon as its pieces have landed. Positions come from the real glyphs: every
  letter is drawn once on a canvas, fattened a little so the hairlines of the serif hold pieces too, and sampled on a
  grid. Everything lives in one SVG, so it scales with the page.
*/

const WORD = "FLOWING";
const SIZE = 200; // font units: the SVG viewBox is in these
const WEIGHT = 600;
const TRACK = 8;
/** stretches the whole build: every piece starts and travels this much slower than the base timings below */
const SLOW = 1.3;
const FAMILY = '"Bodoni Moda Variable", "Bodoni Moda", Didot, Georgia, serif';
const FONT = `${WEIGHT} ${SIZE}px ${FAMILY}`;

type Kind = "num" | "box" | "person" | "world";
const KIND_OF = (i: number): Kind => (i === 0 ? "num" : i === 1 ? "box" : i === 2 ? "person" : "world");
// grid step and how far the glyph is fattened, per kind (font units)
const STEP: Record<Kind, number> = { num: 8.5, box: 15, person: 13, world: 13 };
const GROW: Record<Kind, number> = { num: 4, box: 6, person: 5, world: 5 };

// the export world: where the cartons go and what they are paid in
const WORLD_ICONS: LucideIcon[] = [Globe, Earth, MapIcon, MapPin, Plane, Ship, Compass, Navigation, Landmark];
const CURRENCIES = ["$", "€", "£", "¥", "₹", "₩", "₽", "₺", "฿", "₣", "₫", "₱"];
const COUNTRIES = ["IN", "US", "UK", "AE", "FR", "DE", "SG", "JP", "AU", "CA", "IT", "SA", "NL", "ZA", "BD", "NP"];

// lucide dropped its brand marks, so the Instagram glyph is drawn here in the same 24px stroke style
const Instagram = (props: SVGProps<SVGSVGElement>) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" {...props}>
    <rect x="2.5" y="2.5" width="19" height="19" rx="5.5" />
    <circle cx="12" cy="12" r="4.3" />
    <circle cx="17.4" cy="6.6" r="0.9" fill="#d62976" stroke="none" />
  </svg>
);

type WorldPiece =
  | { type: "icon"; icon: LucideIcon; tone: string }
  | { type: "insta" }
  | { type: "cur"; ch: string; tone: string }
  | { type: "code"; code: string };

function worldPiece(seed: number): WorldPiece {
  const n = Math.floor(seed * 1000);
  const tone = n % 3 === 0 ? "gold" : n % 3 === 1 ? "accent" : "brand";
  if (seed < 0.12) return { type: "insta" };
  if (seed < 0.4) return { type: "icon", icon: WORLD_ICONS[n % WORLD_ICONS.length], tone };
  if (seed < 0.75) return { type: "cur", ch: CURRENCIES[n % CURRENCIES.length], tone };
  return { type: "code", code: COUNTRIES[n % COUNTRIES.length] };
}

interface Glyph {
  ch: string;
  x: number;
  l: number;
  r: number;
}

interface Geo {
  glyphs: Glyph[];
  asc: number;
  desc: number;
  vb: [number, number, number, number];
}

interface Part {
  kind: Kind;
  letter: number;
  tx: number;
  ty: number;
  start: number;
  dur: number;
  // per-piece randomness, fixed at build time
  fx: number;
  fy: number;
  fr: number;
  seed: number;
}

function measure(): Geo {
  const ctx = document.createElement("canvas").getContext("2d")!;
  ctx.font = FONT;
  let x = 0;
  let asc = 0;
  let desc = 0;
  const glyphs = [...WORD].map((ch) => {
    const m = ctx.measureText(ch);
    const g = { ch, x, l: m.actualBoundingBoxLeft, r: m.actualBoundingBoxRight };
    asc = Math.max(asc, m.actualBoundingBoxAscent);
    desc = Math.max(desc, m.actualBoundingBoxDescent);
    x += m.width + TRACK;
    return g;
  });
  const left = Math.min(...glyphs.map((g) => g.x - g.l));
  const right = Math.max(...glyphs.map((g) => g.x + g.r));
  const pad = 8;
  return { glyphs, asc, desc, vb: [left - pad, -asc - pad, right - left + 2 * pad, asc + desc + 2 * pad] };
}

/** Grid points inside one letter (baseline at y = 0), from the glyph fattened by `grow`. */
function sample(g: Glyph, geo: Geo, step: number, grow: number): [number, number][] {
  const pad = Math.ceil(grow) + 4;
  const w = Math.ceil(g.l + g.r) + 2 * pad;
  const h = Math.ceil(geo.asc + geo.desc) + 2 * pad;
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d", { willReadFrequently: true })!;
  ctx.font = FONT;
  ctx.lineWidth = grow * 2;
  ctx.lineJoin = "round";
  const ox = pad + g.l;
  const oy = pad + geo.asc;
  ctx.fillText(g.ch, ox, oy);
  if (grow) ctx.strokeText(g.ch, ox, oy);
  const px = ctx.getImageData(0, 0, w, h).data;
  const out: [number, number][] = [];
  let row = 0;
  for (let y = step / 2; y < h; y += step, row++) {
    // every other row shifted half a step: a tighter, less mechanical packing
    for (let x = step / 2 + (row % 2 ? step / 2 : 0); x < w; x += step) {
      if (px[(Math.floor(y) * w + Math.floor(x)) * 4 + 3] > 140) out.push([g.x + x - ox, y - oy]);
    }
  }
  return out;
}

function build(geo: Geo, scaleStep: number): Part[] {
  const rnd = gsap.utils.random;
  const parts: Part[] = [];
  const wingL = geo.glyphs[3].x;
  const wingR = geo.glyphs[6].x + geo.glyphs[6].r;
  geo.glyphs.forEach((g, letter) => {
    const kind = KIND_OF(letter);
    const pts = sample(g, geo, STEP[kind] * scaleStep, GROW[kind]);
    const cx = g.x + (g.r - g.l) / 2;
    const cy = -geo.asc / 2;
    const minY = Math.min(...pts.map((p) => p[1]));
    const maxY = Math.max(...pts.map((p) => p[1]));
    for (const [tx, ty] of pts) {
      const p: Part = { kind, letter, tx, ty, start: 0, dur: 1, fx: 0, fy: 0, fr: 0, seed: Math.random() };
      if (kind === "num") {
        // numbers converge from a wide cloud, top of the letter first
        const a = rnd(0, Math.PI * 2);
        const d = rnd(160, 420);
        p.fx = tx + Math.cos(a) * d;
        p.fy = ty + Math.sin(a) * d * 0.6;
        p.fr = rnd(-90, 90);
        p.start = 0.05 + ((ty - minY) / (maxY - minY || 1)) * 0.55 + rnd(0, 0.35);
        p.dur = rnd(0.9, 1.2);
      } else if (kind === "box") {
        // boxes drop from above the word and stack from the floor up
        p.fx = rnd(-18, 18);
        p.fy = ty - rnd(280, 420);
        p.fr = rnd(-35, 35);
        p.start = 0.75 + ((maxY - ty) / (maxY - minY || 1)) * 0.95 + rnd(0, 0.12);
        p.dur = rnd(0.7, 0.85);
      } else if (kind === "person") {
        // clients spiral in around the O and close the ring
        const ang = Math.atan2(ty - cy, tx - cx);
        p.fx = ang;
        p.fy = Math.hypot(tx - cx, ty - cy);
        p.fr = rnd(2, 3.2); // radians of spin on the way in
        p.start = 1.5 + (((ang + Math.PI * 1.5) % (Math.PI * 2)) / (Math.PI * 2)) * 0.8 + rnd(0, 0.15);
        p.dur = rnd(1, 1.25);
      } else {
        // money, countries and routes fly in from the right along arcs, like flights landing, letter after letter
        p.fx = tx + rnd(240, 560);
        p.fy = ty + rnd(-320, 220);
        p.fr = rnd(-60, 60);
        p.start = 2.1 + ((tx - wingL) / (wingR - wingL)) * 1.25 + rnd(0, 0.3);
        p.dur = rnd(0.85, 1.05);
      }
      p.start *= SLOW;
      p.dur *= SLOW;
      parts.push(p);
    }
  });
  return parts;
}

function digit() {
  return Math.random() < 0.08 ? "₹" : String(Math.floor(Math.random() * 10));
}

/** The O's centre, for the clients' spiral */
function ringCentre(geo: Geo): [number, number] {
  const g = geo.glyphs[2];
  return [g.x + (g.r - g.l) / 2, -geo.asc / 2];
}

export function FlowingHero({ play, onBuilt }: { play: boolean; onBuilt?: () => void }) {
  const [geo, setGeo] = useState<Geo | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const parts = useRef<(SVGGElement | null)[]>([]);
  const glyphEls = useRef<(SVGTextElement | null)[]>([]);
  const built = useRef(onBuilt);
  built.current = onBuilt;

  useEffect(() => {
    let live = true;
    document.fonts
      .load(FONT)
      .catch(() => undefined)
      .then(() => live && setGeo(measure()));
    return () => {
      live = false;
    };
  }, []);

  // fewer, larger pieces on small screens
  const list = useMemo(() => (geo ? build(geo, window.innerWidth < 700 ? 1.35 : 1) : []), [geo]);

  useGSAP(
    () => {
      if (!geo || !play) return;
      const glyphs = glyphEls.current;
      const els = parts.current;
      if (reduced()) {
        gsap.set(glyphs, { opacity: 1 });
        gsap.set(els, { opacity: 0 });
        built.current?.();
        return;
      }
      const ease = {
        num: gsap.parseEase("expo.out"),
        fall: gsap.parseEase("bounce.out"),
        tilt: gsap.parseEase("power2.out"),
        spiral: gsap.parseEase("power3.out"),
        sweep: gsap.parseEase("power3.out"),
        pop: gsap.parseEase("back.out(2.2)"),
      };
      const [rcx, rcy] = ringCentre(geo);
      // a letter turns solid once its last piece has landed
      const solidAt = geo.glyphs.map((_, i) => Math.max(...list.filter((p) => p.letter === i).map((p) => p.start + p.dur)) + 0.05);
      const total = Math.max(...solidAt) + 1.2;
      const clamp = gsap.utils.clamp(0, 1);
      let frame = 0;
      const nums = list.map((p, i) => (p.kind === "num" ? (els[i]?.firstChild as SVGTextElement | null) : null));

      const render = (t: number) => {
        frame++;
        for (let i = 0; i < list.length; i++) {
          const p = list[i];
          const el = els[i];
          if (!el) continue;
          const k = clamp((t - p.start) / p.dur);
          const fade = clamp((t - solidAt[p.letter]) / 0.9);
          if (k <= 0 || fade >= 1) {
            el.setAttribute("opacity", "0");
            continue;
          }
          let x: number;
          let y: number;
          let r: number;
          let s: number;
          let o: number;
          if (p.kind === "num") {
            const e = ease.num(k);
            x = p.fx + (p.tx - p.fx) * e;
            y = p.fy + (p.ty - p.fy) * e;
            r = p.fr * (1 - e);
            s = 2.2 - 1.2 * e;
            o = clamp(k * 3);
            const n = nums[i];
            if (n && k < 0.82 && (frame + i) % 4 === 0) n.textContent = digit();
          } else if (p.kind === "box") {
            const e = ease.tilt(k);
            x = p.tx + p.fx * (1 - e);
            y = p.fy + (p.ty - p.fy) * ease.fall(k);
            r = p.fr * (1 - e);
            s = 1;
            o = clamp(k * 6);
          } else if (p.kind === "person") {
            const e = ease.spiral(k);
            const a = p.fx - p.fr * (1 - e);
            const d = p.fy * (2.6 - 1.6 * e);
            x = rcx + Math.cos(a) * d;
            y = rcy + Math.sin(a) * d;
            r = 0;
            s = 0.35 + 0.65 * e;
            o = clamp(k * 4);
          } else {
            const e = ease.sweep(k);
            const cx = (p.fx + p.tx) / 2;
            const cy = Math.min(p.fy, p.ty) - 140;
            const u = 1 - e;
            x = u * u * p.fx + 2 * u * e * cx + e * e * p.tx;
            y = u * u * p.fy + 2 * u * e * cy + e * e * p.ty;
            r = p.fr * u;
            s = Math.max(0, ease.pop(clamp(k * 1.4)));
            o = clamp(k * 3);
          }
          // condensing into the solid letter: shrink and fade
          s *= 1 - 0.55 * fade;
          o *= 1 - fade;
          el.setAttribute("transform", `translate(${x.toFixed(2)} ${y.toFixed(2)}) rotate(${r.toFixed(1)}) scale(${s.toFixed(3)})`);
          el.setAttribute("opacity", o.toFixed(3));
        }
        for (let i = 0; i < glyphs.length; i++) {
          const g = glyphs[i];
          if (!g) continue;
          const v = clamp((t - solidAt[i] + 0.15) / 0.95);
          g.style.opacity = String(v);
          g.style.transform = `translateY(${((1 - v) * 6).toFixed(2)}px)`;
        }
      };

      const clock = { t: 0 };
      render(0);
      let told = false;
      gsap.to(clock, {
        t: total,
        duration: total,
        ease: "none",
        onUpdate: () => {
          render(clock.t);
          // hand over to the copy a little before the last letters have quite settled
          if (!told && clock.t > solidAt[6] + 0.2) {
            told = true;
            built.current?.();
          }
        },
        onComplete: () => {
          for (const n of nums) if (n) n.textContent = "";
        },
      });
    },
    { scope: svg, dependencies: [geo, play] },
  );

  if (!geo) return <div className="flowing-hero" style={{ aspectRatio: "1100 / 190" }} aria-hidden="true" />;
  const [vx, vy, vw, vh] = geo.vb;
  return (
    <div className="flowing-hero" style={{ aspectRatio: `${vw} / ${vh}` }} aria-hidden="true">
      <svg ref={svg} viewBox={`${vx} ${vy} ${vw} ${vh}`} className="fw-svg">
        <defs>
          <linearGradient id="fw-insta" x1="0" y1="1" x2="1" y2="0">
            <stop offset="0" stopColor="#feda75" />
            <stop offset="0.3" stopColor="#fa7e1e" />
            <stop offset="0.55" stopColor="#d62976" />
            <stop offset="0.8" stopColor="#962fbf" />
            <stop offset="1" stopColor="#4f5bd5" />
          </linearGradient>
          <pattern id="fw-kraft-pat" patternUnits="userSpaceOnUse" width="48" height="48">
            <image href="/brand/box/kraft.jpg" width="48" height="48" />
          </pattern>
          <symbol id="fw-box" viewBox="0 0 20 20">
            {/* front */}
            <path d="M0 6 H14 V20 H0 Z" fill="url(#fw-kraft-pat)" />
            <path d="M0 6 H14 V20 H0 Z" className="fw-shade-front" />
            {/* top, lit */}
            <path d="M0 6 L6 0 H20 L14 6 Z" fill="url(#fw-kraft-pat)" />
            <path d="M0 6 L6 0 H20 L14 6 Z" className="fw-shade-top" />
            {/* side, in shadow */}
            <path d="M14 6 L20 0 V14 L14 20 Z" fill="url(#fw-kraft-pat)" />
            <path d="M14 6 L20 0 V14 L14 20 Z" className="fw-shade-side" />
            {/* tape along the flap seam and down the front */}
            <path d="M5.8 6 L11.8 0 H14.2 L8.2 6 Z M5.8 6 H8.2 V9.6 H5.8 Z" className="fw-tape" />
            <image href="/brand/flo-letters-navy.png" x="2" y="11.4" width="10" height="3.7" preserveAspectRatio="xMidYMid meet" opacity="0.8" style={{ mixBlendMode: "multiply" }} />
            <path d="M0 6 H14 V20 H0 Z M0 6 L6 0 H20 L14 6 M14 6 L20 0 V14 L14 20" className="fw-edge" />
          </symbol>
          <symbol id="fw-person" viewBox="0 0 20 20">
            <circle cx="10" cy="6.4" r="4.2" />
            <path d="M2.2 19.4 C 2.8 12.6, 17.2 12.6, 17.8 19.4 Z" />
          </symbol>
        </defs>
        <g className="fw-type">
          {geo.glyphs.map((g, i) => (
            <text
              key={i}
              ref={(el) => {
                glyphEls.current[i] = el;
              }}
              x={g.x}
              y={0}
              className={i < 3 ? "fw-flo" : "fw-wing"}
              style={{ font: FONT, opacity: 0 }}
            >
              {g.ch}
            </text>
          ))}
        </g>
        <g className="fw-parts">
          {list.map((p, i) => {
            const ref = (el: SVGGElement | null) => {
              parts.current[i] = el;
            };
            const s = STEP[p.kind] * (window.innerWidth < 700 ? 1.35 : 1);
            if (p.kind === "num")
              return (
                <g key={i} ref={ref} opacity="0" className="fw-num">
                  <text textAnchor="middle" dominantBaseline="central" fontSize={s * 1.25}>
                    {digit()}
                  </text>
                </g>
              );
            if (p.kind === "box")
              return (
                <g key={i} ref={ref} opacity="0">
                  <use href="#fw-box" x={-s * 0.52} y={-s * 0.52} width={s * 1.04} height={s * 1.04} />
                </g>
              );
            if (p.kind === "person")
              return (
                <g key={i} ref={ref} opacity="0" className={p.seed < 0.35 ? "fw-person alt" : "fw-person"}>
                  <use href="#fw-person" x={-s * 0.5} y={-s * 0.5} width={s} height={s} />
                </g>
              );
            const wp = worldPiece(p.seed);
            if (wp.type === "cur")
              return (
                <g key={i} ref={ref} opacity="0" className={`fw-world cur ${wp.tone}`}>
                  <text textAnchor="middle" dominantBaseline="central" fontSize={s * 1.15}>
                    {wp.ch}
                  </text>
                </g>
              );
            if (wp.type === "code")
              return (
                <g key={i} ref={ref} opacity="0" className="fw-world code">
                  <rect x={-s * 0.62} y={-s * 0.38} width={s * 1.24} height={s * 0.76} rx={s * 0.18} />
                  <text textAnchor="middle" dominantBaseline="central" fontSize={s * 0.5}>
                    {wp.code}
                  </text>
                </g>
              );
            if (wp.type === "insta")
              return (
                <g key={i} ref={ref} opacity="0" className="fw-world insta">
                  <Instagram x={-s * 0.5} y={-s * 0.5} width={s} height={s} strokeWidth={2.4} stroke="url(#fw-insta)" />
                </g>
              );
            const Icon = wp.icon;
            return (
              <g key={i} ref={ref} opacity="0" className={`fw-world ${wp.tone}`}>
                <Icon x={-s * 0.5} y={-s * 0.5} width={s} height={s} strokeWidth={2.2} />
              </g>
            );
          })}
        </g>
      </svg>
    </div>
  );
}
