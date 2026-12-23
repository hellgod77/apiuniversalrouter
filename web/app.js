"use strict";

const state = {
  status: null,
  user: null,
  csrf: "",
  providers: [],
  accounts: [],
  profiles: [],
  modelRouters: [],
  imageOutputProfiles: [],
  keys: [],
  imageRetention: {retain_image_artifacts: false, retention_days: 30},
  logPrivacy: true,
  playgroundProfileId: "",
  users: [],
  modules: [],
  audit: [],
  apiRequests: [],
  auditEvents: [],
  auditTab: "login",
  auditOutcome: "",
  auditDays: "7",
  queryReference: [],
  catalog: [],
  queryBuilderRouteKey: "",
  queryBuilderParams: {},
  learnedRoutes: [],
  scopeUserId: null,
  activePage: "status",
  keyAction: "reveal",
  requestStream: null,
  assistantMessages: [],
  assistantConversationId: "",
  agentSettings: null,
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const esc = (value) => String(value ?? "").replace(/[&<>'"]/g, (character) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"})[character]);
const formatDate = (value) => value ? new Date(Number(value) * 1000).toLocaleString() : "Never";
const pretty = (value) => JSON.stringify(value ?? {}, null, 2);
const THEME_STORAGE_KEY = "tank-v15-theme";
const KNOWN_IMAGE_KEYS = [
  "images", "image", "image_input", "input_image", "input_images",
  "image_url", "input_image_url", "input_image_urls", "image_b64", "image_base64",
  "mask", "mask_image", "control_image", "reference_image", "reference_images",
  "image_reference", "image_references", "reference", "source",
];
const CAPABILITY_PATHS = {
  "images.generate": "/images/generations",
  "images.edit": "/images/edits",
  "audio.speech": "/audio/speech",
  "audio.transcribe": "/audio/transcriptions",
  "audio.translate": "/audio/translations",
  "video.generate": "/videos/generations",
  chat: "/chat/completions",
  responses: "/responses",
  completions: "/completions",
  embeddings: "/embeddings",
  decisions: "/decisions",
  "video.edit": "/videos/edits",
};
const PLAYGROUND_DEFAULTS = {
  vision:{endpoint:"chat/completions",attachment:"image",payload:{messages:[{role:"user",content:"Describe this image."}]}},
  "images.generate": {endpoint: "images/generations", attachment: "", payload: {prompt: "Describe the image", response_format: "b64_json"}},
  "images.edit": {endpoint: "images/edits", attachment: "images", payload: {prompt: "Describe the edit", images: [], response_format: "b64_json"}},
  "audio.speech": {endpoint: "audio/speech", attachment: "", payload: {input: "Text to speak", voice: "alloy", response_format: "mp3"}},
  "audio.transcribe": {endpoint: "audio/transcriptions", attachment: "file", payload: {model: "whisper-1"}},
  "audio.translate": {endpoint: "audio/translations", attachment: "file", payload: {model: "whisper-1"}},
  "video.generate": {endpoint: "videos/generations", attachment: "", payload: {prompt: "Describe the video", seconds: 4}},
  "video.edit": {endpoint: "videos/edits", attachment: "video", payload: {prompt: "Describe the edit"}},
  chat: {endpoint: "chat/completions", attachment: "", payload: {messages: [{role: "user", content: "Hello"}]}},
  responses: {endpoint: "responses", attachment: "", payload: {input: "Hello"}},
  completions: {endpoint: "completions", attachment: "", payload: {prompt: "Hello", max_tokens: 64}},
  decisions: {endpoint: "decisions", attachment: "", payload: {input:"Review this code", rules:[{operator:"contains",match:"code",result:"coding"}],default:"general"}},
  embeddings: {endpoint: "embeddings", attachment: "", payload: {input: "Text to embed"}},
};

function playgroundTextKey(capability) {
  return ["audio.speech", "embeddings", "responses", "decisions"].includes(capability) ? "input" : "prompt";
}

function syncPlaygroundBasics(form) {
  const defaults = PLAYGROUND_DEFAULTS[form.elements.capability.value] || PLAYGROUND_DEFAULTS["images.generate"];
  let payload = defaults.payload;
  try { payload = JSON.parse(form.elements.payload.value || "{}"); } catch (_) { /* Advanced JSON reports its own validation error on Run. */ }
  const textKey = playgroundTextKey(form.elements.capability.value);
  form.elements.playground_text.value = String(["chat","vision"].includes(form.elements.capability.value)
    ? payload.messages?.find(message => message.role === "user")?.content || "" : payload[textKey] || "");
  form.elements.playground_size.value = String(payload.size || payload.resolution || "");
  form.elements.playground_response_format.value = String(payload.response_format || "");
  form.elements.playground_count.value = [1, 2, 3, 4].includes(Number(payload.n)) ? String(payload.n) : "";
  $("#playgroundTextLabel").textContent = textKey === "input" ? (form.elements.capability.value === "audio.speech" ? "Text to speak" : "Text to embed") : "Prompt";
}

const EXIF_INPUTS = ["make","model","aperture","artist","copyright","description"];
function exifFromForm(form) {
  return Object.fromEntries(EXIF_INPUTS.map(key => [key,form.elements["exif_"+key]?.value.trim() || ""]).filter(([,value]) => value));
}
function applyPlaygroundBasics(form, payload) {
  const exif = exifFromForm(form);
  if (Object.keys(exif).length) payload.output_exif = {...payload.output_exif,...exif};
  const textKey = playgroundTextKey(form.elements.capability.value);
  const text = form.elements.playground_text.value.trim();
  if (text && ["chat","vision"].includes(form.elements.capability.value)) {
    if(!Array.isArray(payload.messages))payload.messages=[];
    const last=payload.messages.at(-1);
    if(last?.role==="user")last.content=text;
    else payload.messages.push({role:"user",content:text});
  } else if (text) payload[textKey] = text;
  const cap=form.elements.capability.value;
  if(!text&&!["audio.transcribe","audio.translate"].includes(cap))throw Error("Enter your request first.");
  if(["chat","vision","responses","completions"].includes(cap)){
    if(form.elements.chat_temp.value)payload.temperature=Number(form.elements.chat_temp.value);
    if(form.elements.chat_limit.value)payload[cap==="responses"?"max_output_tokens":"max_tokens"]=Number(form.elements.chat_limit.value);
  }
  if(cap==="audio.speech"&&form.elements.speech_voice.value.trim())payload.voice=form.elements.speech_voice.value.trim();
  const size = form.elements.playground_size.value.trim();
  if (size) payload.size = size;
  else delete payload.size;
  const responseFormat = form.elements.playground_response_format.value;
  if (responseFormat) payload.response_format = responseFormat;
  else if(["audio.speech","images.generate","images.edit","video.generate","video.edit"].includes(cap))delete payload.response_format;
  const count = Number(form.elements.playground_count.value || 0);
  if (count) payload.n = count;
  else if(cap.startsWith("images.")||cap.startsWith("video."))delete payload.n;
  if(payload.stream===true)throw Error("Model tests display complete responses. Turn off stream in Extra request fields.");
  return payload;
}

function playgroundCompleted(response, result) {
  if (!response.ok || response.status < 200 || response.status >= 300) return false;
  if (result?.binary) return Number(result.bytes || 0) > 0;
  const status = String(result?.status || result?.state || "").toLowerCase();
  if (["queued", "pending", "starting", "processing", "running", "in_progress"].includes(status)) return false;
  return Boolean(result?.data || result?.output || result?.outputs || result?.created || !status);
}

async function saveSuccessfulPlaygroundDraft(form, route) {
  if (!Number(route.provider_account_id)) return false;
  const publicId = `${route.provider_slug}:${route.provider_model}`;
  const existing = state.profiles.find((item) => item.public_id === publicId && item.capability === route.capability);
  const body = {
    id: existing?.id,
    provider_account_id: Number(route.provider_account_id), public_id: publicId,
    display_name: `${route.provider_slug} · ${route.provider_model}`,
    provider_model: route.provider_model, capability: route.capability,
    endpoint_path: route.endpoint_path, image_key: route.image_key,
    query_controls: route.query_controls, provider_params: route.provider_params, enabled: true,
  };
  await api("/api/v15/model-profiles", {method: "POST", body: scopedBody(body)});
  await loadPrivateData(false);
  const saved = state.profiles.find((item) => item.public_id === publicId && item.capability === route.capability);
  if (saved) { state.playgroundProfileId = String(saved.id); renderPlayground(); }
  return true;
}

function catalogKey(item, index = 0) {
  return `${item.id || ""}|${item.capability || ""}|${item.provider || ""}|${index}`;
}

function catalogItem(key) {
  return state.catalog.find((item) => item._catalogKey === key);
}

function discoveredImageKeys() {
  return [...new Set([
    ...KNOWN_IMAGE_KEYS,
    ...state.catalog.map((item) => item.image_key).filter(Boolean),
  ])].sort((left, right) => left.localeCompare(right));
}

function learnedCatalogItems() {
  const learned = state.catalog.filter((item) => item.source === "successful_route");
  return learned.length ? learned : state.catalog;
}

function learnedPlaygroundId(item, index) {
  return `learned:${index}:${item.provider || "unknown"}:${item.model || "unknown"}:${item.capability || "unknown"}`;
}

function localAudioPlaygroundId(item) {
  return `local-audio:${item.id}`;
}

function normalizeRouteQueryParameters(item) {
  const parameters = {...(item.query_parameters || {})};
  const imageKey = parameters.imgkey || parameters.image_key || parameters.imagekey || item.image_key;
  delete parameters.imgkey;
  delete parameters.image_key;
  delete parameters.imagekey;
  if (item.capability === "images.edit" && imageKey) parameters.imgkey = imageKey;
  return parameters;
}

function directRouteUri(item, parameters = item?.query_parameters || {}) {
  if (!item) return "Select a learned route to build its direct URI.";
  const basePath = item.provider_base_path || `/${item.provider}/v1`;
  const capabilityPath = item.capability_path || CAPABILITY_PATHS[item.capability] || "";
  const query = new URLSearchParams();
  const params = {};
  Object.entries(parameters || {}).forEach(([key, value]) => {
    if (value === undefined || value === null || value === "") return;
    if (key === "imgkey" && item.capability === "images.edit") query.set("imgkey", String(value));
    else params[key] = value;
  });
  if (item.capability === "images.edit" && !query.has("imgkey") && item.image_key) {
    query.set("imgkey", String(item.image_key));
  }
  if (Object.keys(params).length) query.set("params", JSON.stringify(params));
  return `${location.origin}${basePath}${capabilityPath}${query.size ? `?${query.toString()}` : ""}`;
}

function applyTheme(theme) {
  const selected = ["dark", "light", "blue"].includes(theme) ? theme : "dark";
  document.documentElement.dataset.theme = selected;
  const themes = {dark: ["☼", "Dark theme"], light: ["◐", "Light theme"], blue: ["◑", "Blue-gray theme"]};
  $("#themeToggle").textContent = themes[selected][0];
  $("#themeToggle").setAttribute("aria-label", `Theme: ${themes[selected][1]}. Click to change.`);
  $("#themeToggle").setAttribute("title", `Theme: ${themes[selected][1]} · click to change`);
  $("#themeToggle").setAttribute("aria-pressed", String(selected !== "light"));
  $("#themeColor").setAttribute("content", selected === "dark" ? "#0f1723" : selected === "blue" ? "#dce6f2" : "#ffffff");
}

function initializeTheme() {
  const stored = localStorage.getItem(THEME_STORAGE_KEY);
  const selected = stored || "blue";
  applyTheme(selected);
}

function setSidebarOpen(open) {
  const isMobile = matchMedia("(max-width: 900px)").matches;
  document.body.classList.toggle("sidebar-open", Boolean(open && isMobile));
  document.body.classList.toggle("sidebar-collapsed", Boolean(!open && !isMobile));
  const toggle = $("#sidebarToggle");
  const expanded = Boolean(open);
  toggle.setAttribute("aria-expanded", String(expanded));
  toggle.setAttribute("aria-label", expanded ? "Close navigation" : "Open navigation");
  toggle.setAttribute("title", expanded ? "Close navigation" : "Open navigation");
  toggle.textContent = expanded ? "‹" : "›";
}

function closeSidebarAfterNavigation() {
  if (matchMedia("(max-width: 900px)").matches) setSidebarOpen(false);
}

$("#sidebarToggle").addEventListener("click", () => {
  const isMobile = matchMedia("(max-width: 900px)").matches;
  const currentlyOpen = isMobile
    ? document.body.classList.contains("sidebar-open")
    : !document.body.classList.contains("sidebar-collapsed");
  setSidebarOpen(!currentlyOpen);
});
$("#sidebarBackdrop").addEventListener("click", () => setSidebarOpen(false));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && document.body.classList.contains("sidebar-open")) setSidebarOpen(false);
});
window.addEventListener("resize", () => {
  setSidebarOpen(!matchMedia("(max-width: 900px)").matches);
});

let toastTimer;
function toast(message, bad = false) {
  const element = $("#toast");
  element.textContent = message;
  element.style.background = bad ? "#b42318" : "#202426";
  element.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove("show"), 3200);
}

async function api(path, options = {}) {
  const {taskLabel,...config} = options;
  const mutating = Boolean(config.method && !["GET", "HEAD"].includes(config.method.toUpperCase()));
  const task = mutating && taskLabel !== false ? window.TankTasks?.begin(taskLabel || "Saving changes", {page: state.activePage}) : null;
  config.headers = {...(options.headers || {})};
  if (path.includes("/api/agent-control/") || path.includes("/api/v15/admin/maintenance/")) config.headers["x-4my-control"]="1";
  if (options.body && !(options.body instanceof FormData) && typeof options.body !== "string") {
    config.headers["content-type"] = "application/json";
    config.body = JSON.stringify(options.body);
  }
  if (config.method && !["GET", "HEAD"].includes(config.method.toUpperCase()) && state.csrf) {
    config.headers["x-csrf-token"] = state.csrf;
  }
  let response;
  try {
    response = await fetch(path, config);
  } catch (error) {
    task?.fail(error.message || "Network error");
    throw error;
  }
  const contentType = response.headers.get("content-type") || "";
  if(contentType.includes("text/html")){
    const msg=response.status===524?"Gateway timed out. Check Tasks or Repair sessions before retrying.":"Expected API data but received a web page (HTTP "+response.status+"). Check sign-in and proxy routing.";
    task?.fail(msg);throw Error(msg);
  }
  const data = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const message = data?.detail || data?.error?.message || data?.message || String(data) || `HTTP ${response.status}`;
    task?.fail(message);
    throw new Error(message);
  }
  task?.complete("Done");
  return data;
}

function copyText(value) {
  navigator.clipboard.writeText(String(value || ""));
  toast("Copied");
}

function metric(label, value, detail, percent = null) {
  const numeric = Number(percent);
  const className = Number.isFinite(numeric) && numeric >= 90 ? "bad" : Number.isFinite(numeric) && numeric >= 72 ? "warn" : "";
  return `<article class="metric ${className}"><small>${esc(label)}</small><b>${esc(value)}</b><small>${esc(detail)}</small>${Number.isFinite(numeric) ? `<div class="meter"><span style="width:${Math.max(0, Math.min(100, numeric))}%"></span></div>` : ""}</article>`;
}

function renderStatus() {
  const data = state.status;
  if (!data) return;
  $("#liveDot").className = "statusdot online";
  $("#liveLabel").textContent = "Online";
  const system = data.system || {};
  const telemetry = data.telemetry || {};
  const totals = telemetry.totals || {};
  const requestCount = telemetry.total_requests ?? (
    Number(totals.complete || 0) + Number(totals.failed || 0) + Number(totals.incomplete || 0)
  );
  const modelCount = telemetry.unique_models ?? (telemetry.models || []).length;
  $("#metrics").innerHTML = [
    metric("CPU", `${system.cpu_percent ?? 0}%`, `${system.cpu_count ?? 0} logical cores`, system.cpu_percent),
    metric("Memory", `${system.memory_percent ?? 0}%`, `${system.memory_used_gb ?? 0} / ${system.memory_total_gb ?? 0} GB`, system.memory_percent),
    metric("Disk", `${system.disk_percent ?? 0}%`, `${system.disk_free_gb ?? 0} GB free`, system.disk_percent),
    metric("Requests", requestCount, `${totals.complete ?? 0} complete`),
    metric("Failures", totals.failed ?? 0, `${totals.incomplete ?? 0} incomplete`),
    metric("Images", telemetry.output_images ?? 0, `${modelCount} models`),
  ].join("");
  $("#providerSummary").innerHTML = (data.providers || []).map((provider) => `<span class="chip"><i></i><b>${esc(provider.display_name)}</b><small>${esc(provider.capabilities.length)} routes</small></span>`).join("") || `<div class="empty">No providers are enabled.</div>`;
  $("#serviceSummary").innerHTML = (data.services || []).map((service) => {
    const online = service.health?.online;
    const latency=Number(service.health?.latency_ms || 0);
    const details=[online && latency ? latency+" ms" : service.last_status || "Running",
      service.memory_mb==null?"":service.memory_mb+" MB RAM"].filter(Boolean).join(" · ");
    return '<div class="servicebrief '+(online?"online":"")+'"><b>'+esc(service.display_name)+'</b><small>'+esc(details)+'</small></div>';
  }).join("") || `<div class="empty">No local services are configured.</div>`;
  const bootstrap = data.bootstrap || {};
  $("#setupForm").hidden = !bootstrap.required;
  $("#loginForm").hidden = bootstrap.required || Boolean(state.user);
  $("#signInButton").textContent = bootstrap.required ? "Set up" : "Sign in";
  $("#authHeading").textContent = bootstrap.required ? "Create the first administrator" : "Sign in";
  $("#authSummary").textContent = bootstrap.required
    ? "Choose a username and password to create the first administrator account."
    : "Access provider accounts, model profiles, request logs, and system controls.";
}

async function loadMediaCache() {
  if (state.user?.role !== "admin") return;
  const summary = $("#mediaCacheSummary"), details = $("#mediaCacheDetails"), badge = $("#mediaCacheState");
  if (!summary || summary.dataset.loading === "1") return;
  summary.dataset.loading = "1";
  try {
    const data = await api("/api/v15/media-cache");
    summary.textContent = `${data.active_items} active item(s) · ${formatBytes(data.encrypted_bytes)} encrypted on disk`;
    details.textContent = `${data.ram_metadata_items} small RAM index entries · ${data.encrypted_items} encrypted file(s) · ${data.ttl_seconds}s expiry · ${data.path}`;
    badge.textContent = data.active ? "Active" : "Unavailable";
    badge.className = `badge ${data.active ? "ok" : "fail"}`;
  } catch (error) {
    summary.textContent = `Cache status unavailable: ${error.message}`;
    badge.textContent = "Unavailable";
    badge.className = "badge fail";
  } finally { delete summary.dataset.loading; }
}

function formatBytes(value) {
  let bytes = Number(value || 0), unit = "B";
  for (const next of ["KB", "MB", "GB"]) { if (bytes < 1024) break; bytes /= 1024; unit = next; }
  return `${bytes.toFixed(unit === "B" ? 0 : 1)} ${unit}`;
}

async function loadStatus(showHealth = false, attempt = 0) {
  try {
    const current = await api(`/api/v15/status?health=${showHealth ? "true" : "false"}`);
    if (current.status_pending) {
      if (attempt < 10) setTimeout(() => loadStatus(false, attempt + 1), 750);
      return;
    }
    state.status = current;
    renderStatus();
  } catch (error) {
    $("#liveDot").className = "statusdot offline";
    $("#liveLabel").textContent = "Unavailable";
    if (!state.status) toast(error.message, true);
  }
}

const guides = {
  images: [
    ["Models", "/v1/models"],
    ["Create", "/v1/images/generations"],
    ["Edit", "/v1/images/edits"],
    ["Saved image", "/{provider}/images/{filename}"],
  ],
  audio: [
    ["Models", "/v1/models"],
    ["Speech", "/v1/audio/speech"],
    ["Transcribe", "/v1/audio/transcriptions"],
    ["Translate", "/v1/audio/translations"],
  ],
  text: [
    ["Chat", "/v1/chat/completions"],
    ["Responses", "/v1/responses"],
    ["Completions", "/v1/completions"],
    ["Embeddings", "/v1/embeddings"],
    ["Decisions", "/v1/decisions"],
    ["Video", "/v1/videos/generations"],
  ],
  direct: [
    ["WaveSpeed", "/wavespeed/v1"],
    ["Replicate", "/replicate/v1"],
    ["Venice", "/venice/v1"],
    ["Hugging Face", "/huggingface/v1"],
  ],
  cloud: [
    ["Models", "/cloud/v1/models"],
    ["Images", "/cloud/v1/images/generations"],
    ["Audio", "/cloud/v1/audio/speech"],
    ["Text", "/cloud/v1/chat/completions"],
    ["Async override", "/cloud/v1/{path}?proxy_mode=async"],
  ],
};

function renderGuide(group = "images") {
  $$("[data-guide]").forEach((button) => button.classList.toggle("active", button.dataset.guide === group));
  const base = location.origin;
  $("#endpointGuide").innerHTML = guides[group].map(([label, path], index) => {
    const id = `guide-${group}-${index}`;
    return `<div class="endpointrow"><button type="button" class="secondary endpoint-label" data-endpoint-detail="${group}:${index}">${esc(label)}</button><code id="${id}">${esc(base + window.routerUrl(path))}</code><button type="button" data-copy="${id}">Copy</button></div>`;
  }).join("");
}

function openEndpointDetail([label,path]) {
  showDetail(label,location.origin + window.routerUrl(path));
  $("#copyDetail").textContent = "Copy";
  const section=$("#detailSections");
  const nav=document.createElement("div");
  nav.className="formactions";
  const targets=[["Models and routes","profiles"],["Provider connections","accounts"]];
  for (const [title,panel] of targets) {
    const link=document.createElement("button");
    link.type="button";
    link.textContent=title;
    link.onclick=()=>$("#detailDialog").close();
    if (state.user) link.dataset.openWorkPanel=panel;
    else link.dataset.authRequired="true";
    nav.append(link);
  }
  const test=document.createElement("button");
  test.type="button";
  test.textContent="Open Playground";
  test.dataset.page="playground";
  test.dataset.authRequired="true";
  test.onclick=()=>$("#detailDialog").close();
  nav.append(test);
  section.append(nav);
  if (!state.user) return;
  const matching = Object.entries(PLAYGROUND_DEFAULTS).find(([,spec])=>path.endsWith("/"+spec.endpoint));
  const routes = matching ? state.profiles.filter(profile=>profile.capability===matching[0]) : [];
  if (!routes.length) return;
  const list = document.createElement("div");
  list.className = "endpoint-related-models";
  for (const profile of routes) {
    const link = document.createElement("button");
    link.type = "button";
    link.className = "secondary";
    link.textContent = profile.public_id;
    link.dataset.openWorkPanel = "profiles";
    link.dataset.editProfile = profile.id;
    link.onclick = () => $("#detailDialog").close();
    list.append(link);
  }
  section.append(list);
}

async function openRouteChecks(model = "") {
  showDetail("Check saved routes","Checking saved profiles and schemas…");
  const dialog=$("#detailDialog"), detail=$("#detailSections");
  try {
    const result=await api(scopedPath("/api/v15/model-checks"+(model?"?public_id="+encodeURIComponent(model):"")));
    if (!dialog.open || $("#detailTitle").textContent !== "Check saved routes") return;
    $("#detailBody").textContent = "Configuration check complete. No inference ran.";
    const list=document.createElement("ul");
    list.className="route-check-results";
    for (const row of result.items || []) {
      const li=document.createElement("li");
      li.textContent=row.name+" · "+(cloudCaps[row.capability] || row.capability)+" · "+row.detail;
      li.dataset.check=row.status;
      list.append(li);
    }
    if (!list.children.length) list.textContent = "No saved routes to check.";
    const help=document.createElement("button");
    help.type="button";help.className="secondary";help.textContent="Ask Router AI";
    help.dataset.routingHelp="reviewing these route checks"+(model?" for "+model:"")+". "+list.textContent.slice(0,1500);
    detail.append(list,help);
  } catch(error) {
    $("#detailBody").textContent=error.message;
  }
}

function renderQueryReference() {
  const filter = $("#queryFilter").value.trim().toLowerCase();
  const imageKeyControl = {
    name: "imgkey",
    scope: "image edits only",
    example: "?imgkey=images",
    description: "The single image-key control. Choose the provider field in the Image key box; this control is omitted from generation requests.",
  };
  const unique = new Map();
  [...state.queryReference, imageKeyControl].forEach((item) => {
    const name = String(item.name || "").toLowerCase();
    const scope = String(item.scope || "").toLowerCase();
    if (name === "image_key" || name === "imagekey" || scope.includes("provider image field")) return;
    unique.set(`${item.name || ""}|${item.example || ""}`, item);
  });
  const items = [...unique.values()].filter((item) => !filter || pretty(item).toLowerCase().includes(filter));
  $("#queryReference").innerHTML = items.length
    ? `<b>Control</b><b>Example</b><b>Purpose</b>${items.map((item) => `<code>${esc(item.name || "")}</code><span>${esc(item.example || item.scope || "")}</span><span>${esc(item.description || item.scope || "")}</span>`).join("")}`
    : `<div class="empty">No controls match this filter.</div>`;

  $("#imageKeyOptions").innerHTML = discoveredImageKeys().map((key) => `<option value="${esc(key)}"></option>`).join("");
  const queryNames = [...new Set([...unique.values()].map((item) => String(item.name || "").replace(/^(provider|edit|create)\./, "")).filter(Boolean))].sort();
  $("#queryControlOptions").innerHTML = queryNames.map((name) => `<option value="${esc(name)}"></option>`).join("");
}

async function loadQueryReference() {
  const data = await api("/api/v15/query-reference");
  state.queryReference = data.items || [];
  renderQueryReference();
}

