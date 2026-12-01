/* Explicitly configured root or nested URI mounting, shared by both releases. */
(() => {
  const base = window.TANK_PUBLIC_BASE || window.TANK_CONFIG?.basePath || "";
  window.routerUrl = value => {
    if (typeof value !== "string" || !base || !value.startsWith("/") || value.startsWith("//")) return value;
    if (value === base || value.startsWith(base + "/") || value.startsWith(base + "?")) return value;
    return base + value;
  };
  if (!base) return;
  const fetchOriginal = window.fetch.bind(window);
  window.fetch = (input, options) => fetchOriginal(typeof input === "string" ? window.routerUrl(input) : input, options);
  const EventSourceOriginal = window.EventSource;
  window.EventSource = class extends EventSourceOriginal {
    constructor(url, options) { super(window.routerUrl(url), options); }
  };
})();
