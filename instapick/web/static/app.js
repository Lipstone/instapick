// Interface d'annotation instapick : JS natif, sans dépendance ni étape de build.

const $ = (sel) => document.querySelector(sel);
const RETOUCH_KEYS = ["exposure", "contrast", "saturation", "warmth", "sharpen"];
const FORMATS = ["portrait", "square", "landscape", "story"];
const FORMAT_LABELS = { portrait: "Portrait 4:5", square: "Carré 1:1", landscape: "Paysage 1,91:1", story: "Story 9:16" };
const FILTERS = [
  ["all", "Toutes", () => true],
  ["must", "À poster", (p) => p.post === "must"],
  ["never", "À ne pas poster", (p) => p.post === "never"],
  ["annotated", "Annotées", (p) => p.annotated],
  ["unannotated", "Non annotées", (p) => !p.annotated],
  ["posted", "Déjà postées", (p) => p.posted],
];

const state = {
  photos: [],
  filter: "all",
  id: null, // photo ouverte
  detail: null,
  edit: null, // { post, format, focus, retouch (valeurs modifiées), caption, tags, location }
  dirty: false,
  leaveFailed: false, // dernier enregistrement automatique en quittant la fiche en échec
  autoFormat: null,
  cropSeq: 0,
  previewSeq: 0,
};

// ---------- utilitaires ----------

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let body = null;
    try { body = await res.json(); } catch { /* pas de JSON */ }
    const err = new Error(`HTTP ${res.status}`);
    err.status = res.status;
    err.body = body;
    throw err;
  }
  return res;
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

let statusTimer = null;
function showStatus(kind, text, items = [], sticky = false) {
  const box = $("#status");
  const msg = el("div", { class: `msg ${kind}` }, text);
  if (items.length) msg.append(el("ul", {}, ...items.map((t) => el("li", { text: t }))));
  box.replaceChildren(msg);
  clearTimeout(statusTimer);
  if (!sticky) statusTimer = setTimeout(() => box.replaceChildren(), kind === "error" ? 9000 : 4000);
}

