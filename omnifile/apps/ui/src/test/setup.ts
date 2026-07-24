import "@testing-library/jest-dom/vitest";

// JSDOM doesn't implement ResizeObserver -- react-resizable-panels (used by
// the Search workspace split) requires it to mount at all. A minimal no-op
// stub is enough for tests; nothing here asserts on actual resize behavior.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- test-env global polyfill
(globalThis as any).ResizeObserver ??= ResizeObserverStub;
