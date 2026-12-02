import {
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  ClipboardList,
  Globe,
  IndianRupee,
  MessageCircleQuestion,
  Moon,
  PackageCheck,
  ReceiptText,
  Sun,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useDashboard, useStatus } from "../api/hooks";
import type { ClientsData, EnquiriesData, HomeData, Kpi, PoOverview, StatusData } from "../api/types";
import { ago, fmtKpi } from "../lib/format";
import { useTheme } from "../lib/theme";
import { Carton3D, useBoxRain } from "./BoxRain";
import { FlowingHero } from "./FlowingHero";
import { LABELS, markEntered } from "./labels";
import { LogoMark } from "./LogoMark";
import { gsap, reduced, ScrollTrigger, SplitText, useGSAP } from "./motion";
import "./landing.css";

const FOOT = [
  {
    title: "Orders",
    links: [
      { to: "/", label: "Today" },
      { to: "/orders", label: "Orders" },
      { to: "/clients", label: "Clients" },
      { to: "/team", label: "Team" },
    ],
  },
  {
    title: "Follow-up",
    links: [
      { to: "/payments", label: "PO follow-up" },
      { to: "/enquiries", label: "Enquiries" },
      { to: "/returns", label: "Sales returns" },
    ],
  },
];

const ASK = ["Which POs are overdue for payment?", "How many orders are still to bill today?", "Which client has the most returns?"];

interface LiveCard {
  kpi: Kpi;
  to: string;
  area: string;
}

const pick = (list: Kpi[] | undefined, id: string) => list?.find((k) => k.id === id);

function pickCards(home?: HomeData, po?: PoOverview, enq?: EnquiriesData, cl?: ClientsData): LiveCard[] {
  const out: LiveCard[] = [];
  const add = (k: Kpi | undefined, to: string, area: string) => k && out.push({ kpi: k, to, area });
  add(pick(home?.kpis, "today"), "/orders", "Orders");
  add(pick(home?.kpis, "open"), "/orders", "Orders");
  add(pick(po?.kpis, "open"), "/payments", "PO follow-up");
  add(pick(enq?.kpis, "today"), "/enquiries", "Enquiries");
  add(pick(cl?.kpis, "clients"), "/clients", "Clients");
  return out;
}

interface Stop {
  key: string;
  icon: LucideIcon;
  name: string;
  value: number | null;
  fmt: Kpi["format"];
  label: string;
  line: string;
  chips: string[];
  to: string;
}

/** The route of one order, each stop carrying today's real number from the sheets. */
function route(home?: HomeData, po?: PoOverview, enq?: EnquiriesData, cl?: ClientsData): Stop[] {
  const num = (k: Kpi | undefined) => (k && typeof k.value === "number" ? k.value : null);
  const billed = home?.pipeline.find((p) => p.key === "done");
  return [
    {
      key: "enquiry",
      icon: MessageCircleQuestion,
      name: "Enquiry",
      value: num(pick(enq?.kpis, "today")),
      fmt: "int",
      label: "enquiries today",
      line: "A client calls, writes in a group or messages. Every enquiry is logged and picked up.",
      chips: enq?.by_source.map((s) => s.source) ?? [],
      to: "/enquiries",
    },
    {
      key: "order",
      icon: ClipboardList,
      name: "Order",
      value: num(pick(home?.kpis, "today")),
      fmt: "int",
      label: `orders today${pick(home?.kpis, "today")?.hint ? ` · ${pick(home?.kpis, "today")?.hint}` : ""}`,
      line: "The sales team books it on the order sheet, cash, credit or Mumbai.",
      chips: home?.channels.map((c) => c.channel) ?? [],
      to: "/orders",
    },
    {
      key: "po",
      icon: ReceiptText,
      name: "PO",
      value: num(pick(po?.kpis, "open")),
      fmt: "int",
      label: `open POs${pick(po?.kpis, "open")?.hint ? ` · ${pick(po?.kpis, "open")?.hint}` : ""}`,
      line: "A PO goes to the client, and the calling team follows each one until it is paid.",
      chips: [],
      to: "/payments",
    },
    {
      key: "paid",
      icon: IndianRupee,
      name: "Payment",
      value: num(pick(po?.kpis, "paid_today")),
      fmt: "int",
      label: `paid today${pick(po?.kpis, "paid_today")?.hint ? ` · ${pick(po?.kpis, "paid_today")?.hint}` : ""}`,
      line: "Money in, the PO closes, and the order is clear to bill.",
      chips: [],
      to: "/payments",
    },
    {
      key: "bill",
      icon: PackageCheck,
      name: "Bill and dispatch",
      value: billed?.count ?? null,
      fmt: "int",
      label: "billed this month",
      line: home ? `Billed, packed into cartons and sent off. Today: ${home.close.done} of ${home.close.received} done before ${home.close.cutoff}.` : "Billed, packed into cartons and sent off.",
      chips: [],
      to: "/",
    },
    {
      key: "client",
      icon: Globe,
      name: "Clients and export",
      value: num(pick(cl?.kpis, "clients")),
      fmt: "int",
      label: "clients served",
      line: "From Jaipur to shops across India, and out to the world with FLO Export.",
      chips: [],
      to: "/clients",
    },
  ];
}

