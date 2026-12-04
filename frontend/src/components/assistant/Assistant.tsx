/* Flo-Wing Assistant: a floating robot on every page that opens a chat about the dashboard.

   - The round launcher sits bottom-right; its robot waves every 15 seconds.
   - Its small × tucks it into a tab on the screen edge; the tab brings it back.
   - The panel answers from POST /api/chat, which reads only the dashboard's own numbers (read-only).
   - The conversation is kept for the browser tab (sessionStorage), so it survives page changes and reloads. */
import { ArrowUpRight, RotateCcw, SendHorizontal, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import { api, apiStream } from "../../api/client";
import { RichText } from "./rich";
import { Robot } from "./Robot";
import "./assistant.css";

export type ChatReply = {
  answer: string;
  page: string | null;
  page_label: string | null;
  context: Record<string, unknown>;
  understood: boolean;
  intent: string;
  engine: string;
};

type Msg = { id: number; role: "user" | "bot"; text: string; page?: string | null; pageLabel?: string | null; error?: boolean; retry?: string };

const CHAT_KEY = "flowing-assistant-chat";
const DOCK_KEY = "flowing-assistant-dock";
const MAX_LEN = 500;
const SID_KEY = "flowing-assistant-session";

/** One id per chat. The server keeps that chat's recent turns (in memory, cleared when the API restarts). */
function newSessionId(): string {
  const id = (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}${Math.random()}`).replace(/[^A-Za-z0-9]/g, "").slice(0, 32);
  try {
    sessionStorage.setItem(SID_KEY, id);
  } catch {
    /* storage blocked: the id lives for this page only */
  }
  return id;
}

function sessionId(): string {
  try {
    return sessionStorage.getItem(SID_KEY) || newSessionId();
  } catch {
    return newSessionId();
  }
}
const WELCOME = "Hi! I'm **Flo-Wing Assistant**. Ask me anything about this dashboard: any number, client, sales person, order, PO, enquiry, return or month, or what a word means, in English or Hinglish.";

/** Starter questions for an empty chat, by page. */
const STARTERS: Record<string, string[]> = {
  "/": ["What needs attention?", "Kitne orders late hai?", "Orders this month"],
  "/orders": ["Late orders", "Which sales person has the most open orders?", "What does on hold mean?"],
  "/enquiries": ["Total open enquiries", "Oldest open enquiry", "Enquiries not picked up yet"],
  "/payments": ["Pending payments", "Which CRM member has the most overdue POs?", "Not followed up kitne hai?"],
  "/returns": ["Pieces returned", "Top client by returns", "QC fail kya hai?"],
  "/team": ["Which sales person has the most late orders?", "Mona ke paas kitne waiting hai?"],
  "/clients": ["Top 5 clients by orders", "Clients quiet 30+ days"],
  "/vendors": ["How many suppliers were selected?", "Sent, no PO found", "What is a vendor visit?"],
  "/po-tracker": ["Late vendor POs", "Top vendor by pending pcs", "Pending pcs on vendor POs"],
  "/bills-no-po": ["Bills to link to a PO", "Bills with no PO", "PO exists, not linked ka matlab?"],
  "/purchase": ["Total purchase", "Purchase without PO", "Top vendor by purchase"],
};

function load(): { msgs: Msg[]; ctx: Record<string, unknown> | null } {
  try {
    const raw = sessionStorage.getItem(CHAT_KEY);
    if (raw) {
      const v = JSON.parse(raw);
      if (Array.isArray(v.msgs)) return { msgs: v.msgs, ctx: v.ctx ?? null };
    }
  } catch {
    /* storage blocked or corrupt: start fresh */
  }
  return { msgs: [], ctx: null };
}

function save(msgs: Msg[], ctx: Record<string, unknown> | null) {
  try {
    sessionStorage.setItem(CHAT_KEY, JSON.stringify({ msgs: msgs.slice(-60), ctx }));
  } catch {
    /* ignore */
  }
}

function dockedAway(): boolean {
  try {
    return localStorage.getItem(DOCK_KEY) === "tucked";
  } catch {
    return false;
  }
}

export function Assistant() {
  const [open, setOpen] = useState(false);
  const [tucked, setTucked] = useState(dockedAway);
  const [{ msgs, ctx }, setState] = useState(load);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState({ status: "", text: "" });   // the answer being written
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const launcherRef = useRef<HTMLButtonElement>(null);
  const nextId = useRef(msgs.reduce((m, x) => Math.max(m, x.id), 0) + 1);
  const sid = useRef(sessionId());
  const loc = useLocation();

  useEffect(() => save(msgs, ctx), [msgs, ctx]);
  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs, busy, open, live]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const setTuck = (v: boolean) => {
    setTucked(v);
    try {
      if (v) localStorage.setItem(DOCK_KEY, "tucked");
      else localStorage.removeItem(DOCK_KEY);
    } catch {
      /* ignore */
    }
  };

  const close = () => {
    setOpen(false);
    requestAnimationFrame(() => launcherRef.current?.focus());
  };

  const push = (m: Omit<Msg, "id">, newCtx?: Record<string, unknown> | null) =>
    setState((s) => ({ msgs: [...s.msgs, { ...m, id: nextId.current++ }], ctx: newCtx === undefined ? s.ctx : newCtx }));

  const send = async (text: string) => {
    const message = text.trim().slice(0, MAX_LEN);
    if (!message || busy) return;
    push({ role: "user", text: message });
    setDraft("");
    setBusy(true);
    setLive({ status: "", text: "" });
    const req = { message, context: ctx, session_id: sid.current };
    try {
      let r: ChatReply | null = null;
      try {
        // Streamed: what is being looked up, then the answer word by word; the last line is the full reply.
        await apiStream("/chat/stream", req, (ev) => {
          if (ev.t === "status") setLive((l) => ({ ...l, status: String(ev.text ?? "") }));
          else if (ev.t === "delta") setLive((l) => ({ ...l, text: l.text + String(ev.text ?? "") }));
          else if (ev.t === "reset") setLive((l) => ({ ...l, text: "" }));
          else if (ev.t === "done") r = ev.reply as ChatReply;
        });
      } catch (e) {
        if ((e as { status?: number }).status === 401) throw e;
      }
      // Streaming not available (an older server, a proxy that buffers): ask the plain way.
      if (!r) r = await api<ChatReply>("/chat", undefined, { method: "POST", body: JSON.stringify(req) });
      const reply: ChatReply = r;
      push({ role: "bot", text: reply.answer, page: reply.page, pageLabel: reply.page_label }, reply.understood ? reply.context : ctx);
    } catch (e) {
      push({ role: "bot", text: (e as Error).message || "Something went wrong. Please try again.", error: true, retry: message });
    } finally {
      setBusy(false);
      setLive({ status: "", text: "" });
      inputRef.current?.focus();
    }
  };

  /** Drops the failed question and its error, then asks again. */
  const retry = (m: Msg) => {
    setState((s) => {
      const i = s.msgs.findIndex((x) => x.id === m.id);
      const from = i > 0 && s.msgs[i - 1].role === "user" ? i - 1 : i;
      return { ...s, msgs: [...s.msgs.slice(0, from), ...s.msgs.slice(i + 1)] };
    });
    if (m.retry) void send(m.retry);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send(draft);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(draft);
    }
  };

  const reset = () => {
    void api("/chat/reset", undefined, { method: "POST", body: JSON.stringify({ session_id: sid.current }) }).catch(() => undefined);
    sid.current = newSessionId();
    setState({ msgs: [], ctx: null });
    inputRef.current?.focus();
  };

  if (tucked && !open) {
    return (
      <button className="fa-tab" onClick={() => setTuck(false)} aria-label="Show Flo-Wing Assistant" title="Show Flo-Wing Assistant">
        <Robot size={20} />
      </button>
    );
  }

  return (
    <>
      {!open && (
        <div className="fa-dock">
          <button ref={launcherRef} className="fa-launcher" onClick={() => setOpen(true)} aria-label="Open Flo-Wing Assistant" aria-expanded={false} aria-haspopup="dialog" title="Ask Flo-Wing Assistant">
            <Robot size={30} />
          </button>
          <button className="fa-tuck" onClick={() => setTuck(true)} aria-label="Hide Flo-Wing Assistant to the screen edge" title="Hide">
            <X />
          </button>
        </div>
      )}
      {open && (
        <section className="fa-panel" role="dialog" aria-label="Flo-Wing Assistant" aria-modal="false">
          <header className="fa-head">
            <span className="fa-avatar">
              <Robot size={24} />
            </span>
            <div className="fa-title">
              <b>Flo-Wing Assistant</b>
              <span>Answers from this dashboard · read-only</span>
            </div>
            <button className="btn ghost icon" onClick={reset} aria-label="Start a new chat" title="New chat" disabled={!msgs.length || busy}>
              <RotateCcw />
            </button>
            <button className="btn ghost icon" onClick={close} aria-label="Close Flo-Wing Assistant" title="Close (Esc)">
              <X />
            </button>
          </header>
          <div className="fa-list" ref={listRef} aria-live="polite" aria-relevant="additions">
            <div className="fa-msg bot">
              <RichText text={WELCOME} />
            </div>
            {!msgs.length && (
              <div className="fa-chips" aria-label="Example questions">
                {(STARTERS[loc.pathname] ?? STARTERS["/"]).map((q) => (
                  <button key={q} type="button" className="fa-chip" onClick={() => send(q)} disabled={busy}>
                    {q}
                  </button>
                ))}
              </div>
            )}
            {msgs.map((m) => (
              <div key={m.id} className={`fa-msg ${m.role}${m.error ? " error" : ""}`}>
                {m.role === "bot" ? <RichText text={m.text} /> : <p>{m.text}</p>}
                {m.role === "bot" && m.page && m.page !== loc.pathname && (
                  <Link className="fa-open" to={m.page}>
                    Open {m.pageLabel ?? "page"} <ArrowUpRight />
                  </Link>
                )}
                {m.error && m.retry && (
                  <button className="btn sm" onClick={() => retry(m)} disabled={busy}>
                    Try again
                  </button>
                )}
              </div>
            ))}
            {busy && live.text && (
              <div className="fa-msg bot" aria-busy="true">
                <RichText text={live.text} />
              </div>
            )}
            {busy && !live.text && (
              <div className="fa-msg bot fa-typing" aria-label={live.status || "Flo-Wing Assistant is typing"}>
                <i />
                <i />
                <i />
                {live.status && <span className="fa-status">{live.status}</span>}
              </div>
            )}
          </div>
          <form className="fa-input" onSubmit={submit}>
            <textarea
              ref={inputRef}
              rows={1}
              value={draft}
              maxLength={MAX_LEN}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Ask about the dashboard…"
              aria-label="Your question"
            />
            <button className="fa-send" type="submit" disabled={!draft.trim() || busy} aria-label="Send">
              <SendHorizontal />
            </button>
          </form>
        </section>
      )}
    </>
  );
}