function debounce(fn, ms) {
  let t = null;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

const fmtNum = (v) => (Math.round(v * 100) / 100).toString().replace(".", ",");

// ---------- galerie ----------

function visiblePhotos() {
  const pred = FILTERS.find((f) => f[0] === state.filter)[2];
  return state.photos.filter(pred);
}

function renderFilters() {
  const nav = $("#filters");
  nav.replaceChildren(...FILTERS.map(([key, label, pred]) => {
    const n = state.photos.filter(pred).length;
    const b = el("button", { type: "button", "aria-pressed": String(state.filter === key) }, `${label} (${n})`);
    b.addEventListener("click", () => { state.filter = key; renderFilters(); renderGallery(); });
    return b;
  }));
}

function badge(cls, text) { return el("span", { class: `badge ${cls}`, text }); }

function renderGallery() {
  const rows = visiblePhotos();
  const g = $("#gallery");
  if (!rows.length) {
    g.replaceChildren(el("p", { class: "empty", text: state.photos.length ? "Aucune photo dans ce filtre." : "Aucune photo trouvée dans la banque." }));
    return;
  }
  g.replaceChildren(...rows.map((p) => {
    const badges = el("div", { class: "badges" });
    if (p.post === "must") badges.append(badge("must", "À poster"));
    if (p.post === "never") badges.append(badge("never", "À ne pas poster"));
    if (p.annotated) badges.append(badge("annotated", "annotée"));
    if (p.posted) badges.append(badge("posted", "déjà postée"));
    const img = el("img", { src: `/api/photos/${p.id}/thumb`, alt: p.relpath, loading: "lazy" });
    const b = el("button", { type: "button", class: "thumb", title: p.relpath, "data-id": p.id }, img, badges);
    b.addEventListener("click", () => { location.hash = `#/photo/${p.id}`; });
    return b;
  }));
}

async function loadPhotos() {
  state.photos = await (await api("/api/photos")).json();
  renderFilters();
  renderGallery();
}

// ---------- navigation ----------

async function route() {
  const m = location.hash.match(/^#\/photo\/([0-9a-f]+)$/);
  if (state.dirty && state.id && (!m || m[1] !== state.id)) {
    if (state.leaveFailed) {
      // Deuxième tentative de sortie après un échec : on abandonne les modifications.
      state.dirty = false;
    } else if (!(await save({ silent: true, leaving: true }))) {
      // Échec : on reste sur la fiche, sans perdre les modifications.
      state.leaveFailed = true;
      history.replaceState(null, "", `#/photo/${state.id}`);
      return;
    }
  }
  if (m) await openPhoto(m[1]);
  else closeDetail();
}

function closeDetail() {
  state.id = null;
  $("#detail").hidden = true;
  $("#gallery").hidden = false;
  loadPhotos().catch(() => {});
}

function neighbour(delta) {
  const rows = visiblePhotos();
  const i = rows.findIndex((p) => p.id === state.id);
  const target = rows[i + delta];
  if (target) location.hash = `#/photo/${target.id}`;
}

// ---------- fiche photo ----------

async function openPhoto(id) {
  let detail;
  try {
    detail = await (await api(`/api/photos/${id}`)).json();
  } catch (e) {
    showStatus("error", e.status === 404 ? "Photo inconnue." : "Impossible de charger la photo.");
    location.hash = "#/";
    return;
  }
  state.id = id;
  state.detail = detail;
  const a = detail.annotation || {};
  state.edit = {
    post: a.post ?? null,
    format: a.format ?? null,
    focus: a.focus ?? null,
    retouch: { ...(a.retouch || {}) },
    caption: a.caption ?? "",
    tags: (a.tags || []).join(", "),
    location: a.location ?? "",
  };
  state.dirty = false;
  state.leaveFailed = false;
  state.autoFormat = null;

  $("#gallery").hidden = true;
  $("#detail").hidden = false;
  window.scrollTo(0, 0);

  const rows = visiblePhotos();
  const i = rows.findIndex((p) => p.id === id);
  $("#position").textContent = i >= 0 ? `${i + 1} / ${rows.length}` : "";
  $("#title").textContent = detail.relpath;
  $("#prev").disabled = i <= 0;
  $("#next").disabled = i < 0 || i >= rows.length - 1;

  const photo = $("#photo");
  photo.onload = () => refreshCrop();
  photo.src = `/api/photos/${id}/full`;

  renderMeta(detail);
  renderAnalysis(detail.analysis);
  renderControls();
  updateDirty();
  refreshCrop();
  refreshPreview();
}

function renderMeta(d) {
  const m = d.meta;
  const rows = [];
  if (m.taken_at) rows.push(["Date", new Date(m.taken_at).toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" })]);
  if (m.gps) rows.push(["Lieu GPS", `${m.gps[0].toFixed(4)}, ${m.gps[1].toFixed(4)}`]);
  if (m.camera) rows.push(["Appareil", m.camera]);
  if (m.lens) rows.push(["Objectif", m.lens]);
  if (m.focal_mm) rows.push(["Focale", `${fmtNum(m.focal_mm)} mm`]);
  if (m.iso) rows.push(["ISO", String(m.iso)]);
  if (m.rating != null) rows.push(["Note", `${m.rating} / 5`]);
  if (m.keywords && m.keywords.length) rows.push(["Mots-clés", m.keywords.join(", ")]);
  const dl = $("#meta");
  if (!rows.length) { dl.replaceChildren(el("dd", { class: "muted", text: "Aucune métadonnée." })); return; }
  dl.replaceChildren(...rows.flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: v })]));
}

function renderAnalysis(a) {
  const box = $("#analysis");
  if (!a) { box.replaceChildren(el("p", { class: "muted", text: "Pas encore d'analyse pour cette photo." })); return; }
  const parts = [];
  if (a.description) parts.push(el("p", { text: a.description }));
  parts.push(el("p", { class: "muted", text: `Esthétique ${fmtNum(a.aesthetic)}/10 · Instagram ${fmtNum(a.instagram_fit)}/10` + (a.suggested_format ? ` · format conseillé : ${FORMAT_LABELS[a.suggested_format]}` : "") }));
  if (a.issues && a.issues.length) parts.push(el("ul", {}, ...a.issues.map((t) => el("li", { text: t }))));
  if (a.source === "fallback") parts.push(el("p", { class: "muted", text: "Analyse en mode dégradé (sans IA)." }));
  if (a.source === "locale") parts.push(el("p", { class: "muted", text: "Analyse par l'IA locale (Ollama)." }));
  box.replaceChildren(...parts);
}

function renderControls() {
  const e = state.edit;
  for (const b of document.querySelectorAll("#post-buttons button")) {
    b.setAttribute("aria-pressed", String((b.dataset.post || null) === e.post));
  }
  renderFormatButtons();
  renderRetouch();
  $("#caption").value = e.caption;
  $("#tags").value = e.tags;
  $("#location").value = e.location;
}

// Curseurs : valeur modifiée, sinon réglage auto du cadre courant (comme l'aperçu et l'export).
function renderRetouch() {
  const e = state.edit;
  const auto = state.detail.auto_retouch;
  for (const input of document.querySelectorAll("#retouch input[data-key]")) {
    const key = input.dataset.key;
    const modified = key in e.retouch;
    const value = modified ? e.retouch[key] : auto[key];
    if (input.type === "checkbox") input.checked = !!value;
    else {
      input.value = value;
      const label = input.closest("label");
      label.querySelector("output").textContent = fmtNum(Number(value));
      label.classList.toggle("modified", modified);
    }
  }
}