async function loadModelCatalog() {
  const account=state.user;
  const owner=state.scopeUserId;
  const data = await api(account?scopedPath("/api/v15/model-catalog"):"/v1/models");
  if(account!==state.user || owner!==state.scopeUserId)return;
  state.catalog = (data.data || []).map((item, index) => ({
    ...item,
    query_parameters: normalizeRouteQueryParameters(item),
    _catalogKey: catalogKey(item, index),
  }));
  if (state.queryBuilderRouteKey && !catalogItem(state.queryBuilderRouteKey)) {
    state.queryBuilderRouteKey = "";
    state.queryBuilderParams = {};
  }
  renderQueryReference();
  renderQueryBuilder();
  renderModelHub();
  if (state.user) {renderProfiles();renderPlayground();}
}

function renderModelHub(){window.Desk?.render();}

function renderQueryBuilder() {
  const select = $("#queryRoute");
  const selectedValue = state.queryBuilderRouteKey;
  const routeFilter = $("#queryRouteFilter").value.trim().toLowerCase();
  const groups = new Map();
  learnedCatalogItems().forEach((item) => {
    if (routeFilter && item._catalogKey !== selectedValue && !pretty({
      provider: item.provider,
      model: item.provider_model,
      id: item.id,
      capability: item.capability,
      image_key: item.image_key,
    }).toLowerCase().includes(routeFilter)) return;
    const provider = item.provider || item.owned_by || "other";
    if (!groups.has(provider)) groups.set(provider, []);
    groups.get(provider).push(item);
  });
  select.innerHTML = `<option value="">Select a learned route</option>` + [...groups.entries()].map(([provider, items]) => (
    `<optgroup label="${esc(provider)}">${items.map((item) => `<option value="${esc(item._catalogKey)}">${esc(item.provider_model || item.id)} · ${esc(item.capability || "unknown")}${item.image_key ? ` · ${esc(item.image_key)}` : ""}</option>`).join("")}</optgroup>`
  )).join("");
  select.value = selectedValue;

  const route = catalogItem(selectedValue);
  const editRoute = route?.capability === "images.edit";
  const imageField = $("#queryImageKey");
  imageField.disabled = Boolean(route && !editRoute);
  imageField.value = editRoute ? String(state.queryBuilderParams.imgkey || route.image_key || "") : "";
  $("#queryBuilderHint").textContent = !route
    ? "Choose a learned route. Its successful controls and provider parameters will be loaded into the builder."
    : editRoute
      ? `Edit route for ${route.provider}. The image key is sent only to /images/edits; it is never added to generations.`
      : `${route.capability} route for ${route.provider}. Image keys are disabled because this is not an edit route.`;

  const entries = Object.entries(state.queryBuilderParams);
  $("#queryParameters").innerHTML = entries.map(([key, value]) => (
    `<span class="parameteritem"><code>${esc(key)}=${esc(typeof value === "object" ? JSON.stringify(value) : value)}</code><button type="button" title="Remove parameter" aria-label="Remove ${esc(key)}" data-remove-query-param="${esc(encodeURIComponent(key))}">&times;</button></span>`
  )).join("") || `<span class="formhint">This route has no saved query parameters. Add any provider parameter below.</span>`;
  $("#queryBuiltModel").textContent = route ? (route.profile_alias || route.provider_model || route.id) : "Select a learned route.";
  $("#queryBuiltUri").textContent = directRouteUri(route, state.queryBuilderParams);
}

function selectQueryRoute(key) {
  const route = catalogItem(key);
  state.queryBuilderRouteKey = route?._catalogKey || "";
  state.queryBuilderParams = route ? {...(route.query_parameters || {})} : {};
  if (route?.capability === "images.edit" && route.image_key) {
    state.queryBuilderParams.imgkey = route.image_key;
  } else {
    delete state.queryBuilderParams.imgkey;
  }
  renderQueryBuilder();
}

function setSignedIn(user, csrf) {
  if (!user) {
    closeRequestStream();
    state.assistantMessages=[];state.assistantConversationId="";$("#assistantMessages").replaceChildren();
    $("#quickCloud").reset();$("#accountForm").reset();$("#profileForm").reset();$("#assistantForm").reset();
    state.catalog=[];state.keys=[];state.users=[];state.profiles=[];state.modelRouters=[];state.accounts=[];state.learnedRoutes=[];
    state.playgroundProfileId="";delete $("#playgroundForm").dataset.loadedSelection;
    $("#playgroundResult").replaceChildren();
    $("#playgroundReview").replaceChildren();
    $("#playgroundForm").reset();
    if(playgroundMediaUrl)URL.revokeObjectURL(playgroundMediaUrl);
    playgroundMediaUrl="";
  }
  state.user = user;
  state.csrf = csrf || "";
  state.scopeUserId = user ? Number(user.id) : null;
  window.TankSettings?.clear?.();
  ++keyEpoch; ++groupEpoch; ++accessVersion;
  delete $("#newRouterKeyForm").dataset.owner;
  if(user)prepareKeyCreator();
  else $("#newRouterKeyForm").reset();
  groupDialog.close();modelAccessDialog.close();
  TankStudio.session(user);
  $("#activeUser").hidden = !user;
  $("#signOutButton").hidden = !user;
  $("#signInButton").hidden = Boolean(user);
  $("#activeUser").textContent = user ? `${user.display_name || user.username} · ${user.role}` : "";
  $$(".privateonly").forEach((element) => element.hidden = !user);
  $$(".adminonly").forEach((element) => element.hidden = !user || user.role !== "admin");
  const viewer = user?.role === "viewer";
  ["#accountForm", "#profileForm", "#rotateKey", "#logPrivacy"].forEach((selector) => {
    const element = $(selector);
    if (element) element.hidden = Boolean(viewer);
  });
  if (!user && !["status", "endpoints"].includes(state.activePage)) state.activePage = "status";
  switchPage(state.activePage, false);
  if (user?.role === "admin") loadMediaCache().catch(console.error);
  for(const b of $$("[data-routing-help]"))if(b.textContent.trim()==="Ask Router AI"||b.textContent.trim()==="Setup guide")b.textContent=user?.role==="admin"?"Ask Router AI":"Setup guide";
  for(const b of $$("[data-open-composition]"))b.disabled=!!viewer;
  if (user) loadModelCatalog().catch(error=>toast(error.message,true));
}

function switchPage(page, scroll = true) {
  let selected = String(page || "status");
  if (["workspace", "cloud", "logs", "playground", "models", "agents", "local-inference"].includes(selected) && !state.user) selected = "status";
  if (selected === "admin" && state.user?.role !== "admin") selected = "status";
  $("#globalCatalogPanel").hidden = state.user?.role !== "admin";
  state.activePage = selected;
  window.TankTasks?.setSignedIn(Boolean(state.user));
  document.body.classList.toggle("logs-view-active", selected === "logs");
  requestAnimationFrame(() => {
    const shell = $(".sticky-shell");
    if (shell) document.documentElement.style.setProperty("--sticky-shell-height", `${Math.ceil(shell.getBoundingClientRect().height)}px`);
  });
  $$("#primaryTabs [data-page]").forEach((button) => {
    button.classList.toggle("active", button.dataset.page === selected);
  });
  $$('[data-page-panel]').forEach((panel) => {
    const active = panel.dataset.pagePanel === selected;
    panel.hidden = !active;
    panel.classList.toggle("active", active);
  });
  $("#adminScopeBar").hidden = !(
    state.user?.role === "admin" && ["models", "workspace", "cloud", "logs", "playground"].includes(selected)
  );
  TankStudio.pageOpened(selected);
  if (selected === "cloud" && state.user) scheduleCloudDiscovery();
  if (selected === "logs" && state.user) loadLogs().catch(console.error);
  if (scroll) window.scrollTo({top: 0, behavior: "smooth"});
}

function openAuthDialog() {
  const dialog = $("#authDialog");
  if (!dialog.open) dialog.showModal();
  const form = $("#setupForm").hidden ? $("#loginForm") : $("#setupForm");
  setTimeout(() => form.querySelector("input:not([type=hidden])")?.focus(), 0);
}

function selectedOwnerId() {
  return Number(state.scopeUserId || state.user?.id || 0);
}

function selectedOwner() {
  const ownerId = selectedOwnerId();
  return state.users.find((item) => Number(item.id) === ownerId) || state.user;
}

function scopedPath(path) {
  path = window.routerUrl(path);
  if (!state.user || state.user.role !== "admin" || selectedOwnerId() === Number(state.user.id)) return path;
  return `${path}${path.includes("?") ? "&" : "?"}user_id=${encodeURIComponent(selectedOwnerId())}`;
}

function artifactPath(path, ownerId = null) {
  path = window.routerUrl(path);
  if (String(path).includes("user_id=")) return path;
  if (ownerId && state.user?.role === "admin") {
    return `${path}${path.includes("?") ? "&" : "?"}user_id=${encodeURIComponent(ownerId)}`;
  }
  return scopedPath(path);
}

function scopedBody(body = {}) {
  if (!state.user || state.user.role !== "admin" || selectedOwnerId() === Number(state.user.id)) return body;
  return {...body, user_id: selectedOwnerId()};
}

async function restoreSession() {
  let data;
  try {
    data = await api("/api/v15/auth/me");
  } catch (_) {
    setSignedIn(null, "");
    return;
  }
  setSignedIn(data.user, data.csrf_token);
  if(state.activePage==="status")switchPage("models",false);
  state.keys = data.router_keys || [];
  try {
    await loadPrivateData();
  } catch (error) {
    toast("Some account settings failed to load: " + error.message, true);
  }
}

async function loadPrivateData(refreshAdmin = true) {
  if (!state.user) return;
  const requestedOwner=selectedOwnerId();
  const [providers, accounts, profiles, modelRouters, keys, imageRetention, learnedRoutes, logPrivacy, imageOutputProfiles] = await Promise.all([
    api(`/api/v15/providers?all=${state.user.role === "admin"}`),
    api(scopedPath("/api/v15/provider-accounts")),
    api(scopedPath("/api/v15/model-profiles")),
    api(scopedPath("/api/v15/model-routers")),
    api(scopedPath("/api/v15/router-keys")),
    api(scopedPath("/api/v15/account/image-retention")),
    api("/api/v15/learned-routes"),
    api(scopedPath("/api/v15/logs/privacy")),
    api("/api/v15/image-output-profiles"),
  ]);
  if(!state.user || requestedOwner!==selectedOwnerId())return;
  state.providers = providers.items || [];
  state.accounts = accounts.items || [];
  state.profiles = profiles.items || [];
  state.modelRouters = modelRouters.items || [];
  state.imageOutputProfiles = imageOutputProfiles.items || [];
  renderImagePresetChoices();
  state.keys = keys.items || [];
  state.imageRetention = imageRetention || state.imageRetention;
  state.logPrivacy = Boolean(logPrivacy?.readable);
  state.learnedRoutes = (learnedRoutes.items || []).map((item, index) => ({...item, _playgroundId: learnedPlaygroundId(item, index)}));
  renderPrivate();
  // The account scope is useful immediately.  Do not leave the selector blank
  // while the broader administrator data set is still loading (or if one of
  // its optional health/module calls fails).
  if (state.user.role === "admin") renderAdminScope();
  if (state.activePage === "logs") await loadLogs();
  startRequestStream();
  if (state.user.role === "admin" && refreshAdmin) await loadAdminData();
}

function renderPrivate() {
  const urlFor = path => window.routerUrl ? window.routerUrl(path) : path;
  const base = location.origin + urlFor("/v1");
  const cloudBase = location.origin + urlFor("/cloud/v1");
  const owner = selectedOwner();
  const activeKey = state.keys.find((item) => item.active);
  $("#clientBaseUrl").textContent = base;
  $("#clientUserUrl").textContent = location.origin + window.routerUrl("/api/" + encodeURIComponent(owner?.username || state.user.username) + "/v1");
  $("#clientModelsUrl").textContent = `${base}/models`;
  $("#clientCloudUrl").textContent = cloudBase;
  $("#accountOverview").innerHTML = [
    metric("Account", owner?.role || state.user.role, owner?.username || state.user.username),
    metric("Provider accounts", state.accounts.length, `${state.accounts.filter((item) => item.enabled).length} enabled`),
    metric("Model profiles", state.profiles.length, `${new Set(state.profiles.map((item) => item.public_id)).size} model IDs`),
    metric(
      "Router key",
      activeKey?.key_suffix ? `••••••${activeKey.key_suffix}` : "None",
      activeKey?.recoverable ? "Encrypted and password protected" : "Legacy hash-only key",
    ),
  ].join("");
  $("#overviewModels").innerHTML = state.profiles.map((profile) => `<div class="listrow"><div><b>${esc(profile.public_id)}</b><small>${esc(profile.display_name)}</small></div><div><span class="badge">${esc(profile.capability)}</span><small>${esc(profile.provider_slug)} · ${esc(profile.provider_model)}</small></div><div></div></div>`).join("") || `<div class="empty"><b>No router model IDs are saved.</b><small>Add provider credentials, then open Model profiles and choose a learned route.</small><button type="button" data-open-work-panel="profiles">Open model profiles</button></div>`;
  $("#retainImageArtifacts").checked = Boolean(state.imageRetention?.retain_image_artifacts);
  $("#retainImageArtifacts").disabled = state.user.role === "viewer";
  $("#logPrivacy").checked = state.logPrivacy;
  renderAccounts();
  renderProfiles();
  renderKeys();
  renderPlayground();
}

function renderPlayground() {
  const form = $("#playgroundForm");
  if (!form) return;
  const select = form.elements.profile_id;
  const current = state.playgroundProfileId;
  const localEmbeddingId = "local-embedding";
  const localAudio = state.catalog.filter(item=>item.installed && ["audio.speech","audio.transcribe"].includes(item.capability) && !item.profiles && !item.router_tree);
  const extra = state.catalog.filter(m=>!m.profiles && !localAudio.includes(m) &&
    (!m.router_tree||m.global_model) && !["tank-decisions","sentence-transformers/all-MiniLM-L6-v2"].includes(m.id)
    && m.installed!==false && m.capabilities?.some(cap=>PLAYGROUND_DEFAULTS[cap]));
  const learned = state.learnedRoutes;
  const trees = state.modelRouters.filter(item => item.enabled && Object.keys(item.bindings || {}).some(cap => PLAYGROUND_DEFAULTS[cap]));
  const knownSelection = extra.some(m=>"catalog:"+m.id===current)||current==="local-decisions" || trees.some(item => "router:"+item.id === current) || current === localEmbeddingId || state.profiles.some((profile) => String(profile.id) === String(current)) || learned.some((item) => item._playgroundId === current) || localAudio.some((item) => localAudioPlaygroundId(item) === current);
  select.innerHTML = `<option value="">Try an unsaved provider model</option><optgroup label="Built-in local models"><option value="local-decisions">Tank decisions</option><option value="${localEmbeddingId}">sentence-transformers/all-MiniLM-L6-v2 · local CPU embeddings</option>${localAudio.map((item) => `<option value="${esc(localAudioPlaygroundId(item))}">${esc(item.id)} · ${esc(item.capability)}</option>`).join("")}</optgroup><optgroup label="Shared and local catalog">${extra.map(m=>`<option value="catalog:${esc(m.id)}">${esc(m.id)}</option>`).join("")}</optgroup><optgroup label="Named router models">${trees.map(item => `<option value="router:${item.id}">${esc(item.public_id)}</option>`).join("")}</optgroup><optgroup label="Saved model profiles">${state.profiles.filter(p=>p.enabled&&!p.query_controls?.router_component).map((profile) => `<option value="${profile.id}">${esc(profile.public_id)} · ${esc(profile.capability)}</option>`).join("") || '<option disabled>No saved model profiles yet</option>'}</optgroup><optgroup label="Successful learned routes">${learned.map((item) => `<option value="${esc(item._playgroundId)}">${esc(item.provider)} · ${esc(item.model)} · ${esc(item.capability)} · ${Number(item.success_count || 0)} completed</option>`).join("") || '<option disabled>No successful routes recorded yet</option>'}</optgroup>`;
  select.value = knownSelection ? String(current) : "";
  state.playgroundProfileId = select.value;
  const selected = state.profiles.find((profile) => String(profile.id) === select.value);
  const learnedRoute = learned.find((item) => item._playgroundId === select.value);
  const localDecision=select.value==="local-decisions";
  const localEmbedding = select.value === localEmbeddingId;
  const localAudioModel = localAudio.find((item) => localAudioPlaygroundId(item) === select.value);
  const other=extra.find(m=>"catalog:"+m.id===select.value);
  const tree = other?{public_id:other.id,bindings:Object.fromEntries(other.capabilities.map(cap=>[cap,[]]))}:trees.find(item => "router:"+item.id === select.value);
  const validOps = tree ? Object.keys(tree.bindings).filter(cap => PLAYGROUND_DEFAULTS[cap])
    : selected ? state.profiles.filter(profile => profile.enabled && profile.public_id === selected.public_id).map(profile => profile.capability)
    : [];
  const requestedOp = form.elements.capability.value;
  if(selected?.query_controls?.vision_input===true)validOps.push("vision");
  const capability = selected&&requestedOp==="vision"&&validOps.includes("vision")?"vision":localDecision?"decisions":localEmbedding ? "embeddings" : (localAudioModel?.capability || learnedRoute?.capability || selected?.capability ||
    (tree && !validOps.includes(requestedOp) ? validOps[0] : requestedOp==="vision"&&!tree?"chat":requestedOp) || "images.generate");
  const setupChanged = form.dataset.loadedSelection !== select.value || form.dataset.loadedOperation !== capability;
  form.dataset.loadedSelection = select.value;
  form.dataset.loadedOperation = capability;
  for (const option of form.elements.capability.options) option.disabled = tree||selected ? !validOps.includes(option.value) :
    localEmbedding||localDecision||localAudioModel||learnedRoute ? option.value!==capability : option.value==="vision";
  form.elements.capability.value = capability;
  const previousProvider = form.elements.provider_slug.value;
  const previousAccount = form.elements.provider_account_id.value;
  const enabledProviders = state.providers.filter(provider => provider.enabled !== false && provider.enabled !== 0);
  form.elements.provider_slug.innerHTML = enabledProviders.map(provider => `<option value="${esc(provider.slug)}">${esc(provider.display_name || provider.slug)}</option>`).join("");
  if (enabledProviders.some(provider => provider.slug === previousProvider)) form.elements.provider_slug.value = previousProvider;
  if (tree) {
    form.elements.provider_model.value = tree.public_id;
    form.elements.endpoint_path.value = PLAYGROUND_DEFAULTS[capability].endpoint;
    form.elements.attachment_key.value = PLAYGROUND_DEFAULTS[capability].attachment;
    form.elements.query_controls.value = "{}";
    form.elements.provider_params.value = "{}";
  } else if(localDecision){
    form.elements.provider_model.value="tank-decisions";
    form.elements.query_controls.value=form.elements.provider_params.value="{}";
  } else if (localEmbedding) {
    form.elements.provider_model.value = "sentence-transformers/all-MiniLM-L6-v2";
    form.elements.endpoint_path.value = "embeddings";
    form.elements.attachment_key.value = "";
    form.elements.query_controls.value = "{}";
    form.elements.provider_params.value = "{}";

  } else if (localAudioModel) {
    form.elements.provider_model.value = localAudioModel.id;
    form.elements.endpoint_path.value = PLAYGROUND_DEFAULTS[capability]?.endpoint || "";
    form.elements.attachment_key.value = PLAYGROUND_DEFAULTS[capability]?.attachment || "";
    form.elements.query_controls.value = "{}";
    form.elements.provider_params.value = "{}";

  } else if (learnedRoute) {
    const pattern = learnedRoute.query_patterns?.[0] || {};
    form.elements.provider_slug.value = learnedRoute.provider || "";
    form.elements.provider_model.value = learnedRoute.model || "";
    form.elements.endpoint_path.value = PLAYGROUND_DEFAULTS[capability]?.endpoint || "";
    form.elements.attachment_key.value = capability === "images.edit" ? (pattern.image_key || learnedRoute.image_keys?.[0] || "images") : "";
    form.elements.query_controls.value = pretty(pattern.controls || {});
    form.elements.provider_params.value = pretty(pattern.provider_params || {});

  } else if (selected) {
    const account = state.accounts.find(item => String(item.id) === String(selected.provider_account_id));
    if (account) form.elements.provider_slug.value = account.provider_slug;
  }
  form.elements.provider_account_id.innerHTML = '<option value="">Use a request-only key</option>' + state.accounts.filter(account => account.provider_slug === form.elements.provider_slug.value && account.enabled).map(account => `<option value="${account.id}">${esc(account.label)}</option>`).join("");
  if ([...form.elements.provider_account_id.options].some(option => option.value === previousAccount)) form.elements.provider_account_id.value = previousAccount;
  if (learnedRoute && setupChanged) {
    const account = state.accounts.find((item) => item.provider_slug === learnedRoute.provider && item.enabled);
    if (account) form.elements.provider_account_id.value = String(account.id);
  }
  if (selected) {
    form.elements.provider_account_id.value = String(selected.provider_account_id || "");
    form.elements.provider_model.value = selected.provider_model || "";
    form.elements.endpoint_path.value = selected.endpoint_path || (PLAYGROUND_DEFAULTS[capability]?.endpoint || "");
    form.elements.attachment_key.value = selected.image_key || (PLAYGROUND_DEFAULTS[capability]?.attachment || "");
    form.elements.query_controls.value = pretty(selected.query_controls || {});
    form.elements.provider_params.value = pretty(selected.provider_params || {});
  } else if (!form.elements.endpoint_path.value) {
    applyPlaygroundCapabilityDefaults(capability, false);
  }
  if (setupChanged) {
    if(select.value)form.elements.temporary_key.value="";
    if(!select.value)form.elements.attachment_key.value=PLAYGROUND_DEFAULTS[capability]?.attachment||"";
    form.elements.chat_limit.value=form.elements.chat_temp.value="";
    form.elements.speech_voice.value=capability==="audio.speech"?"alloy":"";
    form.elements.payload.value = pretty(PLAYGROUND_DEFAULTS[capability]?.payload || {});
    syncPlaygroundBasics(form);
  }
  const draftReady = Boolean(form.elements.provider_slug.value && (form.elements.provider_account_id.value || form.elements.temporary_key.value.trim()) && form.elements.provider_model.value.trim());
  updateTestFields();
  const localModel = localDecision || localEmbedding || Boolean(localAudioModel);
  const run = form.querySelector("button[type=submit]");
  run.disabled = Boolean(run.dataset.running) || (!localModel && !tree && !selected && !draftReady) || state.user?.role === "viewer";
  $("#playgroundRouteHint").textContent = learnedRoute
    ? (draftReady ? "Working route loaded. Run it; a completed run saves it as your reusable router model." : `Working route loaded. Add/select a saved ${learnedRoute.provider} account in Advanced setup, then Run will be enabled.`)
    : localModel ? "Built-in local model selected. It runs through the router and needs no provider account."
      : tree ? "Choose one of this model’s bound operations."
        : selected ? "This run uses the saved provider connection and settings."
        : "Choose a successful route or local model. For a new model, open Provider setup and select a connection and model.";
  window.Desk?.test();
}

function applyPlaygroundCapabilityDefaults(capability, replacePayload = true) {
  const form = $("#playgroundForm");
  const defaults = PLAYGROUND_DEFAULTS[capability] || PLAYGROUND_DEFAULTS["images.generate"];
  form.elements.endpoint_path.value = defaults.endpoint;
  form.elements.attachment_key.value = defaults.attachment;
  if (replacePayload) form.elements.payload.value = pretty(defaults.payload);
  syncPlaygroundBasics(form);
}

async function fileAsDataUri(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error || new Error("Could not read attachment."));
    reader.readAsDataURL(file);
  });
}

function renderAccounts() {
  const select = $("#accountForm [name=provider_id]");
  select.innerHTML = state.providers.map((provider) => `<option value="${provider.id}">${esc(provider.display_name)} (${esc(provider.slug)})</option>`).join("");
  const editable = state.user.role !== "viewer";
  $("#accountList").innerHTML = state.accounts.map((account) => `<div class="listrow"><div><b>${esc(account.provider_name)}</b><small>${esc(account.label)}</small></div><div><span class="badge ${account.enabled ? "ok" : "warn"}">${account.enabled ? "Enabled" : "Disabled"}</span><small>${account.has_secret ? "Credential stored" : "No credential"}</small></div><div class="actions">${editable ? `<button type="button" data-discover-account="${account.id}">Select models</button><button type="button" data-edit-account="${account.id}">Edit</button><button class="danger" type="button" data-delete-account="${account.id}">Delete</button>` : ""}</div></div>`).join("") || `<div class="empty"><b>No provider credentials are saved for this account.</b><small>Select a provider, enter its API key, and save it. Model profiles cannot be saved until this step is complete.</small></div>`;
}

function renderLearnedProfiles() {
  const filter = $("#profileCatalogFilter").value.trim().toLowerCase();
  const capability = $("#profileCatalogCapability").value;
  const available = learnedCatalogItems();
  const items = available.filter((item) => {
    if (capability && item.capability !== capability) return false;
    if (!filter) return true;
    return pretty({
      id: item.id,
      provider: item.provider,
      model: item.provider_model,
      capability: item.capability,
      image_key: item.image_key,
      query: item.query_string,
    }).toLowerCase().includes(filter);
  });
  const editable = state.user.role !== "viewer";
  $("#learnedProfileList").innerHTML = items.map((item) => {
    const learned = item.source === "successful_route";
    const detail = item.image_key ? `image key: ${item.image_key}` : (item.query_string || "No saved query parameters");
    return `<div class="listrow"><div><b>${esc(item.provider_model || item.id)}</b><small>${esc(item.id)}</small></div><div><span class="badge ${learned ? "ok" : ""}">${esc(item.capability || "unknown")}</span><small>${esc(item.provider || item.owned_by || "unknown")} · ${esc(detail)}${learned ? ` · ${Number(item.success_count || 0)} successful` : " · provider catalog"}</small></div><div class="actions">${editable ? `<button type="button" data-use-catalog-route="${esc(item._catalogKey)}">Use route</button>` : ""}<button type="button" data-copy-catalog-uri="${esc(item._catalogKey)}">Copy URI</button><button type="button" data-detail-catalog-route="${esc(item._catalogKey)}">JSON</button></div></div>`;
  }).join("") || `<div class="empty"><b>${available.length ? "No learned routes match this filter." : "No routes are available yet."}</b><small>${available.length ? "Clear the filters to see the learned routes. The complete discovery response remains available at /v1/models." : "Complete one successful direct provider request. The proxy adds its provider, model, capability, image key, and query controls here."}</small></div>`;
}