function syncLine(st: StatusData | undefined): { ok: number; total: number; when: string } | null {
  if (!st) return null;
  const all = Object.values(st.sources);
  const ok = all.filter((s) => s.ok).length;
  const latest = all.map((s) => s.synced_at).filter(Boolean).sort().pop() ?? null;
  return { ok, total: all.length, when: latest ? ago(latest) : "just now" };
}

/** Count a live number up from zero, once. */
function countUp(el: HTMLElement | null) {
  if (!el || el.dataset.done || el.dataset.count === undefined || reduced()) return;
  el.dataset.done = "1";
  const target = Number(el.dataset.count);
  const fmt = el.dataset.fmt as Kpi["format"];
  const o = { v: 0 };
  const show = () => (el.textContent = fmtKpi(fmt === "int" || fmt === "inr" ? Math.round(o.v) : o.v, fmt).value);
  show();
  // started on the next frame, outside whichever GSAP context fired this, so reverting that context (a re-render,
  // React's dev double-mount) can never cancel the count halfway and leave a 0 on screen
  requestAnimationFrame(() => gsap.to(o, { v: target, duration: 2.2, ease: "expo.out", onUpdate: show }));
}

function arrive(stop: HTMLElement) {
  stop.classList.add("on");
  // the carton hops as it reaches the stop
  if (!reduced()) gsap.fromTo(".route-carton", { y: 0 }, { y: -16, duration: 0.28, ease: "power2.out", yoyo: true, repeat: 1, overwrite: true });
  countUp(stop.querySelector<HTMLElement>("[data-count]"));
}

