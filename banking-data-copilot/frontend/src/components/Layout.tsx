import { Dialog, DialogBackdrop, DialogPanel } from "@headlessui/react";
import { ArrowLeftRight, BrainCircuit, Database, FileText, HandCoins, LayoutDashboard, Menu, MessageSquareText, Users, X } from "lucide-react";
import { createContext, useContext, useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useApi } from "../lib/api";
import { day } from "../lib/format";
import type { Meta } from "../lib/types";
import { Button, cx, Notice } from "./ui";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard }, { to: "/copilot", label: "AI Copilot", icon: MessageSquareText },
  { to: "/customers", label: "Customers", icon: Users }, { to: "/loans", label: "Loans", icon: HandCoins }, { to: "/transactions", label: "Transactions", icon: ArrowLeftRight },
  { to: "/data-science", label: "Data science", icon: BrainCircuit }, { to: "/reports", label: "Reports", icon: FileText }, { to: "/data", label: "Data and SQL", icon: Database },
];
const MetaContext = createContext<{ meta: Meta | null; reload: () => void }>({ meta: null, reload: () => {} });
export const useMeta = () => useContext(MetaContext);

function Brand() {
  return <p className="flex items-center gap-2.5 font-semibold text-white"><img src="/favicon.svg" alt="" className="size-7 rounded-md ring-1 ring-white/15" />Banking Data Copilot</p>;
}

function Side({ meta }: { meta: Meta | null }) {
  const llm = meta?.llm.mode === "llm";
  return (
    <>
      <nav aria-label="Main" className="mt-7 space-y-0.5">
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => cx("flex min-h-10 items-center gap-3 rounded-md px-3 text-sm transition-colors", isActive ? "bg-nav-2 font-medium text-white" : "text-[#b9c5d6] hover:bg-white/5 hover:text-white")}>
            <Icon className="size-[1.125rem]" aria-hidden />{label}
          </NavLink>
        ))}
      </nav>
      {meta && (
        <div className="mt-auto border-t border-white/10 pt-4 text-xs leading-relaxed text-[#b9c5d6]">
          <p className="font-medium text-white">{llm ? `LLM on: ${meta.llm.provider}` : "Demo mode: no LLM in use"}</p>
          <p>{llm ? `${meta.usage.calls} calls, ${(meta.usage.input_tokens + meta.usage.output_tokens).toLocaleString("en-US")} tokens${meta.usage.cost_usd != null ? `, $${meta.usage.cost_usd.toFixed(4)}` : ""}` : "Fixed rules turn questions into SQL. Results are real queries."}</p>
          <p className="mt-2">Synthetic bank data to {day(meta.as_of)}</p>
        </div>
      )}
    </>
  );
}

export function Layout() {
  const { data: meta, error, reload } = useApi<Meta>("/api/meta");
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => {
    setOpen(false);
    document.title = `${NAV.find((n) => n.to === pathname)?.label ?? "Page not found"} · Banking Data Copilot`;
    window.scrollTo(0, 0);
  }, [pathname]);
  return (
    <MetaContext.Provider value={{ meta, reload }}>
      <a href="#main" className="sr-only z-50 rounded bg-white px-3 py-2 focus:not-sr-only focus:absolute focus:left-2 focus:top-2">Skip to content</a>
      <aside className="fixed inset-y-0 left-0 hidden w-60 flex-col bg-nav px-4 py-5 lg:flex"><Brand /><Side meta={meta} /></aside>
      <header className="sticky top-0 z-20 flex h-14 items-center justify-between bg-nav px-4 lg:hidden">
        <Brand />
        <button type="button" aria-label="Open menu" onClick={() => setOpen(true)} className="grid size-10 place-items-center rounded-md text-white"><Menu className="size-5" /></button>
      </header>
      <Dialog open={open} onClose={setOpen} className="relative z-40 lg:hidden">
        <DialogBackdrop className="fixed inset-0 bg-black/40" />
        <DialogPanel className="fixed inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col overflow-y-auto bg-nav px-4 py-3">
          <div className="flex items-center justify-between"><Brand /><button type="button" aria-label="Close menu" onClick={() => setOpen(false)} className="grid size-10 place-items-center rounded-md text-white"><X className="size-5" /></button></div>
          <Side meta={meta} />
        </DialogPanel>
      </Dialog>
      <main id="main" className="lg:pl-60">
        {error && !meta && <div className="px-4 pt-4 sm:px-6"><Notice tone="bad" action={<Button onClick={reload}>Try again</Button>}>{error}</Notice></div>}
        <Outlet />
      </main>
    </MetaContext.Provider>
  );
}
