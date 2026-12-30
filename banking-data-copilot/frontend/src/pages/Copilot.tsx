import { Check, Loader2, MessageSquarePlus, SendHorizontal, Square, Trash2, X } from "lucide-react";
import { type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Answer, Suggestions } from "../components/Answer";
import { useMeta } from "../components/Layout";
import { Button, cx, Notice } from "../components/ui";
import { ask, get, remove, useApi } from "../lib/api";
import type { Conversation, Message, Step } from "../lib/types";

export function Copilot() {
  const { meta, reload: reloadMeta } = useMeta();
  const [q, setQ] = useSearchParams();
  const cid = q.get("c");
  const list = useApi<Conversation[]>("/api/conversations");
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [live, setLive] = useState<{ question: string; steps: Step[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showList, setShowList] = useState(false);
  const loaded = useRef<string | null | undefined>(null);
  const stop = useRef<AbortController | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (cid === loaded.current) return;
    stop.current?.abort();
    loaded.current = cid;
    setError(null);
    setMessages([]);
    if (!cid) return;
    const c = new AbortController();
    let done = false;
    get<{ messages: Message[] }>(`/api/conversations/${cid}`, c.signal).then((r) => { done = true; setMessages(r.messages); }, (e: Error) => { if (!c.signal.aborted) setError(e.message); });
    return () => { c.abort(); if (!done && loaded.current === cid) loaded.current = undefined; };
  }, [cid]);
  useEffect(() => () => stop.current?.abort(), []);
  useEffect(() => { if (live) end.current?.scrollIntoView?.({ block: "end" }); }, [live]);

  const submit = useCallback(async (question: string) => {
    const s = question.trim();
    if (!s || stop.current) return;
    const c = new AbortController();
    stop.current = c;
    setError(null);
    setText("");
    setLive({ question: s, steps: [] });
    try {
      const m = await ask(s, loaded.current ?? null, (e) => {
        if (e.type === "step") setLive((l) => l && { ...l, steps: [...l.steps.filter((x) => !(x.agent === e.agent && x.status === "running")), e] });
      }, c.signal);
      if (c.signal.aborted) return;
      loaded.current = m.conversation_id;
      setMessages((x) => [...x, m]);
      setQ({ c: m.conversation_id }, { replace: true });
      list.reload();
      reloadMeta();
      setTimeout(() => document.getElementById(`m-${m.id}`)?.scrollIntoView?.({ block: "start", behavior: "smooth" }), 50);
    } catch (e) {
      if ((e as Error).name !== "AbortError") { setError((e as Error).message); }
      setText(s);
    } finally {
      stop.current = null;
      setLive(null);
    }
  }, [list, reloadMeta, setQ]);

  const fresh = () => { stop.current?.abort(); loaded.current = null; setMessages([]); setError(null); setQ({}); setShowList(false); box.current?.focus(); };
  const drop = async (c: Conversation) => {
    if (!window.confirm(`Delete "${c.title}"? This cannot be undone.`)) return;
    try { await remove(`/api/conversations/${c.id}`); if (c.id === cid) fresh(); list.reload(); } catch (e) { setError((e as Error).message); }
  };
  const key = (e: KeyboardEvent) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void submit(text); } };
  const empty = !messages.length && !live;

  return (
    <div className="flex min-h-[calc(100dvh-3.5rem)] lg:min-h-dvh">
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center justify-between gap-3 px-4 pt-6 sm:px-6">
          <h1 className="text-2xl font-semibold tracking-tight">AI Copilot</h1>
          <div className="flex gap-2">
            <Button onClick={fresh} disabled={empty}><MessageSquarePlus className="size-4" aria-hidden />New conversation</Button>
            <Button className="xl:hidden" onClick={() => setShowList(!showList)} aria-expanded={showList}>History</Button>
          </div>
        </div>
        <div className="mx-auto w-full max-w-5xl flex-1 space-y-8 px-4 py-6 sm:px-6">
          {error && <Notice tone="bad">{error}</Notice>}
          {empty && !error && (
            <div className="pt-2 sm:pt-8">
              <h2 className="text-xl font-semibold">Ask a question about the bank</h2>
              <p className="mt-1 mb-5 max-w-2xl text-muted">Each answer comes with the SQL that produced it, the data, and a note on what is measured and what is estimated. You can follow up with “why?”, “by region” or “only for affluent customers”.</p>
              <Suggestions items={meta?.suggestions ?? []} onAsk={submit} />
            </div>
          )}
          {messages.map((m) => (
            <article key={m.id} id={`m-${m.id}`} className="scroll-mt-16 lg:scroll-mt-4">
              <h2 className="mb-3 ml-auto w-fit max-w-[85%] rounded-lg bg-nav px-4 py-2.5 leading-snug break-words whitespace-pre-wrap text-white">{m.question}</h2>
              <div className="rounded-lg border border-line bg-white p-4 sm:p-5"><Answer message={m} onAsk={submit} onEdit={(sql) => { setText(sql); box.current?.focus(); }} /></div>
            </article>
          ))}
          {live && (
            <div>
              <p className="mb-3 ml-auto w-fit max-w-[85%] rounded-lg bg-nav px-4 py-2.5 leading-snug break-words whitespace-pre-wrap text-white">{live.question}</p>
              <ol className="space-y-1.5 rounded-lg border border-line bg-white p-4 text-sm sm:p-5" aria-live="polite">
                {!live.steps.length && <li className="flex items-center gap-2 text-muted"><Loader2 className="size-4 animate-spin" aria-hidden />Starting</li>}
                {live.steps.map((s, i) => (
                  <li key={i} className={cx("flex items-center gap-2", s.status === "running" ? "text-ink" : "text-muted")}>
                    {s.status === "running" ? <Loader2 className="size-4 animate-spin" aria-hidden /> : s.status === "failed" ? <X className="size-4 text-bad" aria-hidden /> : <Check className="size-4 text-good" aria-hidden />}{s.label}
                  </li>
                ))}
              </ol>
            </div>
          )}
          <div ref={end} />
        </div>
        <form className="sticky bottom-0 bg-linear-to-t from-canvas from-70% to-transparent px-4 pt-6 pb-4 sm:px-6" onSubmit={(e) => { e.preventDefault(); void submit(text); }}>
          <div className="mx-auto flex max-w-5xl items-end gap-2 rounded-lg border border-line bg-white p-2 shadow-sm focus-within:border-accent">
            <textarea ref={box} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={key} maxLength={2000} rows={Math.min(8, Math.max(1, text.split("\n").length))} aria-label="Your question"
              placeholder={empty ? "Ask about deposits, loans, cards, churn or profit" : "Ask a follow-up"} className="min-h-9 flex-1 resize-none bg-transparent px-2 py-1.5 outline-none placeholder:text-[#737b87]" />
            {live ? <Button onClick={() => stop.current?.abort()}><Square className="size-3.5" aria-hidden />Stop</Button> : <Button kind="primary" type="submit" disabled={!text.trim()}><SendHorizontal className="size-4" aria-hidden />Ask</Button>}
          </div>
          {meta?.llm.mode === "demo" && <p className="mx-auto mt-2 max-w-5xl text-xs text-muted">Demo mode: no LLM is connected. Fixed rules write the SQL, so unusual wording may not be understood.</p>}
        </form>
      </div>
      <aside aria-label="Conversations" className={cx("w-72 shrink-0 border-l border-line bg-white p-4", showList ? "fixed inset-y-0 right-0 z-30 overflow-y-auto shadow-xl" : "hidden", "xl:sticky xl:top-0 xl:block xl:h-dvh xl:overflow-y-auto xl:shadow-none")}>
        <div className="mb-3 flex items-center justify-between"><h2 className="text-sm font-semibold">Conversations</h2><Button kind="ghost" className="px-2 xl:hidden" aria-label="Close history" onClick={() => setShowList(false)}><X className="size-4" /></Button></div>
        {!list.data?.length && <p className="text-sm text-muted">Your conversations will be listed here. Only this browser can see them.</p>}
        <ul className="space-y-0.5">
          {list.data?.map((c) => (
            <li key={c.id} className={cx("group flex items-center rounded-md", c.id === cid ? "bg-accent-soft" : "hover:bg-canvas")}>
              <button type="button" aria-current={c.id === cid || undefined} onClick={() => { setQ({ c: c.id }); setShowList(false); }} className="min-w-0 flex-1 truncate px-2.5 py-2 text-left text-sm">{c.title}</button>
              <button type="button" aria-label={`Delete ${c.title}`} onClick={() => drop(c)} className="grid size-9 shrink-0 place-items-center rounded-md text-muted hover:text-bad"><Trash2 className="size-4" /></button>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