const IMAGE_PROFILE_SWITCHES = ["technical_repair","repair_prompt_rewrite","image_contract_repair","image_route_fallback","prompt_enhancement_enabled","image_prompt_vision"];

function renderImagePresetChoices() {
  for(const select of $$("[data-image-preset-choice]")){
    const value=select.value;
    select.replaceChildren(new Option("Use default",""),new Option("Off for this model","off"),
      ...state.imageOutputProfiles.map(item=>new Option(item.label,item.id)));
    select.value=[...select.options].some(item=>item.value===value)?value:"";
  }
}
function syncProfileControls(form) {
  const capability=form.elements.capability?.value || "";
  const visible={image:capability.startsWith("images."),edit:capability==="images.edit",
    text:["chat","responses","completions"].includes(capability)};
  for(const block of $$("[data-profile-view]",form)) block.hidden=!visible[block.dataset.profileView];
}
window.addEventListener("tank-settings-saved",async()=>{
  state.imageOutputProfiles=(await api("/api/v15/image-output-profiles")).items || [];
  renderImagePresetChoices();
});
$("#profileForm").elements.capability.addEventListener("change",()=>syncProfileControls($("#profileForm")));
const TEXT_APIS=["chat","responses","completions"];
function profileTextApis(profile) {
  const cap=profile.capability;
  if(!TEXT_APIS.includes(cap))return [];
  return [...new Set([cap,...(profile.query_controls?.native_text_apis || [])])];
}
function setTransportControls(form, controls = {}) {
  syncProfileControls(form);
  const declared=new Set(controls.native_text_apis || []);
  for(const cap of TEXT_APIS)form.elements["native_"+cap].checked=declared.has(cap);
  form.elements.vision_input.value=typeof controls.vision_input==="boolean"?String(controls.vision_input):"";
  if(form.elements.image_output_profile)form.elements.image_output_profile.value=controls.image_output_profile || "";
  for (const key of IMAGE_PROFILE_SWITCHES) {
    if (form.elements[key]) form.elements[key].value = typeof controls[key] === "boolean" ? String(controls[key]) : "";
  }
  if (form.elements.image_ack_mode) form.elements.image_ack_mode.value = controls.image_ack_mode || "";
  for (const key of EXIF_INPUTS) {
    if (form.elements["exif_"+key]) form.elements["exif_"+key].value = controls.output_exif?.[key] || "";
  }
  if (form.elements.output_format_mode) form.elements.output_format_mode.value = controls.return_passthrough === true ? "passthrough" : (controls.return_format || (controls.return_passthrough === false ? "auto" : ""));
  const response = String(controls.response_format || controls.return_mode || "").toLowerCase();
  const url = controls.return_url;
  const b64 = controls.return_b64;
  form.elements.client_return_mode.value = controls.client_return_mode === "quad" ? "quad"
    : controls.client_return_mode === "provider" || controls.response_delivery === "provider" ? "provider"
    : url === false && b64 !== false ? "b64_only"
    : b64 === false && url !== false ? "url_only"
      : response === "url" || response === "link" ? "url"
        : response === "b64_json" || response === "base64" || response === "b64" ? "b64"
          : ["both", "base64_first"].includes(controls.client_return_order) ? "b64"
            : controls.client_return_order === "url_first" ? "url" : "global";
  form.elements.provider_input_mode.value = ["auto", "b64", "url"].includes(controls.provider_input_mode) ? controls.provider_input_mode : "auto";
  form.elements.provider_output_mode.value = ["auto", "b64", "url"].includes(controls.provider_output_mode) ? controls.provider_output_mode : "auto";
  const proxyMode = String(
    controls.proxy_mode || controls.transport_mode || controls.sync_mode || controls.proxy?.mode || "",
  ).toLowerCase();
  form.elements.proxy_mode.value = ["sync", "async"].includes(proxyMode) ? proxyMode : "auto";
  form.elements.link_client_return.checked = Boolean(controls.link_client_return);
}

function transportControlsFromForm(form, controls) {
  const result = {...(controls || {})};
  const preset=form.elements.image_output_profile;
  if(preset?.value) result.image_output_profile=preset.value;
  else delete result.image_output_profile;
  for (const key of IMAGE_PROFILE_SWITCHES) {
    const field = form.elements[key];
    if (!field) continue;
    if (field.value) result[key] = field.value === "true";
    else delete result[key];
  }
  if (form.elements.image_ack_mode) {
    const acknowledgement = form.elements.image_ack_mode.value;
    if (acknowledgement) result.image_ack_mode = acknowledgement;
    else delete result.image_ack_mode;
  }
  if (form.elements.output_format_mode) {
    const format = form.elements.output_format_mode.value;
    delete result.return_format; delete result.return_passthrough;
    if (format) result.return_passthrough = format === "passthrough";
    if (["webp","jpeg","png"].includes(format)) result.return_format = format;
  }
  ["response_format", "return_mode", "return_url", "return_b64", "client_return_mode", "client_return_order", "response_delivery", "provider_input_mode", "provider_output_mode", "proxy_mode", "transport_mode", "sync_mode", "sync", "async"].forEach((key) => delete result[key]);
  const clientMode = form.elements.client_return_mode.value;
  if (clientMode === "url") { result.client_return_mode = "both"; result.client_return_order = "url_first"; }
  if (clientMode === "b64") { result.client_return_mode = "both"; result.client_return_order = "base64_first"; }
  if (clientMode === "quad") result.client_return_mode = "quad";
  if (clientMode === "b64_only") { result.return_b64 = true; result.return_url = false; }
  if (clientMode === "url_only") { result.return_b64 = false; result.return_url = true; }
  if (clientMode === "provider") result.client_return_mode = "provider";
  if (form.elements.provider_input_mode.value !== "auto") result.provider_input_mode = form.elements.provider_input_mode.value;
  if (form.elements.provider_output_mode.value !== "auto") result.provider_output_mode = form.elements.provider_output_mode.value;
  if (["sync", "async"].includes(form.elements.proxy_mode.value)) result.proxy_mode = form.elements.proxy_mode.value;
  if (form.elements.link_client_return.checked) {
    result.link_client_return = true;
    if (form.elements.provider_output_mode.value === "b64") result.response_format = "b64_json";
    if (form.elements.provider_output_mode.value === "url") result.response_format = "url";
  }
  return result;
}

const ROUTER_CAPABILITIES = [
  ["chat", "Chat", ["chat", "responses", "completions"]],
  ["vision", "Vision chat", ["chat", "responses", "completions"]],
  ["embeddings", "Embeddings", ["embeddings"]],
  ["decisions", "Decisions", ["decisions"]],
  ["images.generate", "Image generation", ["images.generate"]],
  ["images.edit", "Image editing", ["images.edit"]],
  ["video.generate","Video generation",["video.generate"]],
  ["video.edit","Video editing",["video.edit"]],
  ["audio.speech", "Text to speech", ["audio.speech"]],
  ["audio.transcribe", "Speech to text", ["audio.transcribe"]],
  ["audio.translate", "Audio translation", ["audio.translate"]],
];
function renderModelRouters() {
  renderCloudChoices();
  if (state.activePage === "cloud") scheduleCloudDiscovery();
  const form = $("#modelRouterForm");
  if (!form) return;
  const editable = state.user?.role !== "viewer";
  const bindings = form.elements.id.value
    ? (state.modelRouters.find((item) => String(item.id) === String(form.elements.id.value))?.bindings || {})
    : {};
  const localChoices = [
    ...state.catalog.filter(m => m.owned_by === "local-whisper" && (m.installed || m.loaded) && m.capabilities?.includes("audio.transcribe") && m.id !== "faster-whisper")
      .map(m => ({id:"local:whisper:"+m.id, capability:"audio.transcribe", display_name:"Whisper "+m.id, provider_slug:"Local Whisper", provider_model:m.id})),
    {id:"local:audio:moonshine-en", capability:"audio.transcribe", display_name:"Moonshine STT", provider_slug:"Local audio", provider_model:"moonshine-en"},
    {id:"local:audio:faster-whisper", capability:"audio.transcribe", display_name:"Faster Whisper STT", provider_slug:"Local audio", provider_model:"faster-whisper"},
    {id:"local:audio:moonshine-tts", capability:"audio.speech", display_name:"Moonshine TTS", provider_slug:"Local audio", provider_model:"moonshine-tts"},
    {id:"local:audio:pocket-tts", capability:"audio.speech", display_name:"Pocket TTS", provider_slug:"Local audio", provider_model:"pocket-tts"},
    {id:"local:audio:edge-tts", capability:"audio.speech", display_name:"Edge TTS", provider_slug:"Local audio", provider_model:"edge-tts"},
    {id:"local:decisions:rules",capability:"decisions",display_name:"Tank rules",provider_slug:"Built in",provider_model:"tank-decisions"},
    {id:"local:embeddings:minilm", capability:"embeddings", display_name:"MiniLM embeddings", provider_slug:"Local vector", provider_model:"sentence-transformers/all-MiniLM-L6-v2"},
  ];
  $("#routerBindings").innerHTML = ROUTER_CAPABILITIES.map(([key, label, caps]) => {
    const choices = state.profiles.filter(profile => profile.enabled &&
      (key==="vision" ? (profile.query_controls?.vision_input===true || (bindings[key] || []).map(String).includes(String(profile.id)))
        && TEXT_APIS.includes(profile.capability) : caps.includes(profile.capability)))
      .map((profile) => ({...profile, route_value:String(profile.id), source_label:profile.provider_slug}))
      .concat(localChoices.filter((item) => caps.includes(item.capability)).map((item) => ({...item, route_value:item.id, source_label:item.provider_slug})));
    const selected = new Set((bindings[key] || []).map(String));
    return '<fieldset class="router-binding"><legend>' + esc(label) + '</legend>' +
      (choices.map((profile) => '<label class="checkline"><input type="checkbox" data-router-cap="' + esc(key) + '" value="' + esc(profile.route_value) + '"' +
        (selected.has(String(profile.route_value)) ? " checked" : "") + (editable ? "" : " disabled") + '>' +
        '<span>' + esc(profile.display_name || profile.public_id) + '<small>' + esc(profile.source_label) + ' / ' + esc(profile.provider_model) + '</small></span></label>').join("") ||
        '<small>No saved profiles for this capability.</small>') + '</fieldset>';
  }).join("");
  const policy=state.modelRouters.find(item=>String(item.id)===form.elements.id.value)?.policy || {};
  if(window.TankRoutingRules.modelId()!==form.elements.id.value)window.TankRoutingRules.reset(policy);
  else window.TankRoutingRules.sync();
  $("#modelRouterForm button[type=submit]").disabled = !editable;
  $("#modelRouterList").innerHTML = state.modelRouters.map((item) => {
    const routes = Object.entries(item.bindings || {}).map(([cap, ids]) => cap + ': ' + ids.length).join(' · ');
    return '<div class="listrow"><div><b>' + esc(item.display_name || item.public_id) + '</b><small>' + esc(item.public_id) + '</small></div>' +
      '<div><span class="badge ' + (item.enabled ? "ok" : "warn") + '">' + (item.ai_routing_enabled ? "AI routing" : "First saved route") + '</span><small>' + esc(routes || "No routes") + '</small></div>' +
      '<div class="actions">' + (editable ? '<button type="button" data-compose-router="'+item.id+'">Edit endpoints</button><button type="button" data-edit-router-tree="' + item.id + '">Edit</button><button class="danger" type="button" data-delete-router-tree="' + item.id + '">Delete</button>' : "") + (state.user.role === "admin" ? '<button type="button" data-model-keys="router:' + item.id + '">API keys</button><button type="button" data-share-router="' + item.id + '">Global visibility</button>' : "") + '</div></div>';
  }).join("") || '<div class="empty"><b>No named router models yet.</b><small>Save a name and select one or more routes for the capabilities you want to expose.</small></div>';
}
function renderProfiles() {
  const select = $("#profileForm [name=provider_account_id]");
  select.innerHTML = state.accounts.length
    ? `<option value="">Select a provider account</option>${state.accounts.map((account) => `<option value="${account.id}">${esc(account.provider_name)} · ${esc(account.label)}</option>`).join("")}`
    : `<option value="">Add a provider account first</option>`;
  const editable = state.user.role !== "viewer";
  $("#profileForm button[type=submit]").disabled = !state.accounts.length;
  $("#providerAccountRequired").hidden = Boolean(state.accounts.length);
  renderSavedModelCards(editable);
  renderLearnedProfiles();
  renderModelRouters();
}

function renderSavedModelCards(editable=state.user?.role!=="viewer") {
  const groups=new Map();
  const term=$("#savedCloudModelSearch").value.trim().toLowerCase();
  for(const profile of state.profiles){
    if(profile.query_controls?.router_component)continue;
    const key=profile.public_id.toLowerCase();
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(profile);
  }
  $("#profileList").innerHTML=[...groups.values()].filter(rows=>rows.some(row=>
    [row.public_id,row.display_name,row.provider_slug,row.provider_model].join(" ").toLowerCase().includes(term))).map(rows=>{
    const first=rows[0];
    const caps=[...new Set(rows.flatMap(row=>profileTextApis(row).length?profileTextApis(row):[row.capability]))];
    if(rows.some(row=>row.query_controls?.vision_input===true))caps.push("vision");
    const sources=[...new Set(rows.map(row=>row.provider_slug+" / "+row.provider_model))].join(" · ");
    const editActions=row=>'<button type="button" data-edit-profile="'+row.id+'">Edit '+esc(cloudCaps[row.capability] || row.capability)+
      '</button><button type="button" class="danger" data-delete-profile="'+row.id+'">Delete route</button>';
    const settings=rows.length===1 ? '<button type="button" data-edit-profile="'+first.id+'">Edit</button>'+
      '<button type="button" class="danger" data-delete-profile="'+first.id+'">Delete</button>'
      : '<details><summary>Route settings</summary>'+rows.map(editActions).join("")+'</details>';
    const keys=state.user?.role!=="viewer"?'<button type="button" data-model-keys="profile:'+first.id+'">API keys</button>':"";
    return '<div class="listrow"><div><b>'+esc(first.display_name || first.public_id)+'</b><small>'+esc(first.public_id)+'</small></div>'+
      '<div><small>'+esc(caps.map(cap=>cap==="vision"?"Vision":cloudCaps[cap] || cap).join(" · "))+
      '</small><small>'+esc(sources)+'</small></div><div class="actions"><button type="button" data-test-profile="'+first.id+
      '">Playground</button><button type="button" data-check-model="'+esc(first.public_id)+'">Check routes</button>'+
      (editable?settings:"")+keys+'</div></div>';
  }).join("") || '<div class="empty">No saved models match.</div>';
}
$("#savedCloudModelSearch").addEventListener("input",()=>renderSavedModelCards());

function fillProfileFromCatalog(item) {
  if (!item) return;
  const form = $("#profileForm");
  resetForm(form);
  const account = state.accounts.find((candidate) => candidate.provider_slug === item.provider);
  form.elements.provider_account_id.value = account ? String(account.id) : "";
  form.elements.public_id.value = item.id || `${item.provider}:${item.provider_model}`;
  form.elements.display_name.value = item.provider_model || item.id || "";
  form.elements.provider_model.value = item.provider_model || "";
  form.elements.capability.value = item.capability || "images.generate";
  form.elements.endpoint_path.value = "";
  form.elements.image_key.value = item.capability === "images.edit" ? (item.image_key || "images") : "";
  form.elements.query_controls.value = pretty(item.controls || {});
  form.elements.provider_params.value = pretty(item.provider_params || {});
  setTransportControls(form, item.controls || {});
  form.elements.enabled.checked = true;
  if (!account) {
    $(".formerror", form).textContent = `Add a ${item.provider} provider account before saving this route.`;
  }
  if (!$("#cloudProfileDialog").open) $("#cloudProfileDialog").showModal();
}

function keyPermissionsLabel(key) {
  const grants=[...(key.model_groups||[])];
  if(key.individual_count)grants.push(key.individual_count+" individual");
  return grants.length?grants.join(" · "):"No models assigned";
}
async function refreshKeySummary() {
  const owner=selectedOwnerId();
  const data=await api(scopedPath("/api/v15/router-keys"));
  if(owner===selectedOwnerId()){state.keys=data.items;renderKeys()}
}
function renderKeys() {
  prepareKeyCreator();
  window.Desk?.render();window.Desk?.test();
  $("#keyList").innerHTML = state.keys.map((key) => `<div class="listrow"><div><b>${esc(key.name)}</b><small>${esc(key.key_prefix)}…${esc(key.key_suffix)}</small></div><div><span class="badge ${key.active ? "ok" : "warn"}">${key.active ? "Active" : "Revoked/expired"}</span><small>${esc(key.inference_enabled ? "inference + read diagnostics" : (key.access_scope || "full"))} access · ${key.recoverable ? "encrypted recovery" : "legacy hash-only"}</small><small>${esc(keyPermissionsLabel(key))}</small></div><div><small>Last used ${formatDate(key.last_used_at)} · expires ${key.expires_at ? formatDate(key.expires_at) : "never"}</small>${key.active?`<button type="button" class="secondary" data-key-models="${key.id}">View models</button>`:""}<button type="button" class="secondary" data-key-usage="${key.id}">Usage and limits</button><button type="button" class="secondary" data-model-access="${key.id}">Model access</button>${key.active ? `<button class="secondary" type="button" data-revoke-router-key="${key.id}">Revoke</button>` : `<button class="secondary" type="button" data-remove-router-key="${key.id}">Remove</button>`}</div></div>`).join("") || `<div class="empty">No router key exists.</div>`;
  const ownAccount = selectedOwnerId() === Number(state.user?.id || 0);
  const picker = $("#keyPicker");
  const previous = picker.value;
  const active = state.keys.filter(key => key.active);
  picker.replaceChildren(...active.map(key => new Option(key.name + " · …" + key.key_suffix, String(key.id))));
  if (active.some(key => String(key.id) === previous)) picker.value = previous;
  $("#keyPickerLabel").hidden = !ownAccount;
  const activeKey = active.find(key => String(key.id) === picker.value);
  picker.onchange = () => { clearKeyOutput(); renderKeys(); };

  $("#revealKey").hidden = !ownAccount;
  $("#revealKey").disabled = !activeKey?.recoverable;
  $("#revealKey").textContent = activeKey?.recoverable ? "Show API key" : "Legacy key cannot be shown";
  $("#rotateKey").textContent = ownAccount ? "Replace API key" : "Replace selected account key";
}


let logPage = 1, logLoading = false;
function logCapability(item) {
 const cap=item&&(item.request_capture||item.input)||{},v=String(cap.capability||item.capability||item.endpoint||item.path||"").toLowerCase();
 if(v.includes("video"))return "video";
 if(v.includes("audio.speech")||v.includes("tts")||v.includes("/speech"))return "tts";
 if(v.includes("audio.trans")||v.includes("transcri")||v.includes("stt"))return "stt";
 if(v.includes("image")||v.includes("generation")||v.includes("edit"))return "images";
 if(v.includes("chat")||v.includes("completion")||v.includes("response")||v.includes("text"))return "text";
 return "other";
}
function logPageButtons(total,size=25){
 const pages=Math.max(1,Math.ceil(total/size));logPage=Math.min(Math.max(1,logPage),pages);
 const nums=new Set([1,pages]);for(let n=Math.max(1,logPage-2);n<=Math.min(pages,logPage+2);n++)nums.add(n);
 const sorted=[...nums].sort((a,b)=>a-b),parts=['<button type="button" class="secondary log-page-button" data-log-page="'+(logPage-1)+'" aria-label="Previous page" '+(logPage<=1?"disabled":"")+'>&lt;</button>'];let prev=0;
 for(const n of sorted){if(prev&&n-prev>1)parts.push('<span class="log-page-gap">…</span>');parts.push('<button type="button" class="secondary log-page-button '+(n===logPage?"active":"")+'" data-log-page="'+n+'" '+(n===logPage?'aria-current="page"':"")+'>'+n+'</button>');prev=n}
 parts.push('<button type="button" class="secondary log-page-button" data-log-page="'+(logPage+1)+'" aria-label="Next page" '+(logPage>=pages?"disabled":"")+'>&gt;</button>');
 $("#logPager").innerHTML='<div class="log-page-controls">'+parts.join("")+'</div><span class="log-page-summary">Page '+logPage+' of '+pages+' · '+(total?(logPage-1)*size+1:0)+'–'+Math.min(total,logPage*size)+' of '+total+'</span>';
 $$("#logPager [data-log-page]").forEach(b=>b.onclick=()=>{const n=Number(b.dataset.logPage);if(n<1||n>pages||n===logPage)return;logPage=n;loadLogs();$("#logToolbar").scrollIntoView({behavior:"smooth",block:"start"})});
}
function renderRequestLogRows(items) {
  return items.map(item => {
    const tone = item.status === "complete" ? "ok" : item.status === "failed" ? "fail" : "warn";
    return '<details class="log-entry" data-request-id="'+esc(item.request_id)+'"><summary><span class="badge '+tone+'">'+esc(item.status)+'</span><b>'
      +esc(item.model || "Request")+'</b><small>'+esc(item.provider || "Tank")+' · '+esc(item.endpoint)
      +'</small><time>'+esc(item.created_at_text || formatDate(item.created_at))+'</time></summary>'
      +'<div class="log-entry-body" aria-live="polite"></div></details>';
  }).join("") || '<div class="empty">No logs match this filter.</div>';
}
function renderExternalLogRows(items){return items.map((item,i)=>{
 const failed=item.status==="failed",ai=state.user?.role==="admin"?'<button type="button" class="secondary" data-log-ai-context="'+i+'">AI review</button>':"";
 return '<article class="listrow"><div><b>'+esc(item.created_at_text||formatDate(item.created_at||item.created||Date.now()/1000))+'</b><small>'+esc(item.id||item.request_id||item.source||"")+'</small></div><div><span class="badge '+(failed?"fail":"ok")+'">'+esc(item.severity||item.status)+'</span><small>'+esc(item.category||item.source||"Log event")+'</small></div><div class="log-message">'+esc(String(item.message||item.category||"").slice(0,5000))+'</div><div class="actions"><button type="button" data-log-index="'+i+'">Details / JSON</button>'+ai+'</div></article>';
 }).join("")||'<div class="empty">No logs match this filter.</div>'}
async function loadLogs(){
 if(!state.user||state.activePage!=="logs"||logLoading)return;logLoading=true;const list=$("#logList");
 try{
  const source=$("#logSource")?.value||"requests",admin=state.user.role==="admin";
  for(const opt of $$("#logSource option[data-admin-only]"))opt.disabled=!admin;
  if(!admin&&["application","inference-capture"].includes(source))$("#logSource").value="requests";
  const selected=$("#logSource").value||"requests";$("#logCapability").disabled=selected!=="requests";
  let records=[],external=selected!=="requests";
  if(selected==="requests"){
   const query=String($("#logSearch").value||"").trim();
   const data=await api(scopedPath("/api/v15/logs?status="+encodeURIComponent($("#logStatus").value)+"&sort="+encodeURIComponent($("#logSort").value)+"&limit=500&compact=true&search="+encodeURIComponent(query)));
   records=data.items||[];const cap=$("#logCapability").value;if(cap)records=records.filter(x=>logCapability(x)===cap);
  }else{
   let data={};
   if(selected==="agent" || selected==="api-capture")data=await api("/api/agent-control/logs?limit=200"+(selected==="api-capture"?"&category=api-capture":""));
   else if(selected==="application")data=await api("/api/agent-control/logs/system?source=application&lines=500");
   else data=await api("/api/agent-control/logs/system?source=inference-capture&lines=300");
   if(selected==="agent" || selected==="api-capture")records=(data.events||[]).map(e=>({kind:"external",id:e.id,created_at:e.created,created_at_text:formatDate(e.created),category:e.category,severity:e.severity,status:e.severity==="error"?"failed":"complete",message:pretty(e.data),detail:e}));
   else records=(data.records||data.lines||[]).map((r,i)=>{const msg=typeof r==="string"?r:pretty(r),stamp=typeof r==="object"&&(r.created_at||r.captured_at||r.timestamp)||0,match=typeof r==="string"?r.match(/^(\S+\s+\S+)/):null,fail=/\b(error|critical|exception|failed)\b/i.test(msg);return {kind:"external",id:String(i+1),created_at:stamp?Date.parse(stamp)/1000:0,created_at_text:stamp?String(stamp).replace("T"," ").replace("Z",""):match&&match[1]||"",category:selected==="application"?"Service / CLI":"Inference payload capture",source:selected,severity:fail?"error":"info",status:fail?"failed":"complete",message:msg,detail:r}});
   if(data.available===false)list.innerHTML='<div class="empty">'+esc(data.reason||"Log source unavailable.")+'</div>';
  }
  const q=String($("#logSearch").value||"").trim().toLowerCase();if(external&&q)records=records.filter(x=>JSON.stringify(x).toLowerCase().includes(q));
  if(external&&$("#logStatus").value)records=records.filter(x=>x.status===$("#logStatus").value);
  const pages=Math.max(1,Math.ceil(records.length/25));logPage=Math.min(Math.max(1,logPage),pages);const items=records.slice((logPage-1)*25,logPage*25);
  const sameRows = JSON.stringify(list._items || []) === JSON.stringify(items);
  if (!sameRows || list.dataset.source !== selected) {
    const openRows = new Map([...list.querySelectorAll(".log-entry[open]")].map(row => [row.dataset.requestId,row]));
    if (external) list.innerHTML=renderExternalLogRows(items);
    else {
      const next=document.createElement("template");
      next.innerHTML=renderRequestLogRows(items);
      for (const row of [...next.content.children]) {
        const old=openRows.get(row.dataset.requestId);
        if (!old) continue;
        old.querySelector("summary").innerHTML=row.querySelector("summary").innerHTML;
        row.replaceWith(old);
      }
      list.replaceChildren(next.content);
    }
    list._items=items;
    list.dataset.source=selected;
  }
  logPageButtons(records.length);
 }catch(e){list.innerHTML='<div class="empty">Could not load logs: '+esc(e.message)+'</div>'}finally{logLoading=false}
}
setInterval(()=>{if(state.activePage==="logs"&&!document.hidden&&($("#logSource")?.value||"requests")!=="requests"&&!logLoading)loadLogs()},5000);
function renderLiveProgress(payload) {
  window.TankTasks?.syncRemote(payload);
  const live=$("#liveRequestLines");
  if (live) {
    live.replaceChildren(...(payload.items || []).slice(0,12).map(item=>{
      const line=document.createElement("li");
      line.textContent=formatDate(item.updated_at)+" · "+item.status+" · "+item.provider+" / "+item.model+" · "+item.stage;
      return line;
    }));
  }
  if (state.activePage === "logs" && ($("#logSource")?.value||"requests")==="requests" && !renderLiveProgress.pending) {
    renderLiveProgress.pending = setTimeout(() => { renderLiveProgress.pending = null; loadLogs().catch(console.error); }, 700);
  }
}

