/* v15.32 / v16.11: one native HTML5 media lightbox, no navigation. */
window.TankMedia = {
  element(url, type = "") {
    if (!type && url.startsWith('data:')) type = url.slice(5).split(';')[0];
    const kind = type.split("/")[0] || (/\.(mp4|webm|mov)(\?|$)/i.test(url) ? "video" : /\.(mp3|wav|ogg|m4a)(\?|$)/i.test(url) ? "audio" : "image");
    const el = document.createElement(kind === "video" ? "video" : kind === "audio" ? "audio" : "img");
    el.src = url;
    if (kind === "image") { el.alt = "Original provider output"; el.loading = "lazy"; }
    else { el.controls = true; el.preload = "metadata"; }
    return el;
  },
  open(url, type = "") {
    let dialog = document.querySelector("#mediaLightbox");
    if (!dialog) {
      dialog = document.createElement("dialog"); dialog.id = "mediaLightbox"; document.body.append(dialog);
      dialog.addEventListener("close", () => { dialog.querySelectorAll("video,audio").forEach(el => el.pause()); dialog.replaceChildren(); });
    }
    dialog.replaceChildren();
    const head = document.createElement("div"); head.className = "dialog-head";
    const title = document.createElement("b"); title.textContent = "Original provider media";
    const link = document.createElement("a"); link.href = url; link.download = ""; link.textContent = "Download original";
    const close = document.createElement("button"); close.type = "button"; close.textContent = "Close"; close.onclick = () => dialog.close();
    head.append(title, link);
    const media = this.element(url, type);
    if (media.tagName === "IMG") {
      const edit = document.createElement("button"); edit.type = "button"; edit.textContent = "Edit in Playground";
      edit.onclick = () => { dialog.close(); window.dispatchEvent(new CustomEvent("tank-edit-media", {detail: {url, type}})); };
      head.append(edit);
    }
    head.append(close); dialog.append(head, media); dialog.showModal();
  },
  async acknowledge(response, basePath = "") {
    const token = response.headers.get("x-receipt-token"), id = response.headers.get("x-request-id");
    if (!response.ok || !token || !id) return;
    try {
      await fetch(basePath + "/v1/receipts", {method: "POST", credentials: "same-origin",
        headers: {"content-type": "application/json"},
        body: JSON.stringify({request_id: id, receipt_token: token, stage: "received"})});
    } catch { /* Confirmation failure never discards a successfully received result. */ }
  },
  renderResult(container, result) {
    container.replaceChildren();
    const urls = new Set();
    function walk(value) {
      if (Array.isArray(value)) { value.forEach(walk); return; }
      if (!value || typeof value !== "object") return;
      if (value.b64_json) {
        const b64 = value.b64_json;
        const mime = b64.startsWith("iVBOR") ? "image/png" : b64.startsWith("/9j/") ? "image/jpeg" : "image/webp";
        urls.add(b64.startsWith("data:") ? b64 : "data:" + mime + ";base64," + b64);
      } else if (typeof value.url === "string" && /^(https?:|data:(image|audio|video)\/|blob:|\/)/i.test(value.url)) urls.add(value.url);
      for (const key of ["data", "result", "output", "outputs", "images"]) {
        const child = value[key];
        if (typeof child === "string" && /^(https?:|data:(image|audio|video)\/|blob:)/i.test(child)) urls.add(child);
        else if (Array.isArray(child)) child.forEach(v => typeof v === "string" && /^(https?:|data:|blob:)/i.test(v) ? urls.add(v) : walk(v));
        else walk(child);
      }
    }
    walk(result);
    const gallery = document.createElement("div"); gallery.className = "result-media";
    [...urls].forEach(url => { const media = this.element(url); media.onclick = () => this.open(url); gallery.append(media); });
    container.append(gallery);
    const details = document.createElement("details"); const title = document.createElement("summary"); title.textContent = "Response JSON / copy";
    details.append(title, this.section("Full response", result)); container.append(details);
  },
  async copy(text, button) {
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else {
        const area = document.createElement("textarea"); area.value = text;
        (button?.closest("dialog") || document.body).append(area); area.select();
        const ok = document.execCommand("copy"); area.remove(); if (!ok) throw new Error("Copy unavailable");
      }
      if (button) { const old = button.textContent; button.textContent = "Copied"; setTimeout(() => button.textContent = old, 1500); }
    } catch { if (button) button.textContent = "Copy failed — select text"; }
  },
  section(title, value, error = false) {
    const section = document.createElement("section"); section.className = "trace-section" + (error ? " trace-error" : "");
    const head = document.createElement("div"); head.className = "dialog-head";
    const label = document.createElement("h3"); label.textContent = title;
    const pre = document.createElement("pre"); pre.textContent = typeof value === "string" ? value : JSON.stringify(value ?? {}, null, 2);
    const button = document.createElement("button"); button.type = "button"; button.textContent = "Copy JSON"; button.onclick = () => this.copy(pre.textContent, button);
    head.append(label, button); section.append(head, pre); return section;
  }
};