export default function Landing({ ready = true }: { ready?: boolean }) {
  const root = useRef<HTMLDivElement>(null);
  const { go, active: raining } = useBoxRain();
  const { resolved, toggle } = useTheme();
  const status = useStatus();
  const home = useDashboard<HomeData>("/home", {});
  const po = useDashboard<PoOverview>("/po", {});
  const enq = useDashboard<EnquiriesData>("/enquiries", {});
  const cl = useDashboard<ClientsData>("/clients", {});
  const cards = useMemo(() => pickCards(home.data, po.data, enq.data, cl.data), [home.data, po.data, enq.data, cl.data]);
  const stops = useMemo(() => route(home.data, po.data, enq.data, cl.data), [home.data, po.data, enq.data, cl.data]);
  const sync = syncLine(status.data);
  const [built, setBuilt] = useState(false);
  const play = ready && !raining;

  useEffect(() => {
    document.title = "Flo-Wing · Let the fashion flo";
  }, []);

  const open = (to: string) => {
    markEntered();
    go(to);
  };

  // the copy comes in once FLOWING has built itself
  useGSAP(
    () => {
      if (!built) return;
      if (reduced()) {
        gsap.set([".hero-line", ".hero-sub", ".hero-cta", ".hero-corner", ".land-nav"], { opacity: 1, y: 0 });
        return;
      }
      const line = new SplitText(".hero-line", { type: "words", mask: "words" });
      gsap
        .timeline()
        .from(".land-nav > *", { opacity: 0, y: -10, stagger: 0.1, duration: 1, ease: "power3.out" }, 0)
        .from(line.words, { yPercent: 110, duration: 1.3, stagger: 0.12, ease: "expo.out" }, 0.15)
        .from(".hero-sub", { opacity: 0, y: 14, duration: 1.2, ease: "power3.out" }, 0.75)
        .from(".hero-cta", { opacity: 0, y: 14, scale: 0.96, duration: 1.2, ease: "expo.out" }, 1.1)
        .from(".hero-corner", { opacity: 0, duration: 1.2, stagger: 0.15 }, 1.5);
      return () => line.revert();
    },
    { scope: root, dependencies: [built] },
  );

  // section entrances, the marquee and the footer
  useGSAP(
    () => {
      if (reduced()) return;
      gsap.utils.toArray<HTMLElement>(".reveal").forEach((sec) => {
        gsap.from(sec.querySelectorAll(".rv"), {
          opacity: 0,
          y: 28,
          duration: 1.25,
          stagger: 0.12,
          ease: "power3.out",
          scrollTrigger: { trigger: sec, start: "top 78%", once: true },
        });
      });
      // the bar slips away while reading down, and comes back on the way up
      ScrollTrigger.create({
        start: 120,
        onUpdate: (st) => root.current?.querySelector(".land-nav")?.classList.toggle("away", st.direction === 1 && st.scroll() > 400),
      });
      gsap.utils.toArray<HTMLElement>(".marquee-track").forEach((t, i) => {
        gsap.fromTo(t, { xPercent: i % 2 ? -50 : 0 }, { xPercent: i % 2 ? 0 : -50, duration: 70, ease: "none", repeat: -1 });
      });
      gsap.from(".foot-flo", { yPercent: 40, opacity: 0, duration: 1.7, ease: "expo.out", scrollTrigger: { trigger: ".foot-flo", start: "top 95%", once: true } });
      gsap.from(".foot-brand > *, .foot-cols > div", { opacity: 0, y: 24, stagger: 0.1, duration: 1.25, ease: "power3.out", scrollTrigger: { trigger: ".land-foot", start: "top 80%", once: true } });
    },
    { scope: root },
  );

  // the route: pinned, the stops slide past while a carton rides the line and each number counts up as it arrives
  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add("(min-width: 900px) and (prefers-reduced-motion: no-preference)", () => {
        const track = root.current!.querySelector<HTMLElement>(".route-track")!;
        const dist = () => track.scrollWidth - window.innerWidth;
        const slide = gsap.to(track, {
          x: () => -dist(),
          ease: "none",
          scrollTrigger: { trigger: ".route", pin: ".route-pin", start: "top top", end: () => `+=${dist()}`, scrub: 0.8, invalidateOnRefresh: true, anticipatePin: 1 },
        });
        // the dashes run under the carton like a conveyor, in step with the stops
        gsap.to(".route-line", { backgroundPositionX: () => -dist(), ease: "none", scrollTrigger: { trigger: ".route", start: "top top", end: () => `+=${dist()}`, scrub: 0.8, invalidateOnRefresh: true } });
        gsap.utils.toArray<HTMLElement>(".stop").forEach((s) => {
          ScrollTrigger.create({
            trigger: s,
            containerAnimation: slide,
            start: "left 28%", // just past the carton (at 30%), so the first stop arrives on the first scroll, not on load
            onEnter: () => arrive(s),
            onLeaveBack: () => s.classList.remove("on"),
          });
        });
      });
      mm.add("(max-width: 899px), (prefers-reduced-motion: reduce)", () => {
        gsap.utils.toArray<HTMLElement>(".stop").forEach((s) => {
          ScrollTrigger.create({ trigger: s, start: "top 80%", once: true, onEnter: () => arrive(s) });
        });
      });
      return () => mm.revert();
    },
    { scope: root, dependencies: [stops.length] },
  );

  // live numbers count up the first time they come into view (the route's numbers count as their stop arrives)
  const counted = cards.length;
  useGSAP(
    () => {
      if (!counted || reduced()) return;
      root.current?.querySelectorAll<HTMLElement>(".bento [data-count]").forEach((el) => {
        ScrollTrigger.create({ trigger: el, start: "top 90%", once: true, onEnter: () => countUp(el) });
      });
    },
    { scope: root, dependencies: [counted] },
  );

  // a card leans toward the pointer
  const tilt = (e: React.PointerEvent<HTMLElement>) => {
    if (reduced() || e.pointerType !== "mouse") return;
    const el = e.currentTarget;
    const r = el.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width - 0.5;
    const y = (e.clientY - r.top) / r.height - 0.5;
    gsap.to(el, { rotateY: x * 6, rotateX: -y * 6, y: -4, duration: 0.5, ease: "power3.out", transformPerspective: 900 });
    el.style.setProperty("--mx", `${(x + 0.5) * 100}%`);
    el.style.setProperty("--my", `${(y + 0.5) * 100}%`);
  };
  const untilt = (e: React.PointerEvent<HTMLElement>) => gsap.to(e.currentTarget, { rotateY: 0, rotateX: 0, y: 0, duration: 0.7, ease: "elastic.out(1, 0.6)" });

  // the button follows the pointer a little
  const magnet = (e: React.PointerEvent<HTMLElement>) => {
    if (reduced() || e.pointerType !== "mouse") return;
    const r = e.currentTarget.getBoundingClientRect();
    gsap.to(e.currentTarget, { x: (e.clientX - r.left - r.width / 2) * 0.25, y: (e.clientY - r.top - r.height / 2) * 0.35, duration: 0.4, ease: "power3.out" });
  };
  const unmagnet = (e: React.PointerEvent<HTMLElement>) => gsap.to(e.currentTarget, { x: 0, y: 0, duration: 0.8, ease: "elastic.out(1, 0.5)" });

  const link = (to: string) => ({
    href: to,
    onClick: (e: React.MouseEvent) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      open(to);
    },
  });

  // the marquee: each row holds the labels three times over, then the whole set twice, so a -50% shift loops
  const rows = [LABELS, [...LABELS].reverse()];

  return (
    <div className={`land${built ? " is-built" : ""}`} ref={root}>
      <a className="skip" href="#numbers">
        Skip to content
      </a>
      <header className="land-nav">
        <a href="/welcome" className="land-brand" aria-label="Flo-Wing home" onClick={(e) => e.preventDefault()}>
          FLOWING
        </a>
        <nav className="land-links" aria-label="Sections">
          <a href="#numbers">Live numbers</a>
          <a href="#route">The route</a>
          <a href="#labels">The labels</a>
        </nav>
        <div className="land-actions">
          <button className="w-icon" onClick={toggle} aria-label={resolved === "dark" ? "Switch to light mode" : "Switch to dark mode"}>
            {resolved === "dark" ? <Sun /> : <Moon />}
          </button>
          <button className="w-btn ghost" onClick={() => open("/")}>
            Open dashboard
          </button>
        </div>
      </header>

      <section className="hero" aria-labelledby="hero-title">
        <h1 id="hero-title" className="hero-flowing">
          <span className="sr-only">Flo-Wing</span>
          <FlowingHero play={play} onBuilt={() => setBuilt(true)} />
        </h1>
        <div className="hero-copy">
          <p className="hero-line">Let the fashion flo.</p>
          <p className="hero-sub">FLO India's own intelligence. Every order, client, payment and dispatch, read live from the sheets and answered in one place.</p>
          <button className="w-btn primary hero-cta" onClick={() => open("/")} onPointerMove={magnet} onPointerLeave={unmagnet}>
            Open dashboard
            <ArrowRight aria-hidden="true" />
          </button>
        </div>
        <div className="hero-corner left">
          Orders, clients, export
          <br />
          Jaipur, India
        </div>
        <div className="hero-corner right" aria-live="polite">
          <span className={`pulse${sync && sync.ok < sync.total ? " warn" : ""}`} aria-hidden="true" />
          {sync ? (
            <>
              {sync.ok} of {sync.total} sheets in sync
              <br />
              updated {sync.when}
            </>
          ) : (
            <>
              Connecting to the sheets
              <br />
              one moment
            </>
          )}
        </div>
      </section>

      <section id="numbers" className="sec reveal" aria-labelledby="numbers-title">
        <div className="sec-head">
          <h2 id="numbers-title" className="rv">
            Every order, live.
          </h2>
          <p className="rv">These numbers are read from the Flo-Wing sheets right now. Nobody typed them in; when a sheet changes, this changes within a minute.</p>
        </div>
        <div className="bento">
          {cards.length === 0 &&
            Array.from({ length: 5 }, (_, i) => <div key={i} className={`card live-card skeleton${i === 0 ? " big" : ""}`} aria-hidden="true" />)}
          {cards.map((c, i) => {
            const f = fmtKpi(c.kpi.value, c.kpi.format);
            const n = typeof c.kpi.value === "number" ? c.kpi.value : null;
            return (
              <a key={c.kpi.id + i} {...link(c.to)} className={`card live-card rv${i === 0 ? " big" : ""}`} onPointerMove={tilt} onPointerLeave={untilt}>
                <span className="lc-area">{c.area}</span>
                <span className="lc-value">
                  <span data-count={n ?? undefined} data-fmt={c.kpi.format}>
                    {f.value}
                  </span>
                  {f.unit && <small>{f.unit}</small>}
                </span>
                <span className="lc-label">{c.kpi.label}</span>
                {c.kpi.hint && <span className="lc-hint">{c.kpi.hint}</span>}
                <ArrowUpRight className="lc-go" aria-hidden="true" />
              </a>
            );
          })}
          <div className="card ask-card rv" onPointerMove={tilt} onPointerLeave={untilt}>
            <h3>Ask in plain words.</h3>
            <p>The Flo-Wing assistant reads the same sheets. Open the dashboard and ask it anything, the way you would ask a colleague.</p>
            <ul>
              {ASK.map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      <section id="route" className="route" aria-labelledby="route-title">
        <div className="route-pin">
          <div className="route-head">
            <h2 id="route-title">From a call to a carton.</h2>
            <p>Follow one order down the line. Each stop shows today's real number, straight from the sheets.</p>
          </div>
          <div className="route-rail">
            <div className="route-line" aria-hidden="true">
              <span className="route-progress" />
            </div>
            <div className="route-carton" aria-hidden="true">
              <Carton3D w={88} h={67} d={54} logo="export" style={{ transform: "rotateX(-16deg) rotateY(-30deg)" }} />
            </div>
            <ol className="route-track">
              {stops.map((s, i) => {
                const f = fmtKpi(s.value, s.fmt);
                return (
                  <li key={s.key} className="stop">
                    <span className="stop-dot" aria-hidden="true" />
                    <span className="stop-step">
                      <s.icon aria-hidden="true" />
                      {String(i + 1).padStart(2, "0")} · {s.name}
                    </span>
                    <span className="stop-value">
                      <span data-count={s.value ?? undefined} data-fmt={s.fmt}>
                        {f.value}
                      </span>
                    </span>
                    <span className="stop-label">{s.label}</span>
                    <p className="stop-line">{s.line}</p>
                    {s.chips.length > 0 && (
                      <ul className="stop-chips">
                        {s.chips.map((c) => (
                          <li key={c}>{c}</li>
                        ))}
                      </ul>
                    )}
                    <a className="stop-go" {...link(s.to)}>
                      Open
                      <ArrowUpRight aria-hidden="true" />
                    </a>
                  </li>
                );
              })}
            </ol>
          </div>
        </div>
      </section>

      <section id="labels" className="sec reveal" aria-labelledby="labels-title">
        <div className="sec-head">
          <h2 id="labels-title" className="rv">
            Seven labels. One house.
          </h2>
          <p className="rv">Every carton that leaves carries one of them, now with FLO Export taking the house beyond India.</p>
        </div>
        <div className="marquee rv" aria-label="The FLO labels">
          {rows.map((list, row) => {
            const once = [...list, ...list, ...list];
            return (
              <div key={row} className="marquee-row">
                <div className="marquee-track">
                  {[...once, ...once].map((l, i) => (
                    <LogoMark key={l.slug + i} label={l} className="mq-logo" decorative={row > 0 || i >= list.length} />
                  ))}
                </div>
              </div>
            );
          })}
        </div>
        <div className="labels-cta rv">
          <button className="w-btn primary" onClick={() => open("/")} onPointerMove={magnet} onPointerLeave={unmagnet}>
            Open dashboard
            <ArrowRight aria-hidden="true" />
          </button>
        </div>
      </section>

      <section className="sec house reveal" aria-labelledby="house-title">
        <h2 id="house-title" className="house-quote rv">
          Where modern style embraces timeless tradition.
        </h2>
        <div className="card house-card rv" onPointerMove={tilt} onPointerLeave={untilt}>
          <h3>FLO India</h3>
          <dl>
            <div>
              <dt>Founder</dt>
              <dd>Siddharth Jain</dd>
            </div>
            <div>
              <dt>What we make</dt>
              <dd>Indian wear, indo-western and ethnic clothing for men, women and children</dd>
            </div>
            <div>
              <dt>Where</dt>
              <dd>S-4, Kartarpura Industrial Area, Bais Godam, Jaipur 302006</dd>
            </div>
          </dl>
        </div>
      </section>

      <footer className="land-foot" aria-labelledby="foot-title">
        <div className="foot-panel">
          <div className="foot-top">
            <div className="foot-brand">
              <h2 id="foot-title" className="foot-line">
                Let the fashion flo.
              </h2>
              <p>FLO India's own intelligence: every order, client, payment and dispatch, read live from the sheets.</p>
              <button className="foot-cta" onClick={() => open("/")}>
                Open dashboard
                <ArrowRight aria-hidden="true" />
              </button>
            </div>
            <nav className="foot-cols" aria-label="Footer">
              {FOOT.map((col) => (
                <div key={col.title}>
                  <h3>{col.title}</h3>
                  <ul>
                    {col.links.map((l) => (
                      <li key={l.to}>
                        <a {...link(l.to)}>{l.label}</a>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              <div>
                <h3>The labels</h3>
                <ul>
                  {LABELS.map((l) => (
                    <li key={l.slug}>
                      <a href="#labels">FLO {l.name}</a>
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <h3>The house</h3>
                <address>
                  FLO India
                  <br />
                  S-4, Kartarpura Industrial Area
                  <br />
                  Bais Godam, Jaipur 302006
                </address>
              </div>
            </nav>
          </div>
          <div className="foot-flo" aria-hidden="true">
            <svg viewBox="0 0 1000 150" className="foot-word">
              <text x="500" y="128" textAnchor="middle" textLength="990" lengthAdjust="spacingAndGlyphs">
                FLOWING
              </text>
            </svg>
          </div>
          <div className="foot-row">
            <span>© {new Date().getFullYear()} FLO India. All rights reserved.</span>
            <span>Internal system · a read-only view of the Flo-Wing Google Sheets</span>
            <button className="foot-top-btn" onClick={() => window.scrollTo({ top: 0, behavior: reduced() ? "auto" : "smooth" })}>
              Back to top
              <ArrowUp aria-hidden="true" />
            </button>
          </div>
        </div>
      </footer>
    </div>
  );
}