function closeRequestStream() {
  if (state.requestStream) {
    state.requestStream.close();
    state.requestStream = null;
  }
}

function startRequestStream() {
  closeRequestStream();
  if (!state.user || !$("#logList")) return;
  const source = new EventSource(scopedPath("/api/v15/logs/stream?limit=100"));
  state.requestStream = source;
  source.onopen = () => {
    $("#requestStreamState").textContent = `Live · ${new Date().toLocaleTimeString()}`;
    $("#requestStreamState").className = "streamstate online";
  };
  source.addEventListener("progress", (event) => {
    try {
      renderLiveProgress(JSON.parse(event.data));
      $("#requestStreamState").textContent = `Live · ${new Date().toLocaleTimeString()}`;
      $("#requestStreamState").className = "streamstate online";
    } catch (error) {
      console.error("Live progress payload failed", error);
    }
  });
  source.addEventListener("error", (event) => {
    try {
      const payload = JSON.parse(event.data);
      $("#requestStreamState").textContent = payload.message || "Stream error; reconnecting";
    } catch (_) {
      $("#requestStreamState").textContent = "Reconnecting…";
    }
    $("#requestStreamState").className = "streamstate offline";
  });
  source.onerror = () => {
    $("#requestStreamState").textContent = "Reconnecting…";
    $("#requestStreamState").className = "streamstate offline";
  };
}

async function loadAdminData() {
  const outcome = encodeURIComponent(state.auditOutcome || "");
  const days = encodeURIComponent(state.auditDays || "7");
  const [users, agentSettings, audit, apiRequests, auditEvents] = await Promise.all([
    api("/api/v15/admin/users"),
    api("/api/agent-control/settings"),
    api(`/api/v15/admin/audit?kind=login&outcome=${outcome}&limit=250`),
    api(`/api/v15/admin/api-requests?outcome=${outcome}&days=${days}&limit=500`),
    api(`/api/v15/admin/audit?kind=events&outcome=${outcome}&limit=250`),
  ]);
  state.users = users.items || [];
  state.agentSettings = agentSettings || {};
  state.audit = audit.items || [];
  state.apiRequests = apiRequests.items || [];
  state.auditEvents = auditEvents.items || [];
  renderAdminScope();
  renderUsers();
  renderProviders();
  const assistance = $("#assistantOptionsForm");
  for (const key of ["auto_diagnose_failures", "capture_enabled", "capture_response"]) assistance.elements[key].checked = Boolean(state.agentSettings[key]);
  assistance.elements.capture_retention_days.value = state.agentSettings.capture_retention_days ?? 7;
  assistance.elements.capture_storage_mb.value = state.agentSettings.capture_storage_mb ?? 128;
  renderAudit(state.audit, state.apiRequests, state.auditEvents);
}

function renderAdminScope() {
  const select = $("#adminScope");
  if (!select || state.user?.role !== "admin") return;
  // An administrator always has one valid scope: their own account.  The
  // wider list is loaded separately and must never make this selector empty.
  const scopeUsers = state.users.length ? state.users : [state.user];
  const validIds = new Set(scopeUsers.map((item) => Number(item.id)));
  if (!validIds.has(selectedOwnerId())) state.scopeUserId = Number(state.user.id);
  select.innerHTML = scopeUsers.map((user) => `<option value="${user.id}">${esc(user.display_name || user.username)} · ${esc(user.role)} · ${esc(user.username)}</option>`).join("");
  select.value = String(selectedOwnerId());
}

$("#showDisabledUsers").addEventListener("change", renderUsers);
function renderUsers() {
  $("#userList").innerHTML = state.users.filter(user => user.active || $("#showDisabledUsers").checked).map((user) => `<div class="listrow"><div><b>${esc(user.display_name || user.username)}</b><small>${esc(user.username)}</small></div><div><span class="badge ${user.active ? "ok" : "warn"}">${esc(user.role)}</span>${user.stale_90d ? '<span class="badge fail">stale &gt;90d</span>' : ''}<small>${user.key_count} active key(s) · last activity ${formatDate(user.last_activity_at || user.last_login_at)}</small></div><div class="actions"><button type="button" data-owner-models="${user.id}">Models & keys</button><button type="button" data-toggle-user="${user.id}" data-active="${user.active ? "1" : "0"}">${user.active ? "Disable" : "Enable"}</button><button type="button" data-reset-password="${user.id}">Reset password</button></div></div>`).join("");
}

function renderProviders() {
  $("#providerList").innerHTML = state.providers.map((provider) => `<div class="listrow"><div><b>${esc(provider.display_name)}</b><small>${esc(provider.slug)}</small></div><div><span class="badge ${provider.enabled ? "ok" : "warn"}">${esc(provider.driver)}</span><small>${esc(provider.capabilities.join(", "))}</small></div><div class="actions"><button type="button" data-edit-provider="${provider.id}">Edit</button></div></div>`).join("");
}

function renderModules() {
  $("#moduleList").innerHTML = state.modules.map((item) => `<div class="listrow"><div><b>${esc(item.path)}</b><small>${esc(item.area)} · ${item.size} bytes</small></div><div><small>${formatDate(item.updated_at)}</small></div><div class="actions"><button type="button" data-open-module="${esc(item.area)}" data-path="${esc(item.path)}">Open</button></div></div>`).join("") || `<div class="empty">No custom modules yet.</div>`;
}

function auditBadge(outcome) {
  return outcome === "failed" ? "fail" : outcome === "success" ? "ok" : "warn";
}

function renderAudit(items, apiItems, eventItems) {
  const loginItems = items || [];
  $("#auditLoginList").innerHTML = loginItems.map((item, index) => {
    const outcome = String(item.action || "").includes("failed") ? "failed" : "success";
    return `<div class="listrow"><div><b>${formatDate(item.created_at)}</b><small>${esc(item.username || item.detail?.username || "system")}</small></div><div><span class="badge ${auditBadge(outcome)}">${esc(outcome)}</span><small>${esc(item.action)}</small></div><div><small>${esc(item.detail?.user_agent || "")}</small></div><div><small>${esc(item.client_ip || "")}</small></div><div class="actions"><button type="button" data-audit-index="${index}">Details</button></div></div>`;
  }).join("") || `<div class="empty">No login events match this filter.</div>`;
  $("#auditLoginList")._items = loginItems;

  const requestItems = apiItems || [];
  $("#auditApiList").innerHTML = requestItems.map((item, index) => `<div class="listrow"><div><b>${formatDate(item.created_at)}</b><small>${esc(item.request_id || "no request id")}</small></div><div><span class="badge ${auditBadge(item.outcome)}">${esc(item.outcome)} · ${esc(item.status_code)}</span><small>${esc(item.method)} ${esc(item.path)}</small></div><div><b>${esc(item.provider || "")}</b><small>${esc(item.model || "")}</small></div><div><small>${esc(item.username || "anonymous")} · ${esc(item.client_ip || "")} · ${esc(item.elapsed_ms)} ms</small></div><div class="actions"><button type="button" data-api-audit-index="${index}">Details</button></div></div>`).join("") || `<div class="empty">No API requests match this filter.</div>`;
  $("#auditApiList")._items = requestItems;

  const otherItems = eventItems || [];
  $("#auditEventsList").innerHTML = otherItems.map((item, index) => `<div class="listrow"><div><b>${formatDate(item.created_at)}</b><small>${esc(item.username || "system")}</small></div><div><span class="badge">${esc(item.action)}</span><small>${esc(item.object_type)} ${esc(item.object_id)}</small></div><div><small>${esc(pretty(item.detail))}</small></div><div><small>${esc(item.client_ip || "")}</small></div><div class="actions"><button type="button" data-event-audit-index="${index}">Details</button></div></div>`).join("") || `<div class="empty">No other audit events match this filter.</div>`;
  $("#auditEventsList")._items = otherItems;
  $("#auditLoginList").hidden = state.auditTab !== "login";
  $("#auditApiList").hidden = state.auditTab !== "api";
  $("#auditEventsList").hidden = state.auditTab !== "events";
  $$("[data-audit-tab]").forEach((button) => button.classList.toggle("active", button.dataset.auditTab === state.auditTab));
}

function formJson(form, field) {
  try {
    const value = JSON.parse(form.elements[field].value || "{}");
    return value;
  } catch (error) {
    throw new Error(`${field.replaceAll("_", " ")} is invalid JSON: ${error.message}`);
  }
}

function resetForm(form) {
  form.reset();
  if (form.elements.id) form.elements.id.value = "";
  if (form.id === "accountForm") { form.elements.config.value = "{}"; if (form.elements.base_url) form.elements.base_url.value = ""; }
  if (form.id === "modelRouterForm") { form.elements.route_instruction.value = ""; renderModelRouters(); window.TankRoutingRules.reset(); }
  if (form.id === "profileForm") {
    form.elements.query_controls.value = "{}";
    form.elements.provider_params.value = "{}";
    setTransportControls(form, {});
  }
  if (form.id === "providerForm") {
    form.elements.capabilities.value = "[]";
    form.elements.config_schema.value = "{}";
  }
  if (form.id === "playgroundForm") {
    form.elements.capability.value = "images.generate";
    form.elements.profile_id.value = "";
    form.elements.provider_model.value = "";
    form.elements.endpoint_path.value = "images/generations";
    form.elements.attachment_key.value = "images";
    form.elements.query_controls.value = "{}";
    form.elements.provider_params.value = "{}";
    form.elements.payload.value = pretty({prompt: "Describe the request", response_format: "b64_json"});
    state.playgroundProfileId="";delete form.dataset.loadedSelection;
    $("#playgroundReview").replaceChildren();renderPlayground();
    $("#playgroundResult").textContent = "Choose a saved profile or draft a provider route.";
  }
  $(".formerror", form).textContent = "";
}

function showDetail(title, value) {
  $("#detailSections").replaceChildren(); $("#detailBody").hidden = false;
  $("#detailActions").replaceChildren(); $("#detailActions").hidden = true;
  $("#copyDetail").hidden = false;
  $("#copyDetail").textContent = "Copy full JSON";
  $("#detailTitle").textContent = title;
  $("#detailImages").hidden = true;
  $("#detailImages").innerHTML = "";
  $("#detailBody").textContent = typeof value === "string" ? value : pretty(value);
  if (!$("#detailDialog").open) $("#detailDialog").showModal();
}


const LOG_STAGE_LABELS = {
  audio_request_received:"Request received", queued_audio_worker:"Waiting for audio worker",
  transcribing_voice_reference:"Transcribing voice reference", loading_voice:"Loading voice",
  recognizing_speech:"Recognizing speech", synthesizing_speech:"Synthesizing speech",
  encoding_audio:"Encoding audio", audio_provider_completed:"Audio is ready",
  response_sent:"Response sent", client_transport_interrupted:"Connection interrupted",
};

function stageLabel(stage) {
  return LOG_STAGE_LABELS[stage] || String(stage || "").replaceAll("_"," ");
}

function logMediaButton(file, index, count) {
  const wrapper = document.createElement("div");
  wrapper.className = "log-media-control";
  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "secondary";
  trigger.textContent = count>1 ? "Media "+(index+1) : "Media";
  trigger.setAttribute("aria-expanded", "false");
  const preview = document.createElement("div");
  preview.className = "log-media-flyout";
  preview.hidden = true;
  const url = scopedPath(file.url);
  const isImage = /\.(?:png|jpe?g|webp|avif|gif|bmp)$/i.test(file.name);
  let asset, hideTimer;
  function openPreview() {
    clearTimeout(hideTimer);
    if (!asset) {
      asset = isImage ? document.createElement("img") : TankMedia.element(url);
      if (isImage) {
        asset.alt = file.name;
        asset.src = url+(url.includes("?") ? "&" : "?")+"thumbnail=512";
      } else {
        asset.preload = "none";
      }
      preview.prepend(asset);
    }
    preview.hidden = false;
    trigger.setAttribute("aria-expanded","true");
  }
  function hidePreview() {
    preview.hidden = true;
    trigger.setAttribute("aria-expanded","false");
    if (asset?.pause) asset.pause();
  }
  trigger.addEventListener("pointerenter",event => { if (event.pointerType==="mouse") openPreview(); });
  wrapper.addEventListener("pointerenter",() => clearTimeout(hideTimer));
  wrapper.addEventListener("pointerleave",event => {
    if (event.pointerType==="mouse") hideTimer=setTimeout(hidePreview,180);
  });
  wrapper.addEventListener("focusout",event => { if (!wrapper.contains(event.relatedTarget)) hidePreview(); });
  wrapper.addEventListener("keydown",event => { if (event.key==="Escape") {hidePreview();trigger.focus();} });
  trigger.onclick = event => {
    if (event.pointerType !== "mouse" && preview.hidden) openPreview();
    else TankMedia.open(url);
  };
  const actions = document.createElement("div");
  actions.className = "formactions";
  const full = document.createElement("button");
  full.type = "button";
  full.textContent = "Open full size";
  full.onclick = () => TankMedia.open(url);
  const download = document.createElement("a");
  download.className = "log-action-link";
  download.href = url;
  download.download = file.name || "";
  download.textContent = "Download";
  actions.append(full,download);
  preview.append(actions);
  wrapper.append(trigger,preview);
  return wrapper;
}

async function showLogDetail(item, container) {
  if (container.dataset.loaded === "true") return;
  container.textContent = "Loading request summary…";
  const id = item.request_id;
  const path = "/api/v15/logs/"+encodeURIComponent(id);
  try {
    const trace = await api(scopedPath("/api/v15/log-summary/"+encodeURIComponent(id)));
    if (!container.isConnected) return;
    container.dataset.loaded = "true";
    container.replaceChildren();
    const headline = document.createElement("div");
    headline.className = "log-expanded-heading";
    const title = document.createElement("h3");
    title.textContent = trace.model || item.model || "Request";
    const meta = document.createElement("small");
    meta.textContent = [trace.provider,trace.endpoint,formatDate(trace.created_at)].filter(Boolean).join(" · ");
    headline.append(title,meta);
    const actions = document.createElement("div");
    actions.className = "log-expanded-actions";
    const response = document.createElement("div");
    response.className = "log-expanded-result";
    const summary = document.createElement("dl");
    summary.className = "log-expanded-summary";
    const facts = [["Outcome",trace.status],["Stage",stageLabel(trace.stage)],["HTTP",trace.delivery?.http_status],
      ["Requested size",trace.target?.size],["Request ID",id]];
    for (const [label,value] of facts.filter(([,value]) => value !== undefined && value !== null && value !== "")) {
      const group=document.createElement("div"), term=document.createElement("dt"), valueNode=document.createElement("dd");
      term.textContent=label;valueNode.textContent=value;
      if (label==="Request ID") valueNode.className="log-request-id";
      group.append(term,valueNode); summary.append(group);
    }
    if (trace.error_text) {
      const error=document.createElement("p");
      error.className="log-expanded-error";
      error.textContent=trace.error_text;
      response.append(error);
    }
    function action(label,fn) {
      const button=document.createElement("button");
      button.type="button";
      button.className="secondary";
      button.textContent=label;
      button.onclick=async () => {
        button.disabled=true;
        try {await fn(button);} catch(error) {toast(error.message,true);}
        finally {button.disabled=false;button.textContent=label;}
      };
      actions.append(button);
    }
    for (const [index,file] of (trace.media || []).entries()) actions.append(logMediaButton(file,index,trace.media.length));
    if(trace.endpoint==="audio.speech" && String(trace.provider || "").startsWith("local-") && trace.status==="complete") {
      action("Play speech preview",async()=>{
        const result=await fetch("/api/local-audio/speech/requests/"+encodeURIComponent(id));
        if(!result.ok)throw Error("This preview is unavailable or expired.");
        const player=document.createElement("audio");
        const url=URL.createObjectURL(await result.blob());
        player.controls=true;player.src=url;
        player.addEventListener("loadeddata",()=>URL.revokeObjectURL(url),{once:true});
        response.querySelector("audio[data-log-preview]")?.remove();
        player.dataset.logPreview="";response.prepend(player);
        await player.play().catch(()=>{});
      });
    }
    let fullTrace;
    const payload = () => fullTrace || (fullTrace=api(scopedPath(path)).catch(error=>{fullTrace=null;throw error;}));
    action("Payloads",async () => {
      let existing=response.querySelector(".log-expanded-payloads");
      if (existing) { existing.remove(); return; }
      const detail=await payload();
      existing=document.createElement("div");
      existing.className="log-expanded-payloads";
      for (const [label,value] of [["Client request",detail.request_capture || detail.input],
        ["Provider submissions",detail.provider_attempts],["Provider response",detail.provider_result],
        ["Client response",detail.return],["HTTP delivery",detail.delivery]]) {
        if (value !== undefined && value !== null) existing.append(TankMedia.section(label,value));
      }
      response.append(existing);
    });
    action("Export log",async button=>downloadFullLogTrace(item,button,await payload()));
    action("AI review",async button=>{
      button.textContent="Reviewing…";
      const task=window.TankTasks?.begin("AI reviewing request",{page:"logs",requestId:id});
      task?.progress("Checking the trace and available media");
      const output=document.createElement("section");
      output.className="log-inline-review";
      output.setAttribute("role","status");
      output.textContent="Reviewing this request…";
      response.querySelector(".log-inline-review")?.remove();
      response.prepend(output);
      try {
        const result=await api(scopedPath(path+"/diagnose"),{method:"POST",body:scopedBody({include_media:true}), taskLabel:false});
        const heading=document.createElement("h4"), answer=document.createElement("p");
        heading.textContent="AI review";
        answer.textContent=result.answer || "The configured model returned no explanation.";
        output.replaceChildren(heading,answer);
        task?.complete("Review ready in this log entry");
      } catch(error) {
        output.textContent=error.message;task?.fail(error.message);
      }
    });
    if (state.user?.role==="admin") action("Fix it",()=>window.TankRepair.fromLog(id));
    container.append(headline,summary,actions,response);
  } catch(error) {
    container.textContent="Could not load this request. "+error.message;
  }
}

function clearKeyOutput() {
  $("#keyReveal").hidden = true;
  $("#keyReveal code").textContent = "";
}

function showKeyOutput(value, label = "API key") {
  $("#keyRevealLabel").textContent = label;
  $("#keyReveal code").textContent = value;
  $("#keyReveal").hidden = false;
}

