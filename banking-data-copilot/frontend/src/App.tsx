import { Component, type ReactNode } from "react";
import { Link, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Copilot } from "./pages/Copilot";
import { Dashboard } from "./pages/Dashboard";
import { DataPage } from "./pages/DataPage";
import { DataScience } from "./pages/DataScience";
import { Reports } from "./pages/Reports";

export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div role="alert" className="mx-auto max-w-md p-10 text-center"><p className="text-lg font-semibold">This page stopped working</p><p className="mt-1 mb-4 text-muted">Reload to try again. Your conversations and reports are saved.</p><button type="button" className="rounded-md bg-accent px-4 py-2 text-white" onClick={() => window.location.reload()}>Reload</button></div> : this.props.children;
  }
}

export const App = () => (
  <Routes>
    <Route element={<Layout />}>
      <Route index element={<Dashboard key="overview" page="overview" />} />
      <Route path="copilot" element={<Copilot />} />
      {(["customers", "loans", "transactions"] as const).map((p) => <Route key={p} path={p} element={<Dashboard key={p} page={p} />} />)}
      <Route path="data-science" element={<DataScience />} />
      <Route path="reports" element={<Reports />} />
      <Route path="data" element={<DataPage />} />
      <Route path="*" element={<div className="px-6 py-16 text-center"><h1 className="text-2xl font-semibold">Page not found</h1><Link to="/" className="mt-3 inline-block text-accent underline">Go to the overview</Link></div>} />
    </Route>
  </Routes>
);