function renderFormatButtons() {
  const shown = state.edit.format ?? null;
  for (const b of document.querySelectorAll("#format-buttons button")) {
    const f = b.dataset.format || null;
    b.setAttribute("aria-pressed", String(f === shown));
    if (!f) b.textContent = state.autoFormat && !shown ? `Auto (${FORMAT_LABELS[state.autoFormat].split(" ")[0]})` : "Auto";
  }
}

function markDirty() { state.dirty = true; state.leaveFailed = false; updateDirty(); }
function updateDirty() { $("#dirty").textContent = state.dirty ? "Modifications non enregistrées" : ""; }

// ---------- cadre de recadrage et aperçu ----------

function cropParams(withRetouch) {
  const e = state.edit;
  const q = new URLSearchParams();
  if (e.format) q.set("format", e.format);
  if (e.focus) { q.set("fx", e.focus[0]); q.set("fy", e.focus[1]); }
  else q.set("nofocus", "true"); // le point retiré l'emporte sur celui enregistré
  if (withRetouch) for (const [k, v] of Object.entries(e.retouch)) q.set(k, String(v));
  return q;
}

async function refreshCrop() {
  if (!state.id) return;
  const seq = ++state.cropSeq;
  let data;
  try {
    data = await (await api(`/api/photos/${state.id}/crop?${cropParams(false)}`)).json();
  } catch { return; }
  if (seq !== state.cropSeq) return;
  if (data.auto_retouch) { state.detail.auto_retouch = data.auto_retouch; renderRetouch(); }
  const photo = $("#photo");
  if (!photo.clientWidth) return;
  if (!state.edit.format) { state.autoFormat = data.format; renderFormatButtons(); }
  const sx = photo.clientWidth / data.width;
  const sy = photo.clientHeight / data.height;
  const [x0, y0, x1, y1] = data.box;
  const f = $("#crop-frame").style;
  f.left = `${x0 * sx}px`; f.top = `${y0 * sy}px`;
  f.width = `${(x1 - x0) * sx}px`; f.height = `${(y1 - y0) * sy}px`;
  $("#preview-info").textContent = FORMAT_LABELS[data.format];
  const dot = $("#focus-dot");
  const focus = state.edit.focus;
  dot.classList.toggle("on", !!focus);
  $("#clear-focus").hidden = !focus;
  if (focus) { dot.style.left = `${(focus[0] * photo.clientWidth - x0 * sx)}px`; dot.style.top = `${(focus[1] * photo.clientHeight - y0 * sy)}px`; }
}

const refreshPreview = debounce(() => {
  if (!state.id) return;
  const seq = ++state.previewSeq;
  const img = $("#preview");
  img.classList.add("loading");
  const probe = new Image();
  const url = `/api/photos/${state.id}/preview?${cropParams(true)}`;
  probe.onload = () => { if (seq === state.previewSeq) { img.src = url; img.classList.remove("loading"); } };
  probe.onerror = () => { if (seq === state.previewSeq) img.classList.remove("loading"); };
  probe.src = url;
}, 300);

function changed() { markDirty(); refreshCrop(); refreshPreview(); }

// ---------- actions d'édition ----------

function setPost(value) {
  state.edit.post = value;
  renderControls();
  markDirty();
}

function setFormat(value) {
  state.edit.format = value;
  renderFormatButtons();
  changed();
}

function setFocusFromClick(ev) {
  const r = $("#photo").getBoundingClientRect();
  const x = Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width));
  const y = Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height));
  state.edit.focus = [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000];
  changed();
}

function clearFocus() {
  state.edit.focus = null;
  $("#clear-focus").hidden = true;
  changed();
}

function onSlider(ev) {
  const input = ev.target;
  const key = input.dataset.key;
  if (input.type === "checkbox") state.edit.retouch[key] = input.checked;
  else {
    state.edit.retouch[key] = Number(input.value);
    const label = input.closest("label");
    label.querySelector("output").textContent = fmtNum(Number(input.value));
    label.classList.add("modified");
  }
  changed();
}

function resetRetouch() {
  state.edit.retouch = {};
  renderControls();
  changed();
}

function buildAnnotation() {
  const e = state.edit;
  const out = {};
  if (e.post) out.post = e.post;
  if (e.format) out.format = e.format;
  if (e.focus) out.focus = e.focus;
  if (Object.keys(e.retouch).length) out.retouch = e.retouch;
  const caption = $("#caption").value.trim();
  if (caption) out.caption = caption;
  const tags = $("#tags").value.split(/[,;\s]+/).map((t) => t.trim()).filter(Boolean);
  if (tags.length) out.tags = tags;
  const place = $("#location").value.trim();
  if (place) out.location = place;
  return out;
}