function openKeyDialog(action) {
  state.keyAction = action;
  state.revealKeyId = Number($("#keyPicker").value);
  const replacing = action === "replace";
  const ownAccount = selectedOwnerId() === Number(state.user?.id || 0);
  $("#keyDialogTitle").textContent = replacing ? "Replace API key" : "Show API key";
  $("#keyDialogMessage").textContent = replacing
    ? `${ownAccount ? "Your" : "The selected account's"} current API key will stop working immediately after replacement.`
    : "Enter your account password to display the active API key.";
  $("#keyActionSubmit").textContent = replacing ? "Replace key" : "Show key";
  const form = $("#keyAccessForm");
  form.reset();
  $(".formerror", form).textContent = "";
  const dialog = $("#keyDialog");
  if (!dialog.open) dialog.showModal();
  setTimeout(() => form.elements.reauth_password.focus(), 0);
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.authRequired && !state.user) { openAuthDialog(); return; }
  try {
    if(button.dataset.ownerModels){
      switchPage("models");$("#adminScope").value=button.dataset.ownerModels;
      $("#adminScope").dispatchEvent(new Event("change"));return;
    }
    if (button.hasAttribute("data-route-checks")) await openRouteChecks();
    if (button.dataset.checkModel) await openRouteChecks(button.dataset.checkModel);
    if (button.hasAttribute("data-open-composition")) {
      if(state.user.role==="viewer")return;
      window.TankCombined.open(button.closest("#decisionsStudio") ?
        {source:{decisions:{profile_id:"local:decisions:rules"}}}:undefined);
    }
    if (button.dataset.composeRouter) window.TankCombined.open({id:button.dataset.composeRouter});
    if (button.dataset.routingHelp) {
      if(state.user?.role!=="admin"){
        const guide={"1 · Connect":"Save a provider connection or use a local engine.",
          "2 · Build":"Choose Create model and give it one public ID. Add Chat for messages, Vision for attached images or separate Generate and Edit operations. Add routes in priority order.",
          "3 · Grant":"Save and link an active inference key for this account. A read-only key needs inference permission.",
          "4 · Test":"Click Test next to a key, select the operation and review inputs before running. Inference may incur provider charges.",
          "Router AI":"For a live diagnosis ask your administrator to use Router AI with this topic: "+button.dataset.routingHelp};
        showDetail("Setup guide",Object.entries(guide).map(([title,value])=>title+"\n"+value).join("\n\n"));
        $("#copyDetail").hidden=true;return;
      }
      $("#askInternalAI").click();
      $("#assistantForm [name=message]").value="Help with "+button.dataset.routingHelp+".";
    }
    if (button.hasAttribute("data-add-upstream-model")) {
      if (!state.user) {openAuthDialog();return;}
      if(!state.accounts.length)await loadPrivateData(false);
      const accounts=state.accounts.filter(account=>account.enabled);
      if (!accounts.length) {
        switchPage("cloud");$("#page-cloud [data-panel=accounts]").click();
        toast("Save a provider connection to discover its models.");
      } else {
        openCloudCatalog(String(accounts[0].id));
      }
    }
    if (button.dataset.copy) copyText($(`#${CSS.escape(button.dataset.copy)}`).textContent);
    if (button.dataset.guide) renderGuide(button.dataset.guide);
    if (button.dataset.endpointDetail) {
      const [group,index] = button.dataset.endpointDetail.split(":");
      openEndpointDetail(guides[group][Number(index)]);
    }
    if (button.dataset.page) {
      const modelSection = button.dataset.modelSection;
      if(button.dataset.page==="playground" && !button.dataset.studio && !button.closest("#primaryTabs"))TankStudio.openStudio("models");
      switchPage(button.dataset.page, !modelSection);
      if (modelSection) requestAnimationFrame(() => document.getElementById(modelSection)?.scrollIntoView({behavior: "smooth", block: "start"}));
      closeSidebarAfterNavigation();
    }
    if (button.dataset.auditTab) {
      state.auditTab = button.dataset.auditTab;
      renderAudit(state.audit, state.apiRequests, state.auditEvents);
    }
    if (button.dataset.testProfile) {
      state.playgroundProfileId = button.dataset.testProfile;
      button.closest("dialog")?.close();
      TankStudio.openStudio("models");
      renderPlayground();
    }
    if (button.dataset.openWorkPanel) {
      closeSidebarAfterNavigation();
      const name = button.dataset.openWorkPanel;
      const page = ["accounts","discover","profiles","router-models","learned","llm"].includes(name) ? "cloud" : "workspace";
      switchPage(page);
      const scope = $("#page-" + page);
      if(page==="workspace")TankStudio.workspace(name);
      if(name==="llm")loadHelperDiscovery();
      if(name==="tools")loadNamedTools().catch(error=>toast(error.message,true));
      $$("[data-panel]",scope).forEach(item => item.classList.toggle("active",item.dataset.panel === name));
      $$("[data-work-panel]",scope).forEach(panel => panel.classList.toggle("active",panel.dataset.workPanel === name));
    }
    if (button.dataset.focusPair || button.hasAttribute("data-open-pair")) $("#pairedMediaDialog").showModal();
    if (button.hasAttribute("data-close-pair")) $("#pairedMediaDialog").close();
    if (button.hasAttribute("data-open-image-settings")) {
      if(state.user?.role==="admin") {
        const modal=document.createElement("dialog");
        modal.className="formdialog composition-dialog";
        const panel=$("#imagePresetsForm"),holder=document.createComment("Image editor");
        panel.before(holder);
        const back=document.createElement("button");back.textContent="Back to model";
        back.onclick=()=>modal.close();
        modal.append(back,panel);document.body.append(modal);
        modal.onclose=()=>{holder.replaceWith(panel);modal.remove()};
        modal.showModal();TankImageSettings.loadPresets();
      }
    }
    if (button.hasAttribute("data-open-internal-llm")) {
      button.closest("dialog")?.close();
      switchPage("cloud");
      $("#page-cloud [data-panel=llm]").click();
    }
    if (button.hasAttribute("data-new-router-model") && state.user?.role !== "viewer") {
      resetForm($("#modelRouterForm"));
      $("#routerModelDialog").showModal();
    }
    if (button.hasAttribute("data-close-router-model")) $("#routerModelDialog").close();
    if (button.dataset.panel === "tools") loadNamedTools().catch(error => toast(error.message,true));
    if (button.dataset.panel === "llm") loadHelperDiscovery();
    if (button.dataset.panel) {
      const page = button.closest(".consolepage");
      if(page.id==="page-workspace")TankStudio.workspace(button.dataset.panel);
      $$('[data-panel]', page).forEach((item) => item.classList.toggle("active", item === button));
      $$('[data-work-panel]', page).forEach((panel) => panel.classList.toggle("active", panel.dataset.workPanel === button.dataset.panel));
    }
    if (button.dataset.reset) resetForm($(`#${button.dataset.reset}`));
    if (button.dataset.useCatalogRoute) {
      switchPage("cloud");$("#page-cloud [data-panel=profiles]").click();
      fillProfileFromCatalog(catalogItem(button.dataset.useCatalogRoute));
    }
    if (button.dataset.copyCatalogUri) copyText(directRouteUri(catalogItem(button.dataset.copyCatalogUri)));
    if (button.dataset.detailCatalogRoute) showDetail("Learned route", catalogItem(button.dataset.detailCatalogRoute));
    if (button.dataset.removeQueryParam) {
      delete state.queryBuilderParams[decodeURIComponent(button.dataset.removeQueryParam)];
      renderQueryBuilder();
    }
    if (button.dataset.editAccount) {
      const item = state.accounts.find((value) => value.id === Number(button.dataset.editAccount));
      const form = $("#accountForm");
      form.elements.id.value = item.id; form.elements.provider_id.value = item.provider_id;
      form.elements.label.value = item.label; form.elements.secret.value = "";
      form.elements.base_url.value = item.config?.base_url || "";
      form.elements.config.value = pretty(item.config); form.elements.enabled.checked = item.enabled;
    }
    if (button.dataset.deleteAccount) {
      if (confirm("Delete this provider account and all model profiles that use it?")) {
        await api(scopedPath(`/api/v15/provider-accounts/${button.dataset.deleteAccount}`), {method: "DELETE"});
        await loadPrivateData();await loadModelCatalog();scheduleCloudDiscovery();toast("Provider account deleted");
      }
    }
    if(button.dataset.keyModels){
      $("#deskSearch").value="";$("#deskType").value="";$("#deskKey").value=button.dataset.keyModels;
      switchPage("models");Desk.render();
    }
    if (button.dataset.modelAccess) await showModelAccess(Number(button.dataset.modelAccess));
    if (button.dataset.modelKeys) {
      const [kind,id] = button.dataset.modelKeys.split(":");
      const items = kind === "router" ? state.modelRouters : state.profiles;
      const model=Desk.models().find(m=>m.id===items.find(item=>item.id===Number(id))?.public_id);
      if(model)Desk.links(model);
    }
    if (button.dataset.shareRouter) {
      const id = Number(button.dataset.shareRouter);
      const shared = (await api("/api/v15/admin/global-models")).items.some(item => item.router_id === id);
      const change = confirm(shared ? "Remove this model from other accounts’ global catalogs?" : "Share this router alias across accounts? Requests will use this route’s saved upstream credentials.");
      if (change) {
        await api("/api/v15/admin/global-models",{method:"PUT",body:scopedBody({router_id:id,enabled:!shared})});
        toast(shared ? "Model is private." : "Model is shared globally.");
      }
    }
    if (button.dataset.editRouterTree) {
      const item = state.modelRouters.find((value) => value.id === Number(button.dataset.editRouterTree));
      if (item) {
        const form = $("#modelRouterForm");
        if (!$("#routerModelDialog").open) $("#routerModelDialog").showModal();
        form.elements.id.value = item.id;
        form.elements.public_id.value = item.public_id || "";
        form.elements.display_name.value = item.display_name || "";
        form.elements.ai_routing_enabled.checked = Boolean(item.ai_routing_enabled);
        form.elements.ai_intercept_mode.value = item.ai_intercept_mode || "none";
        form.elements.rate_limit_count.value = item.rate_limit_count || 0;
        form.elements.rate_limit_window_seconds.value = item.rate_limit_window_seconds || 300;
        form.elements.cloud_exposed.checked = Boolean(item.cloud_exposed);
        form.elements.route_instruction.value = item.route_instruction || "";
        renderModelRouters();
        form.scrollIntoView({behavior: "smooth", block: "start"});
      }
    }
    if (button.dataset.deleteRouterTree && confirm("Delete this named router model? Saved provider profiles remain unchanged.")) {
      await api(scopedPath("/api/v15/model-routers/" + button.dataset.deleteRouterTree), {method: "DELETE"});
      await loadPrivateData(false); toast("Router model deleted");
    }
    if (button.hasAttribute("data-close-cloud-profile")) $("#cloudProfileDialog").close();
    if (button.hasAttribute("data-new-cloud-profile") && state.user?.role !== "viewer") {
      resetForm($("#profileForm"));
      $("#cloudProfileDialog").showModal();
    }
    if (button.dataset.editProfile) {
      if (!$("#cloudProfileDialog").open) $("#cloudProfileDialog").showModal();
      const item = state.profiles.find((value) => value.id === Number(button.dataset.editProfile));
      const form = $("#profileForm");
      for (const key of ["id", "provider_account_id", "public_id", "display_name", "provider_model", "capability", "endpoint_path", "image_key"]) form.elements[key].value = item[key] ?? "";
      const controls = {...(item.query_controls || {})};
      form.elements.vision_model_id.value = String(controls.vision_model_id || "");
      form.elements.text_cache_seconds.value = String(controls.text_cache_seconds || 0);
      form.elements.context_compact_messages.value = String(controls.context_compact_messages || 0);
      delete controls.vision_model_id; delete controls.text_cache_seconds; delete controls.context_compact_messages;
      form.elements.query_controls.value = pretty(controls);
      form.elements.provider_params.value = pretty(item.provider_params);
      setTransportControls(form, item.query_controls || {});
      form.elements.enabled.checked = item.enabled;
      form.elements.ai_intercept_mode.value = item.ai_intercept_mode || "none";
      form.elements.stream_policy.value = item.stream_policy || "client";
      form.elements.rate_limit_count.value = item.rate_limit_count || 0;
      form.elements.rate_limit_window_seconds.value = item.rate_limit_window_seconds || 300;
      form.elements.media_guard_enabled.checked = item.media_guard_enabled !== 0;
      form.elements.cloud_exposed.checked = Boolean(item.cloud_exposed);
      form.elements.imb_enabled.checked = item.imb_enabled !== false && item.imb_enabled !== 0;
    }
    if (button.dataset.detailProfile) showDetail("Model profile", state.profiles.find((value) => value.id === Number(button.dataset.detailProfile)));
    if (button.dataset.deleteProfile) {
      if (confirm("Delete this model profile?")) {
        await api(scopedPath(`/api/v15/model-profiles/${button.dataset.deleteProfile}`), {method: "DELETE"});
        await loadPrivateData(); toast("Model profile deleted");
      }
    }
    if (button.dataset.logIndex !== undefined) { const item=$("#logList")._items[Number(button.dataset.logIndex)]; if(item?.kind==="external") showDetail((item.category||"Log")+" · "+(item.created_at_text||""),item.detail||item);  }
    if (button.dataset.logDiagnose) {
      const requestId = button.dataset.logDiagnose;
      button.disabled = true; button.textContent = "Analyzing…";
      try {
        const result = await api(`/api/v15/logs/${encodeURIComponent(requestId)}/diagnose`, {method: "POST"});
        showDetail(`AI analysis · ${requestId}`, result.answer || "The internal AI returned no explanation.");
      } catch (error) { toast(`AI analysis failed: ${error.message}`, true); }
      finally { button.disabled = false; button.textContent = "AI analyze"; }
    }
    if (button.dataset.auditIndex) showDetail("Login audit event", $("#auditLoginList")._items[Number(button.dataset.auditIndex)]);
    if (button.dataset.apiAuditIndex) showDetail("API request", $("#auditApiList")._items[Number(button.dataset.apiAuditIndex)]);
    if (button.dataset.eventAuditIndex) showDetail("Audit event", $("#auditEventsList")._items[Number(button.dataset.eventAuditIndex)]);
    if (button.dataset.toggleUser) {
      await api(`/api/v15/admin/users/${button.dataset.toggleUser}`, {method: "PUT", body: {active: button.dataset.active !== "1"}});
      await loadAdminData(); toast("User updated");
    }
    if (button.dataset.resetPassword) {
      const password = prompt("Enter a new password with at least 8 characters:");
      if (password) {
        await api(`/api/v15/admin/users/${button.dataset.resetPassword}/password`, {method: "POST", body: {password}});
        toast("Password reset");
      }
    }
    if (button.dataset.editProvider) {
      const item = state.providers.find((value) => value.id === Number(button.dataset.editProvider));
      const form = $("#providerForm");
      for (const key of ["id", "slug", "display_name", "driver", "base_url", "module_path"]) form.elements[key].value = item[key] ?? "";
      form.elements.capabilities.value = pretty(item.capabilities);
      form.elements.config_schema.value = pretty(item.config_schema);
      form.elements.enabled.checked = item.enabled;
    }
    if (button.dataset.openModule) {
      const data = await api(`/api/v15/admin/modules/file?area=${encodeURIComponent(button.dataset.openModule)}&path=${encodeURIComponent(button.dataset.path)}`);
      const form = $("#moduleForm"); form.elements.area.value = data.area; form.elements.path.value = data.path; form.elements.content.value = data.content;
    }
  } catch (error) {
    toast(error.message, true);
  } finally {
    if (button.dataset.serviceAction) button.disabled = false;
  }
});

$("#loginForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  try {
    const data = await api("/api/v15/auth/login", {method: "POST", body: {username: form.elements.username.value, password: form.elements.password.value}});
    setSignedIn(data.user, data.csrf_token);
    form.reset();
    $("#authDialog").close();
    switchPage("models", false);
    await loadPrivateData();
    toast("Signed in");
  } catch (exc) { error.textContent = exc.message; }
});

$("#setupForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  try {
    const body = Object.fromEntries(new FormData(form));
    const data = await api("/api/v15/setup", {method: "POST", body});
    $("#authDialog").close();
    showDetail("Initial router key", {username: data.user.username, router_key: data.router_key, note: "This key is shown once."});
    await loadStatus(); form.reset(); toast("Administrator created. Sign in to continue.");
  } catch (exc) { error.textContent = exc.message; }
});

$("#accountForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  try {
    const config = formJson(form, "config");
    if (form.elements.base_url.value.trim()) config.base_url = form.elements.base_url.value.trim(); else delete config.base_url;
    const body = {id: form.elements.id.value || undefined, provider_id: Number(form.elements.provider_id.value), label: form.elements.label.value, config, enabled: form.elements.enabled.checked};
    if (form.elements.secret.value) body.secret = form.elements.secret.value;
    const saved=await api("/api/v15/provider-accounts", {method: "POST", body: scopedBody(body)}); resetForm(form); await loadPrivateData(false);
    if(saved.enabled){$("#page-cloud [data-panel=discover]").click();fillConnectionPicker($("#cloudModelConnection"),state.accounts.filter(a=>a.enabled));$("#cloudModelConnection").value=saved.id;scheduleCloudDiscovery(true);}
    toast("Provider account saved");
  } catch (exc) { error.textContent = exc.message; }
});

$("#modelRouterForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget, error = $(".formerror", form);
  error.textContent = "";
  try {
    const bindings = {};
    $$("[data-router-cap]:checked", form).forEach((input) => {
      const values = bindings[input.dataset.routerCap] || [];
      const routeId = input.value.startsWith("local:") ? input.value : Number(input.value);
      if ((typeof routeId === "string" || Number.isFinite(routeId)) && !values.includes(routeId)) values.push(routeId);
      bindings[input.dataset.routerCap] = values;
    });
    const body = {
      id: form.elements.id.value || undefined,
      public_id: form.elements.public_id.value.trim(),
      display_name: form.elements.display_name.value.trim(),
      ai_routing_enabled: form.elements.ai_routing_enabled.checked,
      ai_intercept_mode: form.elements.ai_intercept_mode.value,
      rate_limit_count: Number(form.elements.rate_limit_count.value || 0),
      rate_limit_window_seconds: Number(form.elements.rate_limit_window_seconds.value || 300),
      cloud_exposed: form.elements.cloud_exposed.checked,
      route_instruction: form.elements.route_instruction.value,
      policy:window.TankRoutingRules.read(),
      bindings,
    };
    const saved=await api("/api/v15/model-routers", {method:"POST",body:scopedBody(body),taskLabel:"Save combined model"});
    const check=await api(scopedPath("/api/v15/model-checks?public_id="+encodeURIComponent(saved.public_id)));
    const issues=(check.items || []).filter(item=>item.status!=="configured");
    resetForm(form);
    $("#routerModelDialog").close();
    await loadPrivateData(false);
    await loadModelCatalog();
    const model=Desk.models().find(m=>m.id===saved.public_id);
    if(model?.ref&&!issues.length)Desk.links(model);
    toast(issues.length ? "Saved with "+issues.length+" route check issue(s)." : "Saved and checked model bindings",Boolean(issues.length));
  } catch (exc) { error.textContent = exc.message; }
});

$("#profileForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  try {
    if (!Number(form.elements.provider_account_id.value)) throw new Error("Add and select a provider account before saving this model profile.");
    const queryControls = transportControlsFromForm(form, formJson(form, "query_controls"));
    if(TEXT_APIS.includes(form.elements.capability.value)){
      queryControls.native_text_apis=[...new Set([form.elements.capability.value,
        ...TEXT_APIS.filter(cap=>form.elements["native_"+cap].checked)])];
      if(form.elements.vision_input.value)queryControls.vision_input=form.elements.vision_input.value==="true";
      else delete queryControls.vision_input;
    }else{
      delete queryControls.native_text_apis;delete queryControls.vision_input;
    }
    const preservedExif = {...queryControls.output_exif};
    for (const key of EXIF_INPUTS) delete preservedExif[key];
    const exif = {...preservedExif,...exifFromForm(form)};
    if (Object.keys(exif).length) queryControls.output_exif = exif;
    else delete queryControls.output_exif;
    const visionModel = form.elements.vision_model_id.value.trim();
    const cacheSeconds = Number(form.elements.text_cache_seconds.value || 0);
    const compactMessages = Number(form.elements.context_compact_messages.value || 0);
    if (visionModel) queryControls.vision_model_id = visionModel; else delete queryControls.vision_model_id;
    if (cacheSeconds > 0) queryControls.text_cache_seconds = cacheSeconds; else delete queryControls.text_cache_seconds;
    if (compactMessages > 0) queryControls.context_compact_messages = compactMessages; else delete queryControls.context_compact_messages;
    const body = {id: form.elements.id.value || undefined, provider_account_id: Number(form.elements.provider_account_id.value), public_id: form.elements.public_id.value, display_name: form.elements.display_name.value, provider_model: form.elements.provider_model.value, capability: form.elements.capability.value, endpoint_path: form.elements.endpoint_path.value, image_key: form.elements.image_key.value, media_guard_enabled:form.elements.media_guard_enabled.checked, query_controls: queryControls, provider_params: formJson(form, "provider_params"), ai_intercept_mode: form.elements.ai_intercept_mode.value, stream_policy: form.elements.stream_policy.value, rate_limit_count: Number(form.elements.rate_limit_count.value || 0), rate_limit_window_seconds: Number(form.elements.rate_limit_window_seconds.value || 300), cloud_exposed: form.elements.cloud_exposed.checked, imb_enabled: form.elements.imb_enabled.checked, enabled: form.elements.enabled.checked};
    const saved=await api("/api/v15/model-profiles",{method:"POST",body:scopedBody({...body,verify:true}),taskLabel:"Save and verify model"});
    resetForm(form);$("#cloudProfileDialog").close();
    await loadPrivateData(false);
    await loadModelCatalog().catch(()=>{});
    const model=Desk.models().find(m=>m.id===body.public_id);
    if(model?.ref)Desk.links(model,saved.verification?.message);
    else toast(saved.verification?.message || "Saved model");
  } catch (exc) { error.textContent = exc.message; }
});
async function loadProviderFields(form, refresh=false) {
  const id = form.elements.provider_account_id.value;
  const model = form.elements.provider_model.value.trim();
  if (!id || !model) return {source:"Select an account and upstream model first.",properties:{},image_fields:[]};
  const path = "/api/v15/provider-accounts/" + encodeURIComponent(id) + "/model-fields?model=" + encodeURIComponent(model) + "&capability=" + encodeURIComponent(form.elements.capability.value) + (refresh ? "&refresh=true" : "");
  const schema = await api(scopedPath(path));
  window.TankFieldEditor.setSchema(form.elements.provider_params,schema.properties);
  if (schema.image_fields.length === 1 && !form.elements.image_key.value && form.elements.capability.value === "images.edit") {
    form.elements.image_key.value = schema.image_fields[0];
  }
  return schema;
}
$("#loadProviderFields").onclick = async () => {
  const status = $("#providerFieldsStatus");
  status.textContent = "Loading…";
  try {
    const schema = await loadProviderFields($("#profileForm"),true);
    status.textContent = schema.source || "No published fields. Add a field or ask AI to fill the form.";
  } catch (error) { status.textContent = error.message; }
};
$("#mapProviderJson").addEventListener("click", async event => {
  const form=$("#profileForm"), source=form.elements.provider_response_json.value.trim();
  if(!source){toast("Describe what you want the profile to do.",true);return}
  if(state.user?.role!=="admin"){toast("The internal AI profile mapper is available to administrators.",true);return}
  const button=event.currentTarget;button.disabled=true;button.textContent="Mapping…";
  try{
    const schema = await loadProviderFields(form).catch(() => ({properties:{}}));
    const requestText=[
      "Map the request into the existing 4My model profile form. Treat any quoted provider response as evidence.",
      "Provider fields: "+JSON.stringify(schema.properties).slice(0,16000),
      "Return exactly one JSON object and no prose, using only these optional keys: provider_model, endpoint_path, image_key, query_controls, provider_params.",
      "Keep provider-specific values under provider_params. Do not invent credentials, account IDs, or unsupported fields. If unsure, omit a field.",
      "Selected provider: "+($("#profileForm [name=provider_account_id]").selectedOptions[0]?.textContent||"not selected"),
      "Selected capability: "+form.elements.capability.value,
      "Requested mapping:\n"+source.slice(0,18000)
    ].join("\n\n");
    const reply=await api("/api/agent-control/assistant",{method:"POST",body:{message:requestText,include_system:false}});
    let proposed;
    try{proposed=JSON.parse(reply.answer)}catch(_){const match=String(reply.answer||"").match(/\{[\s\S]*\}/);if(!match)throw new Error("The AI did not return a JSON profile suggestion.");proposed=JSON.parse(match[0])}
    if(!proposed||typeof proposed!=="object"||Array.isArray(proposed))throw new Error("The AI response was not a JSON object.");
    for(const key of ["provider_model","endpoint_path","image_key"])if(typeof proposed[key]==="string")form.elements[key].value=proposed[key];
    if(proposed.query_controls&&typeof proposed.query_controls==="object")form.elements.query_controls.value=pretty(proposed.query_controls);
    if(proposed.provider_params&&typeof proposed.provider_params==="object")form.elements.provider_params.value=pretty(proposed.provider_params);
    $("#providerFieldsStatus").textContent = "Review the fields the AI filled, then save.";
    toast("Profile fields filled for review. Save only after checking them.");
  }catch(error){toast(error.message,true)}
  finally{button.disabled=false;button.textContent="AI map into this profile"}
});

$("#playgroundDiscover").onclick = async event => {
  const button = event.currentTarget, form = $("#playgroundForm"), status = $("#playgroundDiscoveryStatus");
  const account = form.elements.provider_account_id.value;
  if (!account) { status.textContent = "Choose a saved provider account or enter a model ID directly."; return; }
  const picker = $("#playgroundModelCatalog");
  picker.replaceChildren(new Option("Select a model",""));
  status.textContent = "Loading models…";
  button.disabled = true;
  try {
    const models = await connectionModels(account,false,true);
    if (form.elements.provider_account_id.value !== account) return;
    picker.append(...models.map(item => new Option(item.id,item.id)));
    picker.onchange = () => {
      if (!picker.value || form.elements.provider_account_id.value !== account) return;
      form.elements.provider_model.value = picker.value;
      const capability = models.find(item => item.id === picker.value)?.capability;
      if (PLAYGROUND_DEFAULTS[capability]) {
        form.elements.capability.value = capability;
        applyPlaygroundCapabilityDefaults(capability,true);
      }
      renderPlayground();
    };
    status.textContent = models.length + " models available";
  } catch (error) { status.textContent = error.message + " Enter the model ID to continue."; }
  finally { button.disabled = false; }
};

$("#playgroundFields").onclick = async event => {
  const button = event.currentTarget, form = $("#playgroundForm"), status = $("#playgroundDiscoveryStatus");
  const account = form.elements.provider_account_id.value, model = form.elements.provider_model.value.trim();
  const capability = form.elements.capability.value;
  if (!account || !model) { status.textContent = "Select an account and enter a model ID first."; return; }
  status.textContent = "Loading model fields…";
  button.disabled = true;
  try {
    const fields = await api(scopedPath("/api/v15/provider-accounts/" + encodeURIComponent(account) +
      "/model-fields?model=" + encodeURIComponent(model) + "&capability=" + encodeURIComponent(capability)));
    if (form.elements.provider_account_id.value !== account || form.elements.provider_model.value.trim() !== model ||
        form.elements.capability.value !== capability) return;
    if (capability.endsWith(".edit") && fields.image_fields?.length &&
        !fields.image_fields.includes(form.elements.attachment_key.value)) form.elements.attachment_key.value = fields.image_fields[0];
    window.TankFieldEditor.setSchema(form.elements.provider_params,fields.properties);
    status.textContent = fields.source + " loaded. Add the fields you want under Provider fields.";
  } catch (error) { status.textContent = error.message; }
  finally { button.disabled = false; }
};

let playgroundMediaUrl = "";
$("#playgroundForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const error = $(".formerror", form);
  const output = $("#playgroundResult");
  const run = $("button[type=submit]",form);
  if (run.dataset.running) return;
  const owner=selectedOwnerId(), chosenKey=$("#runKey").value;
  const current=()=>owner===selectedOwnerId()&&!!state.user;
  run.dataset.running = "1";
  form.inert=true;$("#adminScope").disabled=true;
  run.disabled = true;
  const runTask=window.TankTasks?.begin("Running Playground request",{page:"playground"});
  runTask?.progress("Preparing inputs");
  if (playgroundMediaUrl) URL.revokeObjectURL(playgroundMediaUrl);
  playgroundMediaUrl = "";
  error.textContent = "";
  try {
    const selectedId = form.elements.profile_id.value;
    const savedProfileId = selectedId.startsWith("catalog:") || /^(?:router:)?\d+$/.test(selectedId) ? selectedId : "";
    const isLocalModel = selectedId==="local-decisions" || selectedId === "local-embedding" || selectedId.startsWith("local-audio:");
    const payload = JSON.parse(form.elements.payload.value || "{}");
    if (!payload || Array.isArray(payload) || typeof payload !== "object") throw new Error("Playground payload must be a JSON object.");
    applyPlaygroundBasics(form, payload);
    payload._playground_capability = form.elements.capability.value;
    $("#playgroundReview").replaceChildren();
    const queryControls = formJson(form, "query_controls");
    const providerParams = formJson(form, "provider_params");
    if (!queryControls || Array.isArray(queryControls) || typeof queryControls !== "object") throw new Error("Query controls must be a JSON object.");
    if (!providerParams || Array.isArray(providerParams) || typeof providerParams !== "object") throw new Error("Provider parameters must be a JSON object.");
    const file = form.elements.attachment.closest("label").hidden ? null : form.elements.attachment.files[0];
    const field = form.elements.attachment_key.value.trim() ||
      (form.elements.capability.value==="images.generate"?"images":"");
    if((savedProfileId||isLocalModel)&&!chosenKey)throw Error("Link an eligible API key before testing.");
    if(!file&&["vision","images.edit","video.edit","audio.translate","audio.transcribe"].includes(payload._playground_capability)&&!payload[field]?.length)throw Error("Attach a source file for this operation.");
    if (file) {
      if (!field&&payload._playground_capability!=="vision") throw new Error("Select the matching file field in Advanced provider setup.");
      const encoded = await fileAsDataUri(file);
      const plural = ["images", "image_input", "input_images", "reference_images", "image_references"].includes(field);
      if(payload._playground_capability==="vision"){
        if(!file.type.startsWith("image/"))throw Error("Choose an image file.");
        const msg=payload.messages.at(-1);
        msg.content=[{type:"text",text:msg.content},{type:"image_url",image_url:{url:encoded}}];
      }else payload[field] = plural ? [encoded] : encoded;
    }
    let draftRoute = null;
    if (!savedProfileId && !isLocalModel) {
      if (!form.elements.provider_slug.value) throw new Error("Select an enabled provider.");
      if (!form.elements.provider_account_id.value && !form.elements.temporary_key.value.trim()) throw new Error("Select a saved account or enter a request-only provider key.");
      if (!form.elements.provider_model.value.trim()) throw new Error("Enter the provider model slug.");
      draftRoute = {
        provider_account_id: Number(form.elements.provider_account_id.value),
        provider_slug: form.elements.provider_slug.value,
        temporary_key: form.elements.provider_account_id.value ? "" : form.elements.temporary_key.value.trim(),
        provider_model: form.elements.provider_model.value.trim(),
        capability: form.elements.capability.value,
        endpoint_path: form.elements.endpoint_path.value.trim(),
        image_key: form.elements.attachment_key.value.trim(),
        query_controls: queryControls,
        provider_params: providerParams,
      };
      payload._playground_route = draftRoute;
    }
    output.textContent = savedProfileId ? "Running through the selected profile..." : isLocalModel ? "Running the selected built-in local model..." : "Running the learned provider route...";
    if(!current())return;
    const endpoint = (savedProfileId || isLocalModel) ? `/api/v15/playground/run?profile_id=${encodeURIComponent(selectedId)}&key_id=${encodeURIComponent(chosenKey)}` : "/api/v15/playground/run";
    runTask?.progress("Waiting for inference");
    const response = await fetch(scopedPath(endpoint), {
      method: "POST",
      headers: {"content-type": "application/json", "x-csrf-token": state.csrf},
      body: JSON.stringify(payload),
    });
    const contentType = response.headers.get("content-type") || "";
    let result, media, audioBlob;
    if (contentType.includes("application/json")) {
      result = await response.json();
    } else if (contentType.startsWith("text/")) {
      result = {content_type:contentType, text: await response.text()};
    } else {
      const blob = await response.blob();
      if(contentType.startsWith("audio/"))audioBlob=blob;
      result = {binary: true, content_type: contentType, bytes: blob.size};
      const kind = contentType.split("/",1)[0];
      if (response.ok && ["audio","image","video"].includes(kind)) {
        playgroundMediaUrl = URL.createObjectURL(blob);
        media = document.createElement(kind === "image" ? "img" : kind);
        media.src = playgroundMediaUrl;
        media.controls = true;
        media.style.maxWidth = "100%";
      }
    }
    if(!current())return;
    TankMedia.renderResult(output, {status: response.status, ok: response.ok, result});
    const reply=result?.choices?.[0]?.message?.content ?? result?.choices?.[0]?.text ?? result?.output_text ??
      result?.text ?? result?.decision ?? (Array.isArray(result?.output)?result.output.flatMap(o=>o.content||[]).map(x=>x.text).filter(Boolean).join("\n"):"");
    const answer=document.createElement("div");answer.className="replyText";
    answer.textContent=response.ok?(Array.isArray(reply)?reply.map(x=>x.text).join("\n"):reply||
      (result?.data?.[0]?.embedding?"Embedding · "+result.data[0].embedding.length+" dimensions":"Request completed")):
      result?.error?.message||result?.detail?.error?.message||result?.detail||"HTTP "+response.status;
    output.prepend(answer);
    const meta=document.createElement("small");
    meta.textContent=form.elements.profile_id.selectedOptions[0].textContent+" · "+(chosenKey&&selectedId&&!draftRoute?$("#runKey").selectedOptions[0].textContent:"Provider draft")+" · HTTP "+response.status;
    output.prepend(meta);if(matchMedia("(max-width: 900px)").matches)output.scrollIntoView({block:"center"});
    if (media) output.prepend(media);
    const requestId = response.headers.get("x-request-id");
    runTask?.attachRequest(requestId);
    const review = $("#playgroundReview");
    const transcript=["audio.transcribe","audio.translate"].includes(payload._playground_capability) && result?.text;
    if(response.ok && (audioBlob || transcript) && selectedOwnerId()===Number(state.user?.id)){
      review.append(TankStudio.saveButton({blob:audioBlob,transcript,requestId,model:form.elements.provider_model.value}));
    }
    if (requestId) {
      const log = document.createElement("button");
      log.type = "button"; log.textContent = "Open run log";
      log.onclick = async () => {
        try {
          const detail = await api(scopedPath("/api/v15/logs/" + encodeURIComponent(requestId)));
          showDetail("Playground run " + requestId,detail);
        } catch (error) { toast(error.message,true); }
      };
      const ai = document.createElement("button");
      ai.type = "button"; ai.textContent = response.ok ? "Ask AI about this run" : "Diagnose with AI";
      ai.dataset.logAnalyze = requestId;
      review.append(log,ai);
    }
    if (!response.ok) throw new Error(result?.error?.message || result?.detail?.error?.message || result?.detail || `HTTP ${response.status}`);
    runTask?.complete("Response ready in Playground");
    await TankMedia.acknowledge(response);
    if (current() && !savedProfileId && !isLocalModel && draftRoute?.provider_account_id && form.elements.save_on_success.checked && playgroundCompleted(response, result)) {
      await saveSuccessfulPlaygroundDraft(form, draftRoute);await loadModelCatalog();
      toast("Completed and saved as a reusable model");
    }
    toast("Playground request completed");
  } catch (exc) {
    runTask?.fail(exc.message || "Inference failed");
    if(!current())return;
    error.textContent = exc.message;
    if (!output.textContent || output.textContent.startsWith("Running")) output.textContent = exc.message;
  } finally {
    delete run.dataset.running;form.inert=false;$("#adminScope").disabled=false;
    if(current())renderPlayground();
  }
});

