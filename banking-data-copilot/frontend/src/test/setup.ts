import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom has no layout: give charts a size so they draw
globalThis.ResizeObserver = class {
  constructor(private cb: ResizeObserverCallback) {}
  observe(target: Element) { this.cb([{ target, contentRect: { width: 600, height: 300 } } as ResizeObserverEntry], this as unknown as ResizeObserver); }
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;
window.scrollTo = () => {};
afterEach(() => { cleanup(); localStorage.clear(); });
