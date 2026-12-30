import { Tab, TabGroup, TabList, TabPanel, TabPanels } from "@headlessui/react";
import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

/** Page-level tabs. The open tab is kept in the address so it can be linked to. */
export function Tabs({ items }: { items: { id: string; label: string; body: ReactNode }[] }) {
  const [q, setQ] = useSearchParams();
  const i = Math.max(0, items.findIndex((t) => t.id === q.get("tab")));
  return (
    <TabGroup selectedIndex={i} onChange={(n) => setQ({ tab: items[n].id }, { replace: true })}>
      <TabList className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
        {items.map((t) => <Tab key={t.id} className="-mb-px border-b-2 border-transparent px-3 py-2 text-sm whitespace-nowrap text-muted hover:text-ink data-selected:border-accent data-selected:font-medium data-selected:text-ink">{t.label}</Tab>)}
      </TabList>
      <TabPanels>{items.map((t) => <TabPanel key={t.id}>{t.body}</TabPanel>)}</TabPanels>
    </TabGroup>
  );
}