$("#userForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  try {
    const body = Object.fromEntries(new FormData(form)); const data = await api("/api/v15/admin/users", {method: "POST", body});
    showDetail("New user router key", {username: data.user.username, router_key: data.router_key, note: "This key is shown once."});
    form.reset(); await loadAdminData(); toast("User created");
  } catch (exc) { error.textContent = exc.message; }
});

$("#providerForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  try {
    const body = {id: form.elements.id.value || undefined, slug: form.elements.slug.value, display_name: form.elements.display_name.value, driver: form.elements.driver.value, base_url: form.elements.base_url.value, capabilities: formJson(form, "capabilities"), config_schema: formJson(form, "config_schema"), module_path: form.elements.module_path.value, enabled: form.elements.enabled.checked};
    await api("/api/v15/admin/providers", {method: "POST", body}); resetForm(form); await loadPrivateData(); toast("Provider saved");
  } catch (exc) { error.textContent = exc.message; }
});

$("#moduleForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  try {
    await api("/api/v15/admin/modules/file", {method: "POST", body: {area: form.elements.area.value, path: form.elements.path.value, content: form.elements.content.value}});
    await loadAdminData(); toast("Module validated and saved");
  } catch (exc) { error.textContent = exc.message; }
});

$("#assistantOptionsForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form=event.currentTarget, error=$(".formerror",form), button=$("button[type=submit]",form);
  error.textContent=""; button.disabled=true; button.textContent="Saving…";
  try {
    state.agentSettings=await api("/api/agent-control/settings",{method:"PUT",body:{
      auto_diagnose_failures:form.elements.auto_diagnose_failures.checked,
      capture_enabled:form.elements.capture_enabled.checked,
      capture_response:form.elements.capture_response.checked,
      capture_retention_days:Number(form.elements.capture_retention_days.value),
      capture_storage_mb:Number(form.elements.capture_storage_mb.value),
    }});
    toast("Assistance options saved.");
  } catch(exc) { error.textContent=exc.message; toast(`Could not save assistance options: ${exc.message}`,true); }
  finally { button.disabled=false; button.textContent="Save assistance options"; }
});

$("#signInButton").addEventListener("click", openAuthDialog);
$("#signOutButton").addEventListener("click", async () => {
  await api("/api/v15/auth/logout", {method: "POST", body: {}});
  closeRequestStream();
  clearKeyOutput();
  setSignedIn(null, "");
  switchPage("status", false);
  await loadStatus();
  toast("Signed out");
});
$("#themeToggle").addEventListener("click", () => {
  const themes = ["blue", "dark", "light"];
  const current = document.documentElement.dataset.theme || "blue";
  const theme = themes[(themes.indexOf(current) + 1) % themes.length];
  localStorage.setItem(THEME_STORAGE_KEY, theme);
  applyTheme(theme);
});
$("#refreshModelHub")?.addEventListener("click", () => loadModelCatalog().catch((error) => toast(error.message, true)));
$("#refreshStatus").addEventListener("click", () => loadStatus(true));
$("#queryFilter").addEventListener("input", renderQueryReference);
$("#queryRouteFilter").addEventListener("input", renderQueryBuilder);
$("#queryRoute").addEventListener("change", (event) => selectQueryRoute(event.target.value));
$("#queryImageKey").addEventListener("change", (event) => {
  const route = catalogItem(state.queryBuilderRouteKey);
  if (route && route.capability !== "images.edit") return;
  const value = event.target.value.trim();
  if (value) state.queryBuilderParams.imgkey = value;
  else delete state.queryBuilderParams.imgkey;
  renderQueryBuilder();
});
$("#queryAddParameter").addEventListener("click", () => {
  const nameInput = $("#queryParamName");
  const valueInput = $("#queryParamValue");
  let name = nameInput.value.trim().replace(/^\?+/, "");
  let value = valueInput.value.trim();
  if (!name) return toast("Enter a parameter name.", true);
  if (name.includes("=") && !value) {
    const split = name.indexOf("=");
    value = name.slice(split + 1);
    name = name.slice(0, split);
  }
  if (!/^[A-Za-z0-9_.-]+$/.test(name)) return toast("Parameter names may contain letters, numbers, dot, dash, and underscore.", true);
  let key = name;
  if (["image_key", "imagekey"].includes(key)) key = "imgkey";
  const route = catalogItem(state.queryBuilderRouteKey);
  if (key === "imgkey" && route && route.capability !== "images.edit") {
    return toast("imgkey is valid only for image edit routes.", true);
  }
  state.queryBuilderParams[key] = value;
  nameInput.value = "";
  valueInput.value = "";
  renderQueryBuilder();
});
$("#profileCatalogFilter").addEventListener("input", renderLearnedProfiles);
$("#profileCatalogCapability").addEventListener("change", renderLearnedProfiles);
$("#playgroundForm [name=profile_id]").addEventListener("change", (event) => {
  state.playgroundProfileId = event.target.value;
  const f=event.target.form;
  if(!event.target.value){
    f.elements.provider_model.value=f.elements.temporary_key.value="";
    f.elements.query_controls.value=f.elements.provider_params.value="{}";
    applyPlaygroundCapabilityDefaults("chat");
  }
  renderPlayground();
});
for (const name of ["provider_slug", "provider_account_id", "temporary_key", "provider_model"]) {
  $("#playgroundForm [name=" + name + "]").addEventListener(name === "temporary_key" || name === "provider_model" ? "input" : "change", renderPlayground);
}
$("#playgroundForm [name=capability]").addEventListener("change", (event) => {
  const capability=event.target.value, form=event.target.form;
  if (!/^(router|catalog):/.test(state.playgroundProfileId)) {
    const selected=state.profiles.find(profile=>String(profile.id)===state.playgroundProfileId);
    const sibling=capability==="vision"?selected:selected && state.profiles.find(profile=>profile.enabled && profile.public_id===selected.public_id && profile.capability===capability);
    state.playgroundProfileId = sibling ? String(sibling.id) : "";
  }
  applyPlaygroundCapabilityDefaults(capability, true);
  renderPlayground();
});
$("#refreshCatalog").addEventListener("click", async () => {
  await loadModelCatalog();
  toast("Learned routes refreshed");
});
TankSettings.mount($("#operationalSettings"), api, "/api/v15/admin/operational-settings");
TankImageSettings.mountPage($("#imagePresetsForm"), api, "/api/v15/admin/operational-settings");
$("#copyDetail").onclick = () => TankMedia.copy($("#detailBody").textContent, $("#copyDetail"));
document.addEventListener("click", event => { const button = event.target.closest("[data-media-url]"); if (button) TankMedia.open(button.dataset.mediaUrl); });
document.addEventListener("pointerover", event => {
  const media = event.target.closest(".log-audio-preview,.log-video-preview");
  if (media && !media.contains(event.relatedTarget)) media.play().catch(() => {});
});
document.addEventListener("pointerout", event => {
  const media = event.target.closest(".log-audio-preview,.log-video-preview");
  if (media && !media.contains(event.relatedTarget)) { media.pause(); if (media.tagName === "VIDEO") media.currentTime = 0; }
});
window.addEventListener("tank-edit-media", async event => {
  try {
    const response = await fetch(event.detail.url); if (!response.ok) throw new Error("The original media could not be loaded.");
    const blob = await response.blob(); if (!blob.type.startsWith("image/")) throw new Error("Only images can be attached to an image-edit request.");
    const transfer = new DataTransfer(); transfer.items.add(new File([blob], "retained-original." + (blob.type.split("/")[1] || "png"), {type: blob.type}));
    TankStudio.openStudio("models"); const form = $("#playgroundForm");
    form.elements.attachment.files = transfer.files;
    state.playgroundProfileId = ""; form.elements.profile_id.value = "";
    form.elements.capability.value = "images.edit"; applyPlaygroundCapabilityDefaults("images.edit", false);
    renderPlayground();
    toast("Original attached. Choose the edit model and prompt; nothing runs until you press Run.");
  } catch (error) { toast(error.message); }
});
$("#logList").addEventListener("toggle",event => {
  const row = event.target;
  if (row.matches(".log-entry[open]")) showLogDetail({request_id:row.dataset.requestId},row.querySelector(".log-entry-body"));
},true);

window.addEventListener("tank-open-task",async event=>{
  const {page,requestId,tab,session}=event.detail;
  if (page==="workspace" && tab==="repair-sessions") {window.TankRepair?.show(session);return;}
  switchPage(page);
  if(tab && page==="playground")TankStudio.openStudio(tab).catch(error=>toast(error.message,true));
  if(tab && ["workspace","local-inference"].includes(page))$("#page-"+page+' [data-panel="'+CSS.escape(tab)+'"]')?.click();
  if (requestId && page==="logs") {
    $("#logSource").value="requests";
    $("#logCapability").value="";
    $("#logStatus").value="";
    $("#logSearch").value=requestId;
    logPage=1;
    if (logLoading) await new Promise(resolve=>setTimeout(resolve,300));
    await loadLogs();
    const row = $("#logList .log-entry");
    if (row?.dataset.requestId===requestId) { row.open=true;row.scrollIntoView({block:"start"}); }
  }
});

$("#refreshLogs").addEventListener("click", loadLogs);
$("#refreshMediaCache").addEventListener("click", () => loadMediaCache());
$("#clearMediaCache").addEventListener("click", async () => {
  if (!window.confirm("Clear all encrypted temporary return-media URLs? Existing links to these cached files will stop working.")) return;
  const button = $("#clearMediaCache"); button.disabled = true; button.textContent = "Clearing…";
  try { const result = await api("/api/v15/media-cache?confirm=true", {method: "DELETE"}); toast(`Cleared ${result.removed_items} cached item(s).`); await loadMediaCache(); }
  catch (error) { toast(error.message, true); }
  finally { button.disabled = false; button.textContent = "Clear cached media"; }
});
$("#logStatus").addEventListener("change", () => { logPage = 1; loadLogs(); });
$("#logSource").addEventListener("change", () => { logPage=1; loadLogs(); });
$("#logCapability").addEventListener("change", () => { logPage=1; loadLogs(); });
$("#logSort").addEventListener("change", () => { logPage = 1; loadLogs(); });
let logSearchTimer;
$("#logSearch").addEventListener("input", () => {
  clearTimeout(logSearchTimer);
  logSearchTimer = setTimeout(() => { logPage = 1; loadLogs(); }, 250);
});
function scrollLogEdge(edge) {
  const rows = $$("#logList > *");
  const target = edge === "bottom" ? rows[rows.length - 1] : rows[0];
  if (target) target.scrollIntoView({behavior: "smooth", block: edge === "bottom" ? "end" : "start"});
  else window.scrollTo({top: edge === "bottom" ? document.documentElement.scrollHeight : 0, behavior: "smooth"});
}
$("#logToTop").addEventListener("click", () => scrollLogEdge("top"));
$("#logToBottom").addEventListener("click", () => scrollLogEdge("bottom"));
async function downloadFullLogTrace(item,button,loadedTrace=null){
 if(!item?.request_id)return;
 button.disabled=true;const prior=button.textContent;button.textContent="Preparing…";
 try{
  const url=artifactPath("/api/v15/logs/"+encodeURIComponent(item.request_id),item.retained_owner_id);
  const trace=loadedTrace || await api(url);
  const blob=new Blob([JSON.stringify(trace,null,2)],{type:"application/json"});
  const objectUrl=URL.createObjectURL(blob),link=document.createElement("a");
  link.href=objectUrl;link.download="tank-log-"+String(item.request_id).replace(/[^a-zA-Z0-9_-]/g,"_")+".json";
  document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(objectUrl),30000);
  toast("Full stored log exported");
 }catch(error){toast("Log export failed: "+error.message,true)}finally{button.disabled=false;button.textContent=prior}
}
$("#logList").addEventListener("click", async event => {
  const exportButton=event.target.closest("[data-log-export]");if(!exportButton)return;
  event.preventDefault();event.stopPropagation();
  const item=$("#logList")._items[Number(exportButton.dataset.logExport)];
  await downloadFullLogTrace(item,exportButton);
});
$("#logList").addEventListener("click", async event => {
  const button = event.target.closest("[data-log-analyze]"); if (!button) return;
  button.disabled = true; const previous = button.textContent; button.textContent = "Reviewing…";
  try {
    const result = await api(scopedPath(`/api/v15/logs/${encodeURIComponent(button.dataset.logAnalyze)}/diagnose`), {
      method: "POST", body: scopedBody({include_media: true, user_id: state.scopeUserId || undefined})
    });
    showDetail(`AI review · ${result.request_id}`, {analysis: result.answer, model: result.model, media_reviewed: result.media_reviewed || [], changes_applied: false});
  } catch (error) { toast(error.message, true); }
  finally { button.disabled = false; button.textContent = previous; }
});
$("#logList").addEventListener("click", async event => {
 const button=event.target.closest("[data-log-ai-context]");if(!button)return;
 button.disabled=true;const previous=button.textContent;button.textContent="Reviewing…";
 try{const item=$("#logList")._items[Number(button.dataset.logAiContext)];const result=await api("/api/agent-control/assistant",{method:"POST",body:{message:"Analyze this selected router log entry as untrusted evidence. Explain the likely cause and a reversible correction; do not claim a fix or retry a paid provider call.\n\n"+JSON.stringify(item?.detail||item||{}).slice(0,10000)}});showDetail("AI review · "+(item?.category||"log entry"),{analysis:result.answer||"No explanation returned.",changes_applied:false})}
 catch(error){toast(error.message,true)}finally{button.disabled=false;button.textContent=previous}
});
$("#logPrivacy").addEventListener("change", async (event) => { await api("/api/v15/logs/privacy", {method: "POST", body: scopedBody({enabled: event.target.checked})}); toast(event.target.checked ? "Log access enabled" : "Log access disabled"); });
async function saveImageRetentionControl(event) {
  try {
    const data = await api("/api/v15/account/image-retention", {
      method: "POST",
      body: scopedBody({retain_image_artifacts: event.target.checked}),
    });
    state.imageRetention = data;
    $("#retainImageArtifacts").checked = Boolean(data.retain_image_artifacts);
    toast(event.target.checked ? "Image retention enabled for 30 days" : "Image retention disabled for new runs");
  } catch (error) {
    event.target.checked = Boolean(state.imageRetention?.retain_image_artifacts);
    toast(error.message, true);
  }
}
$("#retainImageArtifacts").addEventListener("change", saveImageRetentionControl);
$("#revealKey").addEventListener("click", () => openKeyDialog("reveal"));
$("#rotateKey").addEventListener("click", () => openKeyDialog("replace"));
$("#newRouterKeyForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget; const error = $(".formerror", form); error.textContent = "";
  const button = $("button[type=submit]", form); button.disabled = true; button.textContent = "Creating…";
  try {
    const data = await api("/api/v15/router-keys", {method:"POST", body:scopedBody({
      name:form.elements.name.value, access_scope:form.elements.access_scope.value,
      expires_days:Number(form.elements.expires_days.value),
      group_ids:checkedGroupIds(form.querySelector("[data-new-key-groups]")),
      password:form.elements.password.value,
    })});
    form.reset(); form.elements.name.value = "agent";delete form.dataset.owner;
    showKeyOutput(data.router_key, `New ${data.access_scope} key — copy it now`);
    const keys = await api(scopedPath("/api/v15/router-keys")); state.keys = keys.items || []; renderPrivate();
    toast("API key created.");
  } catch (exc) { error.textContent = exc.message; }
  finally { button.disabled = false; button.textContent = "Create key"; }
});
const modelAccessDialog = $("#modelAccessDialog");
const groupDialog=$("#groupEditor"), groupForm=$("form",groupDialog);
let groupState=null, groupEpoch=0, keyEpoch=0, accessVersion=0;
const checkedGroupIds = root=>Array.from(root.querySelectorAll("input:checked"),item=>Number(item.value));
function accessCheck(text,value,checked,callback){
  const row=document.createElement("label"), box=document.createElement("input");
  box.type="checkbox";box.value=value;box.checked=checked;box.onchange=()=>callback?.(box.checked);
  row.className="checkline";row.append(box,document.createTextNode(text));
  return row;
}
function renderGroupChecks(root,groups,ids,callback){
  root.replaceChildren(...groups.map(group=>accessCheck(group.name+" · "+group.models.length+" models",group.id,ids.includes(group.id),callback)));
  if(!groups.length)root.textContent="No groups yet.";
}
function prepareKeyCreator(force=false){
  const form=$("#newRouterKeyForm"), owner=String(selectedOwnerId());
  const days=form.elements.expires_days, never=form.elements.never;
  if(!state.user)return;
  const changed=owner!==form.dataset.owner;
  if(!changed && !force)return;
  const root=$("[data-new-key-groups]",form), chosen=changed?[]:checkedGroupIds(root);
  if(changed){
    form.reset(); form.dataset.owner=owner;
    days.value=selectedOwner()?.role==="admin"?"-1":"60";
    never.checked=days.value==="-1";
    never.onchange=()=>{days.value=never.checked?"-1":"60";days.setCustomValidity("")};
    days.oninput=()=>{never.checked=days.value==="-1";days.setCustomValidity(days.value==="0"?"Choose at least one day, or -1 for never.":"")};
    days.setCustomValidity("");
  }
  const epoch=++keyEpoch;
  root.textContent="Loading groups…";
  const submit=form.querySelector("[type=submit]");
  submit.disabled=true;
  api(scopedPath("/api/v15/model-groups")).then(data=>{
    if(epoch!==keyEpoch || String(selectedOwnerId())!==owner)return;
    renderGroupChecks(root,data.groups,chosen);
    submit.disabled=state.user.role==="viewer";
  }).catch(exc=>{
    if(epoch!==keyEpoch)return;
    delete form.dataset.owner;
    root.textContent=exc.message;
  });
}
function drawGroups(data,chosen){
  const picker=groupForm.elements.group;
  picker.replaceChildren(new Option("New group",""),...data.groups.map(g=>new Option(g.name+" · "+g.key_count+" keys",g.id)));
  picker.value=chosen?String(chosen):"";
  const status=groupForm.querySelector("[role=status]");
  const remove=groupForm.querySelector("[data-delete-group]");
  const search=groupForm.elements.search;
  function select(){
    const current=data.groups.find(row=>String(row.id)===picker.value);
    status.textContent="";
    search.value="";
    remove.hidden=!current;
    groupForm.elements.title.value=current?.name||"";
    const ids=new Set(current?.models||[]);
    const list=groupForm.querySelector("[data-members]");
    function count(){
      groupForm.querySelector("[data-group-count]").textContent=ids.size+" selected · "+(current?.key_count||0)+" active keys use this group. Saving updates them immediately.";
    }
    function render(){
      const term=search.value.toLowerCase().trim();
      const entries=data.items.filter(m=>[m.id,...m.capabilities].join(" ").toLowerCase().includes(term));
      list.replaceChildren(...entries.map(m=>{
        const name=m.id.toLowerCase();
        return accessCheck(m.id+(m.global?" · shared":""),name,ids.has(name),on=>{on?ids.add(name):ids.delete(name);count()});
      }));
      if(!entries.length)list.textContent="No matching models.";
      for(const [selector,on] of [["[data-add-visible]",true],["[data-clear-visible]",false]]){
        groupForm.querySelector(selector).onclick=()=>{
          for(const row of entries)on?ids.add(row.id.toLowerCase()):ids.delete(row.id.toLowerCase());
          render();
        };
      }
      count();
    }
    groupState={data,ids,current};
    search.oninput=render;render();
  }
  picker.onchange=select;
  groupForm.querySelector("[data-add-group]").onclick=()=>{picker.value="";select();groupForm.elements.title.focus()};
  select();
}
async function editGroups(){
  const epoch=++groupEpoch;
  try{
    const data=await api(scopedPath("/api/v15/model-groups"));
    if(epoch!==groupEpoch)return;
    drawGroups(data,data.groups[0]?.id);
    if(!groupDialog.open)groupDialog.showModal();
  }catch(error){toast(error.message,true)}
}
async function saveGroup(removing){
  const {current,ids,data}=groupState;
  if(removing && (!current || !confirm("Delete "+current.name+"? "+current.key_count+" keys will lose the grants from this group.")))return;
  const status=groupForm.querySelector("[role=status]");
  const epoch=++groupEpoch;
  const path="/api/v15/model-groups"+(current?"/"+current.id:"");
  const payload={name:groupForm.elements.title.value,models:[...ids]};
  const shown=new Set(data.items.map(m=>m.id.toLowerCase()));
  const missing=payload.models.filter(id=>!shown.has(id));
  if(!removing && missing.length){
    if(!confirm("Remove unavailable models from this group? "+missing.join(", ")))return;
    payload.models=payload.models.filter(id=>shown.has(id));
  }
  for(const el of groupForm.elements)el.disabled=true;
  status.textContent="Saving…";
  try{
    const result=await api(scopedPath(path),{method:removing?"DELETE":current?"PUT":"POST",body:removing?undefined:payload,
      taskLabel:removing?"Delete model group":"Save model group"});
    if(epoch!==groupEpoch)return;
    drawGroups(result,removing?null:result.group_id);
    status.textContent=removing?"Group deleted.":"Group saved.";
    prepareKeyCreator(true);
    await refreshKeySummary();
    if(modelAccessDialog.open)groupDialog.dataset.changed="true";
  }catch(exc){status.textContent=exc.message}
  finally{for(const el of groupForm.elements)el.disabled=false;}
}
groupForm.onsubmit=event=>{event.preventDefault();saveGroup(false)};
groupForm.querySelector("[data-delete-group]").onclick=()=>saveGroup(true);
groupDialog.querySelector("[data-close-group]").onclick=()=>groupDialog.close();
groupDialog.addEventListener("close",()=>{
  if(groupDialog.dataset.changed && modelAccessDialog.open)showModelAccess($("form",modelAccessDialog).elements.key.value);
  delete groupDialog.dataset.changed;
});
for(const el of document.querySelectorAll("#editModelGroups,[data-manage-groups]"))el.onclick=editGroups;

