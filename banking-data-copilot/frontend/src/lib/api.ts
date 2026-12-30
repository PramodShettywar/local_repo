import { useCallback, useEffect, useRef, useState } from "react";
import type { Message, Step } from "./types";

const KEY = "copilot.token";
let token: string | null = null;
let pending: Promise<string> | null = null;

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

function stored(): string | null {
  try { return localStorage.getItem(KEY); } catch { return null; }
}

/** One anonymous workspace per browser. Parallel first requests share a single session. */
async function session(fresh = false): Promise<string> {
  if (!fresh) {
    token ??= stored();
    if (token) return token;
  }
  pending ??= (async () => {
    const r = await fetch("/api/session", { method: "POST" });
    if (!r.ok) throw new ApiError(await reason(r), r.status);
    token = (await r.json()).token as string;
    try { localStorage.setItem(KEY, token); } catch { /* private window: keep it in memory */ }
    return token;
  })().finally(() => { pending = null; });
  return pending;
}

async function reason(r: Response): Promise<string> {
  try {
    const d = (await r.json()).detail;
    if (typeof d === "string") return d;
  } catch { /* not JSON */ }
  return r.status >= 500 ? "The server is not responding. Check that the API is running." : `Request failed (${r.status}).`;
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const go = async (t: string) => {
    try {
      return await fetch(path, { ...init, headers: { ...(init.body ? { "Content-Type": "application/json" } : {}), Authorization: `Bearer ${t}` } });
    } catch (e) {
      if ((e as Error).name === "AbortError") throw e;
      throw new ApiError("Cannot reach the server. Check that the API is running.", 0);
    }
  };
  let r = await go(await session());
  if (r.status === 401) r = await go(await session(true));
  if (!r.ok) throw new ApiError(await reason(r), r.status);
  return r;
}

export const get = async <T,>(path: string, signal?: AbortSignal): Promise<T> => (await send(path, { signal })).json();
export const post = async <T,>(path: string, body: unknown): Promise<T> => (await send(path, { method: "POST", body: JSON.stringify(body) })).json();
export const remove = async (path: string): Promise<void> => { await send(path, { method: "DELETE" }); };

/** Downloads go through fetch because a plain link cannot carry the bearer token. */
export async function download(path: string, name: string): Promise<void> {
  const url = URL.createObjectURL(await (await send(path)).blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

type Event = { type: "start"; conversation_id: string } | ({ type: "step" } & Step) | { type: "result"; message: Message };

/** Ask a question; `onEvent` receives agent progress as it happens. */
export async function ask(question: string, conversationId: string | null, onEvent: (e: Event) => void, signal?: AbortSignal): Promise<Message> {
  const r = await send("/api/chat/stream", { method: "POST", body: JSON.stringify({ question, conversation_id: conversationId }), signal });
  const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let result: Message | null = null;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop()!;
    for (const p of parts) {
      if (!p.startsWith("data: ")) continue;
      const e = JSON.parse(p.slice(6)) as Event;
      onEvent(e);
      if (e.type === "result") result = e.message;
    }
  }
  if (!result) throw new ApiError("The connection closed before the answer arrived. Please ask again.", 0);
  return result;
}

/** Load data for a page. Keeps the previous result on screen while the next one loads. */
export function useApi<T>(path: string) {
  const [state, set] = useState<{ data: T | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: true });
  const [n, bump] = useState(0);
  const last = useRef(path);
  useEffect(() => {
    const c = new AbortController();
    last.current = path;
    set((s) => ({ ...s, loading: true, error: null }));
    get<T>(path, c.signal).then((data) => set({ data, error: null, loading: false }), (e: Error) => {
      if (!c.signal.aborted) set((s) => ({ ...s, error: e.message, loading: false }));
    });
    return () => c.abort();
  }, [path, n]);
  return { ...state, reload: useCallback(() => bump((x) => x + 1), []) };
}
