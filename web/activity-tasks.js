"use strict";
(() => {
  const toggle = document.getElementById("activityToggle");
  const popover = document.getElementById("activityPopover");
  const count = document.getElementById("activityCount");
  const list = document.getElementById("activityItems");
  const clearButton = document.getElementById("activityClear");
  if (!toggle || !popover || !count || !list) return;

  const tasks = new Map();
  const dismissed = new Set();
  const now = () => Date.now();
  function render() {
    const items = [...tasks.values()].filter(item => !dismissed.has(item.id)).sort((a, b) => b.updated - a.updated).slice(0, 20);
    const running = items.filter((item) => item.status === "running").length;
    toggle.hidden = items.length === 0;
    count.textContent = String(running || items.length);
    toggle.setAttribute("aria-label", running ? running + " background task(s) running" : "Recent background tasks");
    list.replaceChildren();
    if (!items.length) {
      const empty = document.createElement("p");
      empty.textContent = "No recent tasks.";
      list.append(empty);
      return;
    }
    for (const item of items) {
      const row = document.createElement("article");
      row.className = "activity-row " + (item.status === "failed" ? "failed" : item.status === "done" ? "done" : "running");
      const open = document.createElement("button");
      open.type = "button";
      open.className = "activity-item";
      open.textContent = item.label + " — " + (item.message || (item.status === "running" ? "Working…" : item.status === "failed" ? "Error" : "Done"));
      open.dataset.taskPage = item.page || "logs";
      if (item.requestId) open.dataset.taskRequest = item.requestId;
      row.append(open);
      const details = document.createElement("details");
      const summary = document.createElement("summary"); summary.textContent = "Progress and details";
      const log = document.createElement("pre"); log.className = "activity-log";
      log.textContent = (item.history || []).slice(-30).join("\n") || item.message || "No additional details.";
      details.append(summary, log);
      row.append(details);
      if (item.status !== "running") {
        const clear = document.createElement("button"); clear.type = "button"; clear.className = "activity-clear-one";
        clear.textContent = "Clear"; clear.dataset.clearTask = item.id; row.append(clear);
      }
      list.append(row);
    }
    if (clearButton) clearButton.disabled = !items.some(item => item.status !== "running");
  }

  function makeTask(label, options) {
    const id = "local-" + now() + "-" + Math.random().toString(36).slice(2, 8);
    const item = {id, label: String(label || "Working"), page: options.page || "status", status: "running", message: "", history: [], updated: now()};
    tasks.set(id, item);
    render();
    function finish(status, message) {
      item.status = status;
      item.message = String(message || (status === "done" ? "Done" : "Error"));
      item.updated = now();
      render();
    }
    return {
      progress(message) { item.message = String(message || "Working…"); item.history.push(new Date().toLocaleTimeString() + " · " + item.message); item.updated = now(); render(); },
      complete(message) { finish("done", message || "Done"); },
      fail(message) { finish("failed", message || "Error"); },
    };
  }

  function begin(label, options) {
    return makeTask(label, options || {});
  }

  function syncRemote(payload) {
    const rows = Array.isArray(payload && payload.items) ? payload.items : [];
    const seen = new Set();
    const current = now();
    for (const row of rows) {
      if (!row || !row.request_id) continue;
      const id = "remote-" + row.request_id;
      const status = String(row.status || "").toLowerCase();
      const terminal = status === "complete" || status === "failed";
      const updated = Number(row.updated_at || row.created_at || 0) * 1000;
      if (terminal && updated && current - updated > 120000) continue;
      seen.add(id);
      tasks.set(id, {
        id,
        requestId: String(row.request_id),
        page: "logs",
        label: [row.model || row.provider || "Model request", row.endpoint].filter(Boolean).join(" · "),
        status: terminal ? (status === "failed" ? "failed" : "done") : "running",
        message: row.error || row.stage || (terminal ? (status === "failed" ? "Failed" : "Done") : "Working…"),
        history: [row.error || row.stage || (terminal ? (status === "failed" ? "Failed" : "Done") : "Working…")],
        updated: updated || current,
      });
    }
    for (const [id, item] of tasks) {
      if (id.startsWith("remote-") && !seen.has(id) && item.status === "running" && current - item.updated > 900000) tasks.delete(id);
    }
    render();
  }

  toggle.addEventListener("click", () => {
    popover.hidden = !popover.hidden;
    toggle.setAttribute("aria-expanded", String(!popover.hidden));
  });
  document.addEventListener("click", (event) => {
    if (event.target.closest("#activityToggle, #activityPopover")) return;
    popover.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
  });
  list.addEventListener("click", (event) => {
    const clear = event.target.closest("[data-clear-task]");
    if (clear) { dismissed.add(clear.dataset.clearTask); render(); return; }
    const button = event.target.closest("[data-task-page]");
    if (!button) return;
    const nav = document.querySelector('[data-page="' + button.dataset.taskPage + '"]');
    if (nav) nav.click();
    if (button.dataset.taskRequest) {
      window.setTimeout(() => {
        const search = document.getElementById("logSearch");
        if (!search) return;
        search.value = button.dataset.taskRequest;
        search.dispatchEvent(new Event("input", {bubbles: true}));
      }, 100);
    }
    popover.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
  });

  clearButton?.addEventListener("click", () => {
    for (const [id, item] of tasks) if (item.status !== "running") dismissed.add(id);
    render();
  });

  window.TankTasks = {begin, syncRemote, clearRemote() {
    for (const [id, item] of tasks) if (id.startsWith("remote-") && item.status !== "running") dismissed.add(id);
    render();
  }};
})();