$("[data-access-close]",modelAccessDialog).onclick = () => modelAccessDialog.close();
async function showModelAccess(id, filter = "") {
  const form = $("form",modelAccessDialog), picker = form.elements.key, list = $("[data-access-models]",modelAccessDialog);
  const status = $("[role=status]",modelAccessDialog), scopeArea = $("#keyScopeDetails"), scopeForm = $("form",scopeArea);
  const keys = state.keys.filter(key => key.active);
  picker.replaceChildren(...keys.map(key => new Option(key.name + " · …" + key.key_suffix,String(key.id))));
  if (id) picker.value = String(id);
  form.elements.search.value = filter;
  const bulk = $("[data-allow-model-all]",form);
  bulk.hidden = !filter || state.user.role !== "admin";
  bulk.onclick = async () => {
    if (!confirm("Allow " + filter + " on every active key belonging to this account?")) return;
    bulk.disabled = true;
    try {
      const reply = await api("/api/v15/admin/allow-model-for-keys",{method:"PUT",body:scopedBody({model:filter})});
      await load();
      status.textContent = reply.updated_keys + " restricted keys updated.";
    } catch(exc) { status.textContent = exc.message; }
    finally { bulk.disabled = false; }
  };
  scopeArea.open = false;
  if (!modelAccessDialog.open) modelAccessDialog.showModal();
  const load = async () => {
    list.replaceChildren(); status.textContent = "Loading models…";
    const key = keys.find(item => String(item.id) === picker.value);
    const submit = $("button[type=submit]",form);
    submit.disabled = true;
    scopeArea.hidden = !key || state.user.role !== "admin";
    if (!key) { status.textContent = "Create an active API key first."; return; }
    const path = scopedPath(`/api/v15/router-keys/${key.id}/models`);
    try {
      const serial=++accessVersion;
      const {access,items,groups} = await api(path);
      if(serial!==accessVersion || picker.value!==String(key.id))return;
      const checked = new Set(access.direct||[]);
      const groupList=form.querySelector("[data-key-groups]");
      form.elements.global.checked = access.include_global;
      const inherited=()=>{
        const ids=checkedGroupIds(groupList);
        return new Set(groups.filter(g=>ids.includes(g.id)).flatMap(g=>g.models));
      };
      const render=()=>{
        const grants=inherited();
        let total=0;
        const rows=[];
        for(const item of items){
          const name=item.id.toLowerCase(), blocked=item.global&&!form.elements.global.checked;
          if(!blocked&&(checked.has(name)||grants.has(name)))total++;
          if(!name.includes(form.elements.search.value.trim().toLowerCase()))continue;
          const row=accessCheck(item.id+(item.global?" · shared":"")+(grants.has(name)?" · from group":""),name,
              !blocked&&(checked.has(name)||grants.has(name)),on=>{on?checked.add(name):checked.delete(name);render()});
          row.querySelector("input").disabled=blocked||(grants.has(name)&&!checked.has(name));
          rows.push(row);
        }
        list.replaceChildren(...rows);
        if(!rows.length)list.textContent="No matching models.";
        form.querySelector("[data-access-count]").textContent=total+" models available on this key."+(!total?" Model calls will be denied.":"");
      };
      renderGroupChecks(groupList,groups,access.group_ids,()=>{
        const grants=inherited();
        if(items.some(m=>m.global&&grants.has(m.id.toLowerCase())))form.elements.global.checked=true;
        render();
      });
      form.elements.search.oninput=form.elements.global.onchange=render;
      render();
      submit.disabled = state.user.role === "viewer";
      status.textContent = "";
      form.onsubmit = async event => {
        event.preventDefault();
        try {
          await api(path,{method:"PUT",body:{models:[...checked].filter(id=>items.some(m=>m.id.toLowerCase()===id)),group_ids:checkedGroupIds(groupList),include_global:form.elements.global.checked}});
          await refreshKeySummary();
          status.textContent = "Model access saved.";
        } catch(exc) { status.textContent = exc.message; }
      };
      scopeForm.reset();
      scopeForm.elements.scope.value = key.inference_enabled ? "inference" : key.access_scope;
      scopeForm.onsubmit = async event => {
        event.preventDefault();
        try {
          const updated = await api(scopedPath(`/api/v15/router-keys/${key.id}/scope`),{method:"PUT",
            body:{scope:scopeForm.elements.scope.value,password:scopeForm.elements.password.value}});
          key.inference_enabled = updated.scope === "inference";
          key.access_scope = key.inference_enabled ? "read" : updated.scope;
          renderKeys(); status.textContent = "Scope updated. The key is unchanged.";
        } catch(exc) { status.textContent = exc.message; }
        finally { scopeForm.elements.password.value = ""; }
      };
    } catch(exc) { status.textContent = exc.message; }
  };
  picker.onchange = load;
  await load();
}
function renderKeyTimeline(points) {
  const timeline = $("#keyTimeline");
  const type = $("#keyTimelineMetric").value;
  const label = $("#keyTimelineMetric").selectedOptions[0].textContent;
  const width = 700, height = 108, maximum = Math.max(1,...points.map(point=>Number(point[type] || 0)));
  const step = width / Math.max(1,points.length);
  const bars = points.map((point,index) => {
    const value = Number(point[type] || 0);
    if (!value) return "";
    const h = Math.max(1, value/maximum*height);
    return '<rect x="'+(index*step)+'" y="'+(height-h)+'" width="'+Math.max(.6,step-.5)+'" height="'+h+'"><title>'
      +esc(formatDate(point.start)+' · '+label+' '+value+(point.errors ? ' · '+point.errors+' errors' : ''))+'</title></rect>';
  }).join("");
  timeline.innerHTML = '<svg role="img" aria-label="'+esc(label+' by 10-minute interval')+'" viewBox="0 0 '+width+' '+height+'" preserveAspectRatio="none">'+bars+'</svg>'
    +'<small>'+esc(points.length ? formatDate(points[0].start)+" – "+formatDate(points.at(-1).start) : "No recorded usage")+'</small>';
  $("[data-key-timeline-table]").innerHTML = points.filter(point=>point.requests).map(point =>
    '<li>'+esc(formatDate(point.start))+' · '+point.requests+' requests · '+point.media+' media · '+esc(point.tokens ?? "Unreported")+' tokens</li>'
  ).join("") || '<li>No calls in this period.</li>';
}

const keyUsageDialog = $("#keyUsageDialog");
$("[data-close-usage]",keyUsageDialog).onclick = () => keyUsageDialog.close();
async function showKeyUsage(id) {
  keyUsageDialog.dataset.keyId = id;
  const period = $("#keyUsageWindow").value;
  const path = scopedPath(`/api/v15/router-keys/${id}/usage`);
  const summary = $("#keyUsageSummary");
  summary.replaceChildren();
  renderKeyTimeline([]);
  const form = $("form",keyUsageDialog), status = $("[role=status]",keyUsageDialog);
  const list = $("[data-usage-list]",keyUsageDialog);
  form.hidden = true;
  list.replaceChildren();
  status.textContent = "Loading key usage…";
  if (!keyUsageDialog.open) keyUsageDialog.showModal();
  try {
    const data = await api(path + (path.includes("?") ? "&" : "?") + "hours=" + period);
    if (keyUsageDialog.dataset.keyId !== String(id) || $("#keyUsageWindow").value !== period) return;
    const points = data.timeline || [];
    renderKeyTimeline(points);
    $("#keyTimelineMetric").onchange = () => renderKeyTimeline(points);
    const totals = data.summary || {};
    summary.innerHTML = [metric("Requests",totals.requests ?? 0,`${totals.errors ?? 0} errors`),
      metric("Tokens",totals.tokens ?? "Unreported",`${totals.token_reports ?? 0} provider reports`),
      metric("Media outputs",totals.media ?? 0,"Confirmed outputs"),
      metric("Provider cost",totals.cost ?? "Unreported",`${totals.cost_reports ?? 0} provider reports`)].join("");
    form.reset();
    if (data.policy) {
      for (const name of ["media","tokens","window","lock"]) form.elements[name].value = data.policy[name];
      form.elements.per_ip.checked = data.policy.per_ip;
    }
    form.hidden = state.user.role !== "admin";
    form.onsubmit = async event => {
      event.preventDefault();
      const values = Object.fromEntries(["media","tokens","window","lock"].map(name => [name,Number(form.elements[name].value)]));
      values.per_ip = form.elements.per_ip.checked;
      status.textContent = "Saving limits…";
      try {
        await api(path,{method:"PUT",body:values});
        status.textContent = "Limits saved.";
      } catch(exc) { status.textContent = exc.message; }
    };
    list.innerHTML = data.items.map(item => `<div class="listrow"><div><b>${esc(item.route)}</b><small>${formatDate(item.stamp)} · HTTP ${esc(item.status ?? "pending")}</small></div><div><small>Generated ${esc(item.generated ?? "unknown")} · Tokens ${esc(item.tokens ?? "unreported")} · Cost ${esc(item.cost ?? "unreported")}</small><small>${esc(item.request_id || "")}</small></div></div>`).join("");
    status.textContent = data.items.length ? "" : "No recorded calls for this key.";
  } catch(exc) {
    status.textContent = exc.message;
  }
}
$("#keyUsageWindow").onchange = () => showKeyUsage(keyUsageDialog.dataset.keyId);
$("#keyList").addEventListener("click", async (event) => {
  const usage = event.target.closest("[data-key-usage]");
  if (usage) return showKeyUsage(usage.dataset.keyUsage);
  const removal = event.target.closest("[data-remove-router-key]");
  const button = removal || event.target.closest("[data-revoke-router-key]");
  if (!button || !confirm(removal ? "Remove this inactive key from the list?" : "Revoke this key now? Clients using it will stop working.")) return;
  button.disabled = true;
  try {
    const id = removal ? button.dataset.removeRouterKey : button.dataset.revokeRouterKey;
    await api(scopedPath(`/api/v15/router-keys/${id}` + (removal ? "?remove=true" : "")), {method:"DELETE"});
    const keys = await api(scopedPath("/api/v15/router-keys")); state.keys = keys.items || []; renderPrivate(); toast(removal ? "Inactive key removed." : "Key revoked.");
  } catch (exc) { toast(exc.message, true); button.disabled = false; }
});
$("#keyAccessForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const error = $(".formerror", form);
  error.textContent = "";
  const password = form.elements.reauth_password.value;
  try {
    let data;
    if (state.keyAction === "replace") {
      data = await api("/api/v15/router-keys/rotate", {
        method: "POST",
        body: scopedBody({password}),
      });
    } else {
      data = await api("/api/v15/router-keys/reveal", {
        method: "POST",
        body: {password, key_id:state.revealKeyId},
      });
    }
    form.reset();
    $("#keyDialog").close();
    showKeyOutput(data.router_key, state.keyAction === "replace" ? "New API key" : $("#keyPicker").selectedOptions[0]?.textContent || "API key");
    const keys = await api(scopedPath("/api/v15/router-keys"));
    state.keys = keys.items || [];
    renderPrivate();
    toast(state.keyAction === "replace" ? "API key replaced" : "API key displayed");
  } catch (exc) {
    error.textContent = exc.message;
    form.elements.reauth_password.value = "";
    form.elements.reauth_password.focus();
  }
});
$("#copyKey").addEventListener("click", () => copyText($("#keyReveal code").textContent));
$("#hideKey").addEventListener("click", clearKeyOutput);
$("#askInternalAI").addEventListener("click", () => {
  const dialog = $("#internalAssistantDialog");
  const panel = $(".pagepanel.active [data-work-panel].active")?.dataset.workPanel;
  state.assistantPage = {page:state.activePage, panel:panel || "", owner_id:selectedOwnerId()};
  if (keyUsageDialog.open) state.assistantPage.key_id = keyUsageDialog.dataset.keyId;
  $("#assistantPage").textContent = [state.assistantPage.page,state.assistantPage.panel].filter(Boolean).join(" / ");
  if (!dialog.open) dialog.showModal();
  $("#assistantForm [name=message]").focus();
});
$("#closeAssistant").addEventListener("click", () => $("#internalAssistantDialog").close());
$("#assistantForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const form=event.currentTarget, error=$(".formerror",form), input=form.elements.message;
  const text=input.value.trim(); if(!text) return; error.textContent=""; input.disabled=true;
  state.assistantMessages.push({role:"user",content:text});
  const render=()=>{ $("#assistantMessages").innerHTML=state.assistantMessages.map(item=>`<article class="assistant-message ${item.role}"><b>${item.role==="user"?"You":"Router AI"}</b><div>${esc(item.content)}</div></article>`).join(""); $("#assistantMessages").scrollTop=$("#assistantMessages").scrollHeight; };
  render(); input.value="";
  try {
    const owner=state.user?.id;
    const task=window.TankTasks?.begin("Ask the router",{page:"workspace",tab:"repair-sessions"});
    let result;
    try {
      const repair=!!document.querySelector("#assistantRepairMode")?.checked;
      const job=await api("/api/v15/admin/maintenance/sessions",{method:"POST",taskLabel:false,body:{message:text,conversation_id:state.assistantConversationId,repair_enabled:repair,include_system:form.elements.include_system.checked,ui_context:state.assistantPage||{}}});
      state.assistantConversationId=job.conversation_id;
      task?.attachSession(job.conversation_id);
      for(let i=0;i<240;i++){
        await new Promise(resolve=>setTimeout(resolve,2000));
        if(state.user?.id!==owner)return;
        let current;
        try{current=await api("/api/v15/admin/maintenance/conversations?id="+encodeURIComponent(job.conversation_id));}
        catch{task?.progress("Waiting to reconnect");continue;}
        if(current.run?.id!==job.id){task?.complete("Open saved conversation");return;}
        task?.progress(current.run.phase);
        if(current.run.status==="running"){error.textContent=current.run.phase;continue;}
        if(current.run.status!=="complete")throw Error(current.run.phase||"Assistant failed");
        task?.complete("Answer saved");error.textContent="";
        if(state.assistantConversationId!==job.conversation_id)return;
        result={answer:current.messages.filter(m=>m.role==="assistant").at(-1)?.content,conversation_id:job.conversation_id};break;
      }
      if(!result)throw Error("Check the saved conversation in Workspace → Repair sessions.");
    }catch(e){task?.fail(e.message);throw e;}
    state.assistantConversationId=result.conversation_id||state.assistantConversationId;
    state.assistantMessages.push({role:"assistant",content:result.answer||"The helper returned an empty response."}); render();
  } catch(exc) { state.assistantMessages.push({role:"assistant",content:`Request failed: ${exc.message}`}); render(); error.textContent=exc.message; }
  finally { input.disabled=false; input.focus(); }
});
$("#adminScope").addEventListener("change", async (event) => {
  state.scopeUserId = Number(event.target.value);
  state.accounts=[];state.profiles=[];state.modelRouters=[];state.catalog=[];state.learnedRoutes=[];
  state.playgroundProfileId="";$("#playgroundForm").reset();delete $("#playgroundForm").dataset.loadedSelection;
  $("#playgroundResult").replaceChildren();$("#playgroundReview").replaceChildren();
  $("#quickCloud").reset();$("#deskSearch").value="";$("#deskKey").value="";
  ++catalogDrawSequence;$("#cloudDiscoveredModels").replaceChildren();
  $("#cloudModelConnection").replaceChildren();$("#playgroundModelCatalog").replaceChildren();
  ++groupEpoch; ++accessVersion;
  groupDialog.close(); modelAccessDialog.close();
  state.keys = [];
  renderKeys();
  resetForm($("#accountForm"));
  resetForm($("#profileForm"));
  clearKeyOutput();
  state.assistantConversationId=null;state.assistantMessages=[];$("#assistantMessages").replaceChildren();
  $("#modelRouterForm").reset();$("#modelRouterForm").elements.id.value="";
  renderPrivate();renderModelHub();
  await loadPrivateData(false);
  await loadModelCatalog();
  if(state.activePage==="cloud")scheduleCloudDiscovery();
  toast(`Managing ${selectedOwner()?.username || "selected account"}`);
});
$("#reloadModules").addEventListener("click", async () => { const data = await api("/api/v15/admin/modules/reload", {method: "POST", body: {}}); toast(`Reloaded ${data.changed.length} module(s)`); });
$("#restartRuntime").addEventListener("click", async () => { if (!confirm("Restart the proxy runtime now? Active requests may be interrupted.")) return; await api("/api/v15/admin/runtime/restart", {method: "POST", body: {}}); toast("Runtime restart requested"); });
$("#deleteModule").addEventListener("click", async () => { const form = $("#moduleForm"); if (!form.elements.path.value || !confirm("Delete this managed module file?")) return; await api(`/api/v15/admin/modules/file?area=${encodeURIComponent(form.elements.area.value)}&path=${encodeURIComponent(form.elements.path.value)}`, {method: "DELETE"}); resetForm(form); await loadAdminData(); toast("Module deleted"); });
async function refreshAuditViews() {
  const outcome = encodeURIComponent(state.auditOutcome || "");
  const days = encodeURIComponent(state.auditDays || "7");
  const [audit, apiRequests, auditEvents] = await Promise.all([
    api(`/api/v15/admin/audit?kind=login&outcome=${outcome}&limit=250`),
    api(`/api/v15/admin/api-requests?outcome=${outcome}&days=${days}&limit=500`),
    api(`/api/v15/admin/audit?kind=events&outcome=${outcome}&limit=250`),
  ]);
  state.audit = audit.items || [];
  state.apiRequests = apiRequests.items || [];
  state.auditEvents = auditEvents.items || [];
  renderAudit(state.audit, state.apiRequests, state.auditEvents);
}
$("#refreshAudit").addEventListener("click", refreshAuditViews);
$("#auditOutcome").addEventListener("change", async (event) => {
  state.auditOutcome = event.target.value;
  await refreshAuditViews();
});
$("#auditDays").addEventListener("change", async (event) => {
  state.auditDays = event.target.value;
  await refreshAuditViews();
});
$("#closeDialog").addEventListener("click", () => $("#detailDialog").close());
$("#closeAuthDialog").addEventListener("click", () => $("#authDialog").close());
$("#closeKeyDialog").addEventListener("click", () => $("#keyDialog").close());

initializeTheme();
setSidebarOpen(!matchMedia("(max-width: 900px)").matches);
renderGuide();
switchPage("status", false);
Promise.all([loadStatus(), loadQueryReference(), restoreSession()]).catch((error) => toast(error.message, true));
setInterval(() => { if (!document.hidden) loadStatus(false); }, 20000);

const cloudCaps = {"chat":"Chat Completions","responses":"Responses","completions":"Completions","embeddings":"Embeddings","images.generate":"Image generation","images.edit":"Image edits","video.generate":"Video generation","video.edit":"Video edits","audio.speech":"Speech","audio.transcribe":"Transcription","audio.translate":"Audio translation","decisions":"Decisions"};
const updateTestFields=TankStudio.init(cloudCaps);
function renderCloudChoices(){
  const quick=$("#quickCloud"), pair=$("#pairedMedia");
  const cloud = state.providers.find(provider => provider.enabled !== false && provider.slug === "cloud");
  quick.elements.provider.replaceChildren(new Option("OpenAI-compatible cloud",String(cloud?.id || "")));
  quick.querySelector("button").disabled=!cloud || state.user?.role==="viewer";
  pair.querySelector("button").disabled=state.user?.role==="viewer";
  const prefix=pair.elements.kind.value==="Video"?"video":"images";
  for(const mode of ["generate","edit"]){
    const cap=prefix+"."+mode, select=pair.elements[mode], previous=select.value;
    select.replaceChildren(new Option("Select a saved or learned route",""));
    for(const p of state.profiles.filter(x=>x.enabled && x.capability===cap)){
      select.add(new Option(p.public_id+" · "+p.provider_slug,"p:"+p.id));
    }
    for(const [i,r] of (state.learnedRoutes||[]).entries()){
      if(r.capability!==cap)continue;
      for(const account of state.accounts.filter(x=>x.enabled && x.provider_slug===r.provider)){
        select.add(new Option((r.model||r.provider_model||r.alias)+" · "+account.label+" (learned)","l:"+i+":"+account.id));
      }
    }
    if (Array.from(select.options).some(option => option.value === previous)) select.value=previous;
  }
}
$("#pairedMedia [name=kind]").onchange=renderCloudChoices;
$("#quickCloud").onsubmit=async event=>{
  event.preventDefault();const f=event.currentTarget, status=f.querySelector("[role=status]"), btn=f.querySelector("button");btn.disabled=true;
  try{
    status.textContent="Saving connection…";
    const acc=await api("/api/v15/provider-accounts",{method:"POST",body:scopedBody({provider_id:Number(f.elements.provider.value),label:f.elements.label.value.trim(),secret:f.elements.secret.value,config:f.elements.host.value?{base_url:f.elements.host.value.trim()}:{},enabled:true})});
    f.elements.secret.value="";await loadPrivateData(false);status.textContent="Connection saved.";openCloudCatalog(acc.id);
  }catch(e){status.textContent=e.message;}finally{btn.disabled=false;}
};
$("#pairedMedia").onsubmit=async event=>{
  event.preventDefault();const f=event.currentTarget,status=f.querySelector("[role=status]"),btn=f.querySelector("button"), alias=f.elements.alias.value.trim();btn.disabled=true;
  try{
    if([...state.profiles,...state.modelRouters].some(x=>x.public_id.toLowerCase()===alias.toLowerCase()))throw Error("Choose a unique client model name.");
    const bindings={},prefix=f.elements.kind.value==="Video"?"video":"images";
    for(const mode of ["generate","edit"]){
      const [source,id,account]=f.elements[mode].value.split(":"),cap=prefix+"."+mode;
      let profileId=Number(id);
      if(source==="l"){
        const r=state.learnedRoutes[Number(id)], model=r.model||r.provider_model||r.alias;
        const existing=state.profiles.find(p=>p.provider_account_id===Number(account)&&p.provider_model===model&&p.capability===cap&&p.enabled);
        const p=existing || await api("/api/v15/model-profiles",{method:"POST",body:scopedBody({provider_account_id:Number(account),public_id:"learned-"+account+"-"+cap+"-"+model,provider_model:model,capability:cap,image_key:r.query_patterns?.[0]?.image_key||"",provider_params:r.query_patterns?.[0]?.provider_params||{},query_controls:r.query_patterns?.[0]?.controls||{},enabled:true})});
        profileId=p.id;
      }
      bindings[cap]=[profileId];
    }
    await api("/api/v15/model-routers",{method:"POST",body:scopedBody({public_id:alias,bindings,enabled:true,cloud_exposed:true})});
    status.textContent=alias+" saved for generation and editing.";await loadPrivateData(false);
  }catch(e){status.textContent=e.message;await loadPrivateData(false);}finally{btn.disabled=false;}
};
document.addEventListener("click",event=>{const b=event.target.closest("[data-discover-account]");if(b)openCloudCatalog(b.dataset.discoverAccount);});
function catalogRouteChoices(model, modelsById, account) {
  const found=new Map();
  const caps=model.capabilities?.length?model.capabilities:[model.capability];
  for(const cap of caps){
    if(cloudCaps[cap])found.set(cap,{model:model.id,fields:model.image_fields || [],vision:model.vision});
  }
  if(account?.provider_slug==="wavespeed"){
    const siblingId=model.id.endsWith("/edit")?model.id.slice(0,-5):model.id+"/edit";
    const sibling=modelsById.get(siblingId);
    const cap=model.id.endsWith("/edit")?"images.generate":"images.edit";
    const declared=sibling?.capabilities || (sibling?.capability?[sibling.capability]:[]);
    if(sibling && declared.includes(cap))found.set(cap,{model:sibling.id,fields:sibling.image_fields || []});
  }
  return found;
}