async function save({ silent = false, leaving = false } = {}) {
  if (!state.id) return true;
  const id = state.id;
  try {
    const res = await api(`/api/photos/${id}/annotation`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildAnnotation()),
    });
    await res.json();
    state.dirty = false;
    updateDirty();
    if (!silent) showStatus("ok", "Annotation enregistrée.");
    return true;
  } catch (e) {
    if (e.status === 422 && e.body) {
      const errors = e.body.errors || [];
      showStatus("error", "Annotation refusée, rien n'a été enregistré :", errors.length ? errors : [JSON.stringify(e.body)]);
    } else {
      showStatus("error", "Échec de l'enregistrement.");
    }
    if (leaving) {
      // En quittant la fiche : on reste dessus pour ne pas perdre les modifications.
      $("#status .msg").append(el("p", { text: "La fiche reste ouverte. Corrigez puis enregistrez, ou quittez à nouveau pour abandonner les modifications." }));
    }
    return false;
  }
}

// ---------- préparer les posts ----------

async function runPipeline(ev) {
  ev.preventDefault();
  const count = Math.max(1, parseInt($("#run-count").value, 10) || 3);
  const no_ai = $("#run-noai").checked;
  if (state.dirty && !(await save({ silent: true }))) return;
  $("#run-go").disabled = true;
  showStatus("info", "Préparation des posts en cours…", [], true);
  try {
    const res = await (await api("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ count, no_ai }),
    })).json();
    const posts = res.posts || [];
    showStatus("ok", posts.length ? `${posts.length} dossier(s) créé(s) :` : "Aucun post créé (rien à proposer).", posts, true);
    $("#run-form").hidden = true;
    $("#run").hidden = false;
    await loadPhotos();
  } catch (e) {
    showStatus("error", "La préparation des posts a échoué.");
  } finally {
    $("#run-go").disabled = false;
  }
}

// ---------- raccourcis clavier ----------

function inTextField(target) {
  if (!target) return false;
  if (target.isContentEditable || target.tagName === "TEXTAREA" || target.tagName === "SELECT") return true;
  if (target.tagName !== "INPUT") return false;
  return !["range", "checkbox", "button"].includes(target.type);
}

function onKey(ev) {
  if (ev.ctrlKey || ev.metaKey) {
    if (ev.key.toLowerCase() === "s" && state.id) { ev.preventDefault(); save(); }
    return;
  }
  if (ev.altKey || inTextField(ev.target)) return;
  const inDetail = !!state.id;
  if (ev.key === "Escape" && inDetail) { location.hash = "#/"; return; }
  if (!inDetail) return;
  const k = ev.key.toLowerCase();
  if (ev.key === "ArrowLeft") { ev.preventDefault(); neighbour(-1); }
  else if (ev.key === "ArrowRight") { ev.preventDefault(); neighbour(1); }
  else if (k === "m") setPost("must");
  else if (k === "n") setPost("never");
  else if (k === "a") setPost(null);
  else if (["1", "2", "3", "4"].includes(k)) setFormat(FORMATS[Number(k) - 1]);
}

// ---------- initialisation ----------

function init() {
  for (const b of document.querySelectorAll("#post-buttons button")) b.addEventListener("click", () => setPost(b.dataset.post || null));
  for (const b of document.querySelectorAll("#format-buttons button")) b.addEventListener("click", () => setFormat(b.dataset.format || null));
  for (const input of document.querySelectorAll("#retouch input[data-key]")) {
    input.addEventListener("input", onSlider);
    input.addEventListener("change", () => input.blur());
  }
  $("#reset-retouch").addEventListener("click", resetRetouch);
  for (const id of ["#caption", "#tags", "#location"]) $(id).addEventListener("input", markDirty);
  $("#photo").addEventListener("click", setFocusFromClick);
  $("#clear-focus").addEventListener("click", clearFocus);
  $("#save").addEventListener("click", () => save());
  $("#back").addEventListener("click", () => { location.hash = "#/"; });
  $("#prev").addEventListener("click", () => neighbour(-1));
  $("#next").addEventListener("click", () => neighbour(1));
  $("#run").addEventListener("click", () => { $("#run").hidden = true; $("#run-form").hidden = false; $("#run-count").focus(); });
  $("#run-cancel").addEventListener("click", () => { $("#run-form").hidden = true; $("#run").hidden = false; });
  $("#run-form").addEventListener("submit", runPipeline);
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", debounce(refreshCrop, 100));
  window.addEventListener("hashchange", route);
  window.addEventListener("beforeunload", (ev) => { if (state.dirty) ev.preventDefault(); });
  loadPhotos().then(route).catch(() => showStatus("error", "Impossible de charger la galerie.", [], true));
}

init();