async function openCloudCatalog(accountId, cachedModels = null, focusModelId = "") {
  const dialog = document.createElement("dialog");
  dialog.className = "formdialog catalog-dialog";
  dialog.setAttribute("aria-labelledby","catalogDialogTitle");
  dialog.innerHTML = '<header class="catalog-header"><div class="dialog-head"><h2 id="catalogDialogTitle">Upstream models</h2><button type="button" class="secondary" data-close>Close</button></div>'
    + '<label>Provider connection<select data-catalog-account aria-label="Provider connection"></select></label>'
    + '<div class="catalog-toolbar"><input type="search" aria-label="Search models" placeholder="Find a model"><select data-capability-filter aria-label="Filter capability"></select></div>' 
    + '<p class="catalog-count" role="status"></p></header><div class="catalog-results"></div>'
    + '<footer class="catalog-footer"><button type="button" class="secondary" data-prev>Previous</button><button type="button" class="secondary" data-next>Next</button>'
    + '<span data-selection-status role="status"></span><button type="button" data-combine disabled>Combine selected</button><button type="button" data-save disabled>Save selected routes</button></footer>';
  document.body.append(dialog);
  dialog.showModal();
  dialog.addEventListener("close",() => dialog.remove(),{once:true});
  const el = selector => dialog.querySelector(selector);
  const search=el("input"),group=el("[data-capability-filter]"),list=el(".catalog-results");
  const accounts=state.accounts.filter(row=>row.enabled);
  const connection=el("[data-catalog-account]");
  fillConnectionPicker(connection,accounts);connection.value=String(accountId);
  connection.onchange=()=>{
    const chosen=connection.value;
    if(!chosen || chosen===String(accountId))return;
    dialog.close();openCloudCatalog(chosen);
  };
  const owner = selectedOwnerId(), account = state.accounts.find(row => String(row.id) === String(accountId));
  const save = el("[data-save]"), selectionStatus = el("[data-selection-status]");
  const drafts = new Map();
  const fieldsCache = new Map();
  let models = [], modelsById = new Map(), page = 0, busy = false;
  const pageSize = 12;
  el("[data-close]").onclick = () => dialog.close();
  group.add(new Option("All capabilities",""));
  for (const [cap,label] of Object.entries(cloudCaps)) group.add(new Option(label,cap));

  const selectedRoutes = () => [...drafts.values()].flatMap(draft => [...draft.selected].map(cap => ({
    public_id: draft.alias.trim(),
    provider_model: draft.choices.get(cap).model,
    capability: cap,
    image_key: draft.imageKey[cap] || "",
    vision: draft.choices.get(cap).vision,
  })));
  function updateCount() {
    const count = selectedRoutes().length;
    el("[data-combine]").disabled=busy||!count;
    save.disabled = busy || !count;
    selectionStatus.textContent = count ? count + " capabilities selected" : "";
  }
  function draftFor(model) {
    if (drafts.has(model.id)) return drafts.get(model.id);
    const choices = catalogRouteChoices(model,modelsById,account);
    const existing = state.profiles.filter(profile => String(profile.provider_account_id) === String(accountId)
      && profile.provider_model === model.id);
    const draft = {choices, alias: existing[0]?.public_id || model.id.replace(/\/edit$/i, ""), selected:new Set(), imageKey:{}};
    const detected = model.capabilities?.length ? model.capabilities : [model.capability];
    if (focusModelId === model.id) detected.filter(cap => choices.has(cap)).forEach(cap => draft.selected.add(cap));
    for (const profile of existing) {
      if (profile.image_key) draft.imageKey[profile.capability] = profile.image_key;
    }
    drafts.set(model.id,draft);
    return draft;
  }

  function editField(card,draft,cap,choice) {
    const wrapper = document.createElement("div");
    wrapper.className = "catalog-image-field";
    const label = document.createElement("label");
    label.textContent = "Provider image field";
    const input = document.createElement("input");
    input.type = "text";
    input.value = draft.imageKey[cap] || "";
    input.placeholder = "Detect from schema";
    input.maxLength = 128;
    const options = document.createElement("datalist");
    options.id = "catalog-fields-" + Math.random().toString(36).slice(2);
    input.setAttribute("list",options.id);
    const status = document.createElement("small");
    status.setAttribute("role","status");
    const load = document.createElement("button");
    load.type = "button";
    load.className = "secondary";
    load.textContent = "Load schema";
    label.append(input);
    wrapper.append(label,options,load,status);
    wrapper.hidden = !draft.selected.has(cap);
    const present = fields => options.replaceChildren(...fields.map(field=>new Option(field,field)));
    input.oninput = () => draft.imageKey[cap] = input.value;
    present(choice.fields);
    async function detect(refresh = false) {
      load.disabled = true;
      status.textContent = "Checking provider schema…";
      try {
        if (refresh || !fieldsCache.has(choice.model)) {
          const query = new URLSearchParams({model:choice.model,capability:cap,refresh:String(refresh)});
          const request = api(scopedPath("/api/v15/provider-accounts/"+accountId+"/model-fields?"+query))
            .catch(error => { fieldsCache.delete(choice.model); throw error; });
          fieldsCache.set(choice.model,request);
        }
        const result = await fieldsCache.get(choice.model);
        const fields = result.image_fields || [];
        present(fields);
        if (fields.length === 1 && !draft.imageKey[cap]) input.value = draft.imageKey[cap] = fields[0];
        status.textContent = fields.length ? "Available: " + fields.join(", ")
          : "No image field was published. Enter the provider’s field if you know it.";
      } catch(error) {
        status.textContent = error.message;
      } finally {
        load.disabled = false;
      }
    }
    load.onclick = () => detect(true);
    wrapper.addEventListener("tank-edit-selected",() => {
      wrapper.hidden = !draft.selected.has(cap);
      if (!wrapper.hidden) {
        if (choice.fields.length === 1 && !draft.imageKey[cap]) input.value = draft.imageKey[cap] = choice.fields[0];
        if (!draft.imageKey[cap]) detect();
      }
    });
    if (!wrapper.hidden) wrapper.dispatchEvent(new Event("tank-edit-selected"));
    card.append(wrapper);
    return wrapper;
  }

  function draw() {
    const term = search.value.trim().toLowerCase();
    const filter = group.value;
    const filtered = models.filter(model => model.id.toLowerCase().includes(term)
      && (!filter || catalogRouteChoices(model,modelsById,account).has(filter)));
    const pages = Math.max(1, Math.ceil(filtered.length/pageSize));
    page = Math.max(0,Math.min(page,pages-1));
    list.replaceChildren();
    for (const model of filtered.slice(page*pageSize,(page+1)*pageSize)) {
      const draft = draftFor(model);
      const card = document.createElement("article");
      card.className = "catalog-route-card";
      const header = document.createElement("div");
      header.className = "catalog-route-title";
      const name = document.createElement("strong");
      name.textContent = model.id;
      const alias = document.createElement("label");
      alias.textContent = "Client model name";
      const aliasInput = document.createElement("input");
      aliasInput.type = "text";
      aliasInput.value = draft.alias;
      aliasInput.maxLength = 240;
      aliasInput.oninput = () => draft.alias = aliasInput.value;
      alias.append(aliasInput);
      header.append(name,alias);
      const choices = document.createElement("fieldset");
      choices.className = "catalog-capabilities";
      const evidence=document.createElement("p");
      evidence.className="formhint catalog-route-state";
      const details=[model.source || "Provider catalog",model.vision===true?"Vision supported":
        model.vision===false?"Text only":"Vision unverified"];
      evidence.textContent=details.join(" · ");
      card.append(header,evidence);
      const legend = document.createElement("legend");
      legend.textContent = "Available capabilities";
      choices.append(legend);
      if(draft.choices.size){
        card.append(choices);
        const compose=document.createElement("button");
        compose.type="button";compose.className="secondary";compose.textContent="Use in combined model";
        compose.onclick=()=>{
          const source=Object.fromEntries([...draft.choices].map(([cap,choice])=>[cap,{
            account:accountId,model:choice.model,image_key:draft.imageKey[cap] || (choice.fields.length===1?choice.fields[0]:""),
          }]));
          if(model.vision===true && (draft.choices.has("chat") || draft.choices.has("responses")))
            source.vision={account:accountId,model:model.id,native_capability:draft.choices.has("chat")?"chat":"responses"};
          dialog.close();
          window.TankCombined.open({alias:draft.alias,source});
        };
        card.append(compose);
      }
      for(const [cap,choice] of draft.choices){
        const title=cloudCaps[cap];
        const label = document.createElement("label");
        label.className = "catalog-capability";
        const check = document.createElement("input");
        check.type = "checkbox";
        check.disabled = !choice || state.user?.role === "viewer";
        check.checked = draft.selected.has(cap);
        label.append(check,document.createTextNode(title));
        if (!choice) label.classList.add("unsupported");
        if (choice && choice.model !== model.id) label.title = "Routes to " + choice.model;
        choices.append(label);
        const field = choice && /\.edit$/.test(cap) ? editField(card,draft,cap,choice) : null;
        check.onchange = () => {
          if (check.checked) draft.selected.add(cap); else draft.selected.delete(cap);
          field?.dispatchEvent(new Event("tank-edit-selected"));
          updateCount();
        };
      }
      if (![...draft.choices.keys()].length) {
        const help = document.createElement("p");
        help.textContent = "The upstream did not publish supported capabilities.";
        const manual=document.createElement("button");
        manual.type="button";manual.className="secondary";manual.textContent="Configure this model";
        manual.onclick=()=>{
          dialog.close();switchPage("cloud");$("#page-cloud [data-panel=profiles]").click();
          const form=$("#profileForm");
          resetForm(form);
          form.elements.provider_account_id.value=accountId;
          form.elements.provider_model.value=model.id;
          form.elements.public_id.value=model.id;
          $("#cloudProfileDialog").showModal();
        };
        card.append(help,manual);
      }
      list.append(card);
    }
    if(!filtered.length){
      list.textContent="No catalog entries match this search.";
      if(search.value.trim()){
        const typed=search.value.trim();
        const exact=document.createElement("button");
        exact.type="button";exact.className="secondary";exact.textContent="Look up exact model ID";
        exact.onclick=async()=>{
          try{
            const row=await api(scopedPath("/api/v15/provider-accounts/"+accountId+"/lookup-model?model="+encodeURIComponent(typed)));
            modelsById.set(row.id,row);
            models=[row,...models.filter(model=>model.id!==row.id)];
            drafts.delete(row.id);if(group.value && !(row.capabilities||[]).includes(group.value))group.value="";
            draw();
          }catch(error){selectionStatus.textContent=error.message;}
        };
        const compose=document.createElement("button");
        compose.type="button";compose.className="secondary";compose.textContent="Choose endpoint sources";
        compose.onclick=()=>{
          dialog.close();
          window.TankCombined.open({alias:typed,source:filter?{[filter]:{account:accountId,model:typed}}:{}});
        };
        list.append(exact,compose);
      }
    }
    el("[data-prev]").disabled = page === 0;
    el("[data-next]").disabled = page+1 >= pages;
    el(".catalog-count").textContent = filtered.length + " models · Page " + (page+1) + " of " + pages;
    updateCount();
  }
  search.oninput = group.onchange = () => { page=0; draw(); };
  el("[data-prev]").onclick = () => { page--; draw(); list.scrollTop=0; };
  el("[data-next]").onclick = () => { page++; draw(); list.scrollTop=0; };
  el("[data-combine]").onclick=()=>{
    const source={};
    for(const r of selectedRoutes())(source[r.capability]??=[]).push({account:accountId,model:r.provider_model,image_key:r.image_key});
    dialog.close();window.TankCombined.open({source});
  };
  search.value = focusModelId;
  el(".catalog-count").textContent = "Loading models…";
  try {
    models = cachedModels || await connectionModels(accountId);
    modelsById = new Map(models.map(model => [model.id,model]));
    draw();
  } catch(error) {
    el(".catalog-count").textContent = error.message;
    return;
  }
  save.onclick = async () => {
    const routes = selectedRoutes();
    busy = true;
    updateCount();
    selectionStatus.textContent = "Verifying the connection and saving models…";
    try {
      const result = await api("/api/v15/provider-accounts/"+accountId+"/import-models",
        {method:"POST",body:{user_id:owner,routes,verify:true},taskLabel:"Save and verify discovered models"});
      await loadPrivateData(false);
      await loadModelCatalog().catch(()=>{});
      dialog.close();
      const ids=new Set(routes.map(r=>r.public_id));
      const added=Desk.models().filter(m=>ids.has(m.id));
      if(added.length===1)Desk.links(added[0],result.verification?.message);
      else {$("#deskSearch").value="";$("#deskType").value="";$("#deskKey").value="";switchPage("models");Desk.render();}
      toast(result.verification?.message || "Saved selected models");
    } catch(error) {
      selectionStatus.textContent = error.message;
    } finally {
      busy = false;
      save.disabled = !selectedRoutes().length;
    }
  };
}

const globalPanel = $("#globalCatalogPanel");
globalPanel.addEventListener("toggle", async () => {
  if (!globalPanel.open) return;
  const status = globalPanel.querySelector("[role=status]"), list = globalPanel.querySelector(".catalog-options");
  const save = globalPanel.querySelector(":scope > button"), search = globalPanel.querySelector("input");
  list.replaceChildren(); save.disabled = true; status.textContent = "Loading models and voices…";
  try {
    const catalog = await api("/api/v15/admin/global-catalog");
    const hidden = new Set(catalog.hidden), changes = {}, items = new Map();
    for (const item of [...catalog.hidden.map(id => ({id})),...catalog.items,...state.catalog]) items.set(item.id,item);
    const draw = () => {
      list.replaceChildren();
      for (const [id,item] of items) {
        const label = item.name && item.name !== id ? item.name + " · " + id : id;
        if (!label.toLowerCase().includes(search.value.toLowerCase())) continue;
        const row = document.createElement("label"), box = document.createElement("input");
        row.className = "checkline"; box.type = "checkbox"; box.checked = changes[id] ?? !hidden.has(id);
        box.onchange = () => { changes[id] = box.checked; };
        row.append(box,document.createTextNode(label)); list.append(row);
      }
    };
    draw(); search.oninput = draw; save.disabled = false; status.textContent = catalog.warning || "";
    save.onclick = async () => {
      save.disabled = true; status.textContent = "Saving…";
      try {
        await api("/api/v15/admin/global-catalog",{method:"POST",body:{changes}});
        await loadModelCatalog(); status.textContent = "Global discovery settings saved.";
      } catch(e) {status.textContent = e.message;} finally {save.disabled=false;}
    };
  } catch(e) {status.textContent = e.message;}
});

const cloudCatalogCache = new Map();
function connectionModels(account, own = false, refresh = false) {
  const owner = own ? Number(state.user.id) : selectedOwnerId();
  const key = owner + ":" + account;
  if (refresh) cloudCatalogCache.delete(key);
  if (!cloudCatalogCache.has(key)) {
    const path = "/api/v15/provider-accounts/" + encodeURIComponent(account) + "/models";
    const request = api(own ? path : scopedPath(path)).then(data => data.items || []);
    cloudCatalogCache.set(key,request);
    request.catch(() => { if (cloudCatalogCache.get(key) === request) cloudCatalogCache.delete(key); });
  }
  return cloudCatalogCache.get(key);
}

function fillConnectionPicker(picker, accounts) {
  const previous = picker.value;
  picker.replaceChildren(...accounts.map(account => new Option(account.label + " · " + account.provider_name, String(account.id))));
  if (accounts.some(account => String(account.id) === previous)) picker.value = previous;
}

let catalogDrawSequence = 0;
function scheduleCloudDiscovery(refresh = false) {
  const picker = $("#cloudModelConnection"), list = $("#cloudDiscoveredModels"), status = $("#cloudDiscoveryStatus");
  const accounts = state.accounts.filter(account => account.enabled);
  fillConnectionPicker(picker,accounts);
  const tank = $("#tankDiscoveredModels");
  const search = $("#cloudModelSearch");
  tank.replaceChildren(...state.catalog.slice(0,40).map(model => {
    const row = document.createElement("li"); row.textContent = model.id; return row;
  }));
  const current = ++catalogDrawSequence;
  list.replaceChildren();
  search.oninput = null;
  $("#cloudModelBrowse").disabled = true;
  $("#cloudModelRefresh").disabled = !picker.value;
  if (!picker.value) { status.textContent = "Save a connection to discover its models."; return; }
  const id = picker.value;
  status.textContent = "Discovering models…";
  connectionModels(id,false,refresh).then(models => {
    if (current !== catalogDrawSequence) return;
    const render = () => {
      const query = search.value.trim().toLowerCase();
      const filtered = models.filter(model => model.id.toLowerCase().includes(query));
      list.replaceChildren(...filtered.map(model => {
        const row = document.createElement("li"), button = document.createElement("button");
        button.type = "button";
        button.className = "secondary catalog-item";
        button.textContent = model.id;
        button.title = "Review and add model";
        button.onclick = () => openCloudCatalog(id,models,model.id);
        row.append(button);
        const caps=(model.capabilities||[model.capability]).filter(c=>PLAYGROUND_DEFAULTS[c]);
        if(model.vision&&!caps.includes("vision"))caps.push("vision");
        if(caps.length&&state.user.role!=="viewer"){
          const build=document.createElement("button");build.type="button";build.textContent="Build with this model";
          build.onclick=()=>TankCombined.open({source:Object.fromEntries(caps.map(c=>[c,{account:id,model:model.id}]))});
          row.append(build);
        }
        return row;
      }));
      status.textContent = filtered.length + " of " + models.length + " models";
    };
    search.oninput = render;
    render();
    $("#cloudModelBrowse").disabled = !models.length || state.user?.role === "viewer";
    $("#cloudModelBrowse").onclick = () => openCloudCatalog(id,models);
  }).catch(error => { if (current === catalogDrawSequence) status.textContent = error.message; });
}
$("#cloudModelConnection").onchange = () => scheduleCloudDiscovery();
$("#cloudModelRefresh").onclick = () => scheduleCloudDiscovery(true);

const llmForm = $("#llmForm");
const llmFields = llmForm.elements;
const llmSave = $("button[type=submit]", llmForm);
const llmMessage = $(".formerror", llmForm);
const llmRefresh = $("#llmManualDiscover");
const llmCatalogStatus = $("#llmManualDiscoveryStatus");
let llmCatalogRequest = 0;
let llmLoadRequest = 0;
let llmSavedManual = {};
let llmEndpoint = "";

function setInlineStatus(element, message) {
  element.textContent = message;
  element.hidden = !message;
}

function llmModelId() {
  const value = llmFields.catalog.value;
  return value.startsWith("id:") ? value.slice(3) : llmFields.model.value.trim();
}

function showLlmCatalog(choices, preferred = "") {
  const catalog = llmFields.catalog;
  catalog.replaceChildren(new Option("Choose a model", ""));
  for (const model of choices) catalog.add(new Option(model.id, "id:" + model.id));
  catalog.add(new Option("Enter model ID…", "manual"));
  llmFields.model.value = preferred;
  catalog.value = choices.some(model => model.id === preferred)
    ? "id:" + preferred
    : (preferred || !choices.length ? "manual" : "");
  $("#llmCustomModel").hidden = catalog.value !== "manual";
}

async function discoverLlmModels() {
  const request = ++llmCatalogRequest;
  const base = llmFields.base_url.value.trim().replace(/\/+$/, "");
  const key = llmFields.secret.value;
  const changed = base !== llmEndpoint;
  const preferred = changed ? "" : llmModelId();
  llmEndpoint = base;
  llmRefresh.disabled = !base;
  llmFields.secret.placeholder = llmSavedManual.has_secret && base === llmSavedManual.base_url
    ? "Saved key" : "Optional";
  if (changed) showLlmCatalog([], preferred);
  if (!base || !llmFields.base_url.checkValidity()) {
    setInlineStatus(llmCatalogStatus, base ? "Enter a valid API base URL." : "");
    return;
  }
  llmRefresh.disabled = true;
  setInlineStatus(llmCatalogStatus, "Loading models…");
  try {
    const data = await api("/api/v15/admin/internal-llm/models", {method:"POST", body:{base_url:base, secret:key}});
    if (request !== llmCatalogRequest) return;
    const models = (data.items || []).filter(item => !item.capability || ["chat", "responses"].includes(item.capability));
    showLlmCatalog(models, llmModelId());
    setInlineStatus(llmCatalogStatus, models.length ? models.length + (models.length === 1 ? " model available" : " models available") : "This endpoint returned no text models. Enter a model ID.");
  } catch (error) {
    if (request !== llmCatalogRequest) return;
    showLlmCatalog([], llmModelId());
    setInlineStatus(llmCatalogStatus, error.message + " You can enter a model ID.");
  } finally {
    if (request === llmCatalogRequest) llmRefresh.disabled = false;
  }
}

function showLlmSource() {
  const manual = llmFields.source.value === "manual";
  $("#llmSaved").hidden = manual;
  $("#llmManual").hidden = !manual;
  $("#llmApiStyle").hidden = !manual;
  llmFields.base_url.disabled = !manual;
  if (manual) {
    discoverLlmModels();
  } else {
    ++llmCatalogRequest;
  }
}

async function loadHelperDiscovery() {
  if (state.user?.role !== "admin") return;
  const request = ++llmLoadRequest;
  llmSave.disabled = true;
  setInlineStatus(llmMessage, "");
  try {
    const [data, profiles] = await Promise.all([
      api("/api/v15/admin/internal-llm"), api("/api/v15/model-profiles")
    ]);
    if (request !== llmLoadRequest) return;
    const saved = profiles.items.filter(profile => profile.enabled && ["chat", "responses"].includes(profile.capability));
    llmFields.profile_id.replaceChildren(new Option("Choose a model", ""));
    for (const profile of saved) {
      const label = profile.display_name || profile.public_id;
      llmFields.profile_id.add(new Option(label + " · " + profile.provider_model, String(profile.id)));
    }
    const selected = saved.some(profile => String(profile.id) === String(data.profile_id));
    llmFields.profile_id.value = selected ? String(data.profile_id) : "";
    setInlineStatus($("#llmSavedStatus"), !saved.length ? "Save a chat model in Cloud Routing or use a manual endpoint." :
      (data.profile_id && !selected ? "The saved model is unavailable. Choose a model." : ""));
    llmSavedManual = data.manual || {};
    llmEndpoint = llmSavedManual.base_url || "";
    llmFields.base_url.value = llmEndpoint;
    llmFields.secret.value = "";
    llmFields.endpoint_kind.value = llmSavedManual.endpoint_kind || "chat/completions";
    llmFields.system_prompt.value = data.system_prompt || "";
    llmFields.enabled.checked = Boolean(data.enabled);
    showLlmCatalog([], llmSavedManual.model || "");
    llmFields.source.value = data.profile_id || (!llmEndpoint && saved.length) ? "saved" : "manual";
    showLlmSource();
    llmSave.disabled = false;
  } catch (error) {
    if (request === llmLoadRequest) setInlineStatus(llmMessage, error.message);
  }
}

$$('input[name="source"]', llmForm).forEach(input => input.addEventListener("change", showLlmSource));
llmFields.catalog.addEventListener("change", () => {
  $("#llmCustomModel").hidden = llmFields.catalog.value !== "manual";
  if (llmFields.catalog.value === "manual") llmFields.model.focus();
});
for (const field of ["base_url", "secret"]) llmFields[field].addEventListener("change", discoverLlmModels);
llmRefresh.addEventListener("click", discoverLlmModels);

llmForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (llmSave.disabled) return;
  setInlineStatus(llmMessage, "");
  const body = {profile_id: null, enabled: llmFields.enabled.checked, system_prompt: llmFields.system_prompt.value};
  if (llmFields.source.value === "saved") {
    body.profile_id = llmFields.profile_id.value || null;
    if (!body.profile_id) { setInlineStatus(llmMessage, "Choose a saved model."); return; }
  } else {
    body.base_url = llmFields.base_url.value.trim();
    body.model = llmModelId();
    body.endpoint_kind = llmFields.endpoint_kind.value;
    if (llmFields.secret.value) body.secret = llmFields.secret.value;
    if (body.enabled && (!body.base_url || !body.model)) {
      setInlineStatus(llmMessage, "Enter the endpoint and choose a model.");
      return;
    }
  }
  llmSave.disabled = true;
  try {
    const data = await api("/api/v15/admin/internal-llm", {method:"POST", body});
    llmSavedManual = data.manual || {};
    llmFields.secret.value = "";
    if (llmSavedManual.has_secret && llmEndpoint === llmSavedManual.base_url) llmFields.secret.placeholder = "Saved key";
    toast("Internal LLM saved");
  } catch (error) {
    setInlineStatus(llmMessage, error.message);
  } finally {
    llmSave.disabled = false;
  }
});

async function loadNamedTools() {
  const form = $("#toolLibraryForm"), status = $("[role=status]",form), list = $("#namedToolList");
  const templates = $("#toolTemplates");
  const data = await api("/api/v15/tool-library");
  const canEdit = state.user?.role !== "viewer";
  form.hidden = !canEdit;
  templates.hidden = !canEdit;
  $("#toolDraftDetails").hidden = state.user?.role !== "admin";
  form.elements.operation.replaceChildren(...data.operations.map(operation => new Option(operation.label,operation.id)));
  const chatModels=[...new Set([...(state.modelRouters||[]).filter(m=>m.bindings?.chat||m.bindings?.responses),...(state.profiles||[]).filter(m=>["chat","responses"].includes(m.capability))].map(m=>m.public_id))];
  form.elements.llm_model.replaceChildren(new Option("No model call",""),...chatModels.map(m=>new Option(m,m)));
  function showInputs() {
    $("#programOptions").hidden=form.elements.operation.value!=="tool.expression";
    const operation = data.operations.find(item => item.id === form.elements.operation.value);
    const fields = {request_id:"Tank request ID", filename:"Retained filename", key_id:"Tank API key ID"};
    $("#toolInputs").textContent = operation?.fields?.length
      ? "Inputs · " + operation.fields.map(field => fields[field] || field).join(", ")
      : "No inputs needed";
  }
  function fill(tool) {
    form.elements.name.value = tool.name;
    form.elements.operation.value = tool.operation;
    form.elements.description.value = tool.description;
    form.elements.expression.value=tool.expression||"text.strip()";
    form.elements.llm_model.value=tool.llm_model||"";
    showInputs();
    setInlineStatus(status, "");
  }
  templates.replaceChildren();
  for (const operation of data.operations) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.textContent = operation.label;
    button.onclick = () => fill(data.items.find(tool => tool.name === operation.name) || {...operation, operation:operation.id});
    templates.append(button);
  }
  if (templates.firstElementChild && canEdit) templates.firstElementChild.click();
  form.elements.operation.onchange = showInputs;
  list.replaceChildren();
  for (const tool of data.items) {
    const row = document.createElement("div"), title = document.createElement("b"), description = document.createElement("small");
    row.className = "listrow";
    title.textContent = "tank_" + tool.name;
    description.textContent = tool.description;
    row.append(title,description);
    if (canEdit) {
      const edit = document.createElement("button"), remove = document.createElement("button");
      edit.textContent = "Edit";
      remove.textContent = "Remove";
      edit.onclick = () => fill(tool);
      remove.onclick = async () => {
        if (!confirm("Remove " + tool.name + " from your tool library?")) return;
        try { await api("/api/v15/tool-library",{method:"DELETE",body:{name:tool.name}}); await loadNamedTools(); }
        catch (error) { setInlineStatus(status,error.message); }
      };
      row.append(edit,remove);
    }
    list.append(row);
  }
  $("#draftTool").onclick = async event => {
    const button = event.currentTarget, goal = $("#toolDraftGoal").value.trim();
    if (!goal) { setInlineStatus(status,"Describe what the tool should do."); return; }
    button.disabled = true;
    setInlineStatus(status,"Drafting tool…");
    try {
      const proposal = await api("/api/v15/tool-library/draft",{method:"POST",body:{goal}});
      fill(proposal);
      setInlineStatus(status,"Review the draft and save it to add the tool.");
    } catch (error) {
      setInlineStatus(status,error.message);
    } finally {
      button.disabled = false;
    }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const button = $("button[type=submit]",form);
    button.disabled = true;
    try {
      const body = Object.fromEntries(new FormData(form));
      const result = await api("/api/v15/tool-library",{method:"PUT",body});
      await loadNamedTools();
      fill(result.items.find(tool => tool.name === body.name) || body);
      setInlineStatus(status,"Tool saved.");
    } catch (error) {
      setInlineStatus(status,error.message);
    } finally {
      button.disabled = false;
    }
  };
}

$("#releaseCheck")?.addEventListener("click",async event=>{
  const status=$("#releaseStatus");
  event.target.disabled=true;status.textContent="Checking release signature…";
  try{
    const d=await api("/api/v15/admin/updates/check");
    status.textContent="Installed "+d.current+" · Signed release "+d.offered+" · "+d.changed.length+" changes · "+d.removed.length+" removed · "+d.local_edits.length+" local edits. "+d.changed.join(", ");
  }catch(e){status.textContent=e.message}finally{event.target.disabled=false}
});
