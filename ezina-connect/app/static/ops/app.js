"use strict";
// Minimal Ops review page. Every value from the API is set as text (textContent), never parsed as HTML.
const FARMER_STATUSES = ["pending_review", "needs_info", "in_progress", "approved", "rejected", ""];
const CROP_STATUSES = ["pending_review", "needs_info", "approved", "rejected", ""];
let view = "farmers";
const $ = (id) => document.getElementById(id);

function key() { return sessionStorage.getItem("ezina_admin_key") || ""; }
function el(tag, props, ...kids) {
  const e = document.createElement(tag);
  Object.assign(e, props || {});
  for (const k of kids) if (k !== null && k !== undefined) e.append(k instanceof Node ? k : String(k));
  return e;
}
async function api(path, opts) {
  $("error").textContent = "";
  const r = await fetch(path, Object.assign({ headers: { "X-API-Key": key(), "Content-Type": "application/json" } }, opts || {}));
  if (!r.ok) { const t = await r.text(); $("error").textContent = `${r.status}: ${t}`; throw new Error(t); }
  return r.json();
}
function fmt(v) { return v === null || v === undefined || v === "" ? "—" : (typeof v === "object" ? JSON.stringify(v) : String(v)); }
function dl(pairs) {
  const d = el("dl");
  for (const [k, v] of pairs) d.append(el("dt", { textContent: k }), el("dd", { textContent: fmt(v) }));
  return d;
}

// ---- a file: image preview, embedded PDF, or a download link
function filePreview(file, caption) {
  const box = el("div", { className: "file" });
  if (!file || !file.url) { box.append(el("span", { className: "muted", textContent: "no file" })); return box; }
  if (file.preview === "image") box.append(el("img", { src: file.url, alt: caption, loading: "lazy" }));
  else if (file.preview === "pdf") box.append(el("iframe", { src: file.url, title: caption }));
  const open = el("a", { href: file.url, target: "_blank", rel: "noopener", textContent: file.preview === "download" ? "Download file" : "Open" });
  box.append(el("div", { className: "cap" }, caption, " · ", open));
  return box;
}

// ---- lists
async function loadList() {
  const st = $("status").value;
  const path = view === "farmers" ? "/api/admin/farmers" : "/api/admin/crops";
  const data = await api(path + (st ? `?status=${encodeURIComponent(st)}` : ""));
  const t = el("table");
  t.append(el("tr", {}, ...(view === "farmers" ? ["Name", "Type", "Status", "Submitted"] : ["Crop", "Status", "Harvest", "Submitted"]).map((h) => el("th", { textContent: h }))));
  for (const it of data.items) {
    const cells = view === "farmers"
      ? [it.full_name || it.wa_id, it.farmer_type, it.status, it.submitted_at]
      : [it.crop_name, it.status, it.expected_harvest_month, it.submitted_at];
    const tr = el("tr", { className: "row" }, ...cells.map((c) => el("td", { textContent: fmt(c) })));
    tr.addEventListener("click", () => (view === "farmers" ? showFarmer(it.id) : showCrop(it.id)));
    t.append(tr);
  }
  $("list").replaceChildren(el("p", { className: "muted", textContent: `${data.total} found` }), t);
}

// ---- review form (approve / reject / request info)
async function reviewForm(kind, id) {
  const fields = await api("/api/admin/review-fields");
  const groups = (kind === "farmer" ? fields.farmer : fields.crop) || {};
  const action = el("select", {}, ...["approve", "reject", "request_info"].map((a) => el("option", { value: a, textContent: a })));
  const note = el("textarea", { rows: 2, placeholder: "Note to the farmer (required to reject)" });
  const boxes = Object.entries(groups).map(([g, label]) => { const c = el("input", { type: "checkbox", value: g }); return [c, el("label", {}, c, label)]; });
  const send = el("button", { type: "button", textContent: "Send decision" });
  send.addEventListener("click", async () => {
    const body = { action: action.value, note: note.value || null, ops_user: "ops-page" };
    if (action.value === "request_info") body.fields = boxes.filter(([c]) => c.checked).map(([c]) => c.value);
    await api(`/api/admin/${kind === "farmer" ? "farmers" : "crops"}/${id}/review`, { method: "POST", body: JSON.stringify(body) });
    await loadList();
    kind === "farmer" ? showFarmer(id) : showCrop(id);
  });
  return el("div", { className: "review" }, action, note, el("div", {}, ...boxes.map(([, l]) => l)), send);
}

// ---- farmer detail
async function showFarmer(id) {
  const f = await api(`/api/admin/farmers/${id}`);
  const out = [el("h2", { textContent: f.full_name || f.wa_id })];
  out.push(dl([["Status", f.status], ["Phone", f.wa_id], ["Country (from phone)", f.country], ["Farmer type", f.farmer_type],
    ["Other type", f.farmer_type_other], ["Address", f.address_text],
    ["Address pin", f.address_lat !== null && f.address_lat !== undefined ? `${f.address_lat}, ${f.address_lng}` : null],
    ["Consent", `${f.consent_given} (${fmt(f.consent_text_version)}, ${fmt(f.consent_at)})`], ["Submitted", f.submitted_at],
    ["Review note", f.review_note], ["ID document", f.id_document_status], ["Selfie", f.selfie_status],
    ["Name match", `${fmt(f.verification.name_match_status)} ${f.verification.name_match_score ?? ""}`],
    ["Name on ID", f.verification.id_extracted_name],
    ["Face match", `${fmt(f.verification.face_match_status)} ${f.verification.face_match_score ?? ""}`]]));
  if (f.organization) {
    out.push(el("h3", { textContent: "Organization" }));
    out.push(dl([["Name", f.organization.org_name], ["Legal structure", f.organization.legal_structure],
      ["Registration number", f.organization.registration_number], ["Members", f.organization.member_count],
      ["Applicant role", f.organization.applicant_role]]));
  }
  out.push(el("h3", { textContent: "Files" }));
  const files = el("div", { className: "files" });
  for (const m of f.files) files.append(filePreview(m.file, `${m.purpose}${m.deleted_at ? " (replaced)" : ""} · ${fmt(m.mime)}`));
  for (const d of f.identity_documents) files.append(filePreview(d.file, `${d.kind} · ${d.status} · ${fmt(d.mime)}${d.quality_result && d.quality_result.width ? ` · ${d.quality_result.width}×${d.quality_result.height}` : ""}`));
  if (!files.childElementCount) files.append(el("span", { className: "muted", textContent: "No files." }));
  out.push(files);
  if (f.crops.length) {
    out.push(el("h3", { textContent: "Crops" }));
    for (const c of f.crops) {
      const a = el("a", { className: "link", textContent: `${c.crop_name} · ${c.status}` });
      a.addEventListener("click", () => showCrop(c.id));
      out.push(el("div", {}, a));
    }
  }
  out.push(el("h3", { textContent: "Decision" }), await reviewForm("farmer", f.id));
  $("detail").replaceChildren(...out);
}

// ---- crop detail
async function showCrop(id) {
  const c = await api(`/api/admin/crops/${id}`);
  const out = [el("h2", { textContent: `${c.crop_name} (v${c.version})` })];
  out.push(dl([["Status", c.status], ["Area", `${fmt(c.area_value)} ${fmt(c.area_unit)} (${fmt(c.area_hectares)} ha)`],
    ["Variety", c.variety_unknown ? "Don't know" : c.variety_other_text], ["Planting", c.planting_month],
    ["Harvest", c.expected_harvest_month], ["Expected", `${fmt(c.expected_qty_value)} ${fmt(c.expected_qty_unit)} (${fmt(c.expected_qty_kg)} kg)`],
    ["For sale", `${fmt(c.sale_qty_value)} (${fmt(c.sale_qty_kg)} kg)`],
    ["Field pin", c.latitude !== null && c.latitude !== undefined ? `${c.latitude}, ${c.longitude}` : null],
    ["Review note", c.review_note], ["Deleted", c.deleted_at]]));
  out.push(el("h3", { textContent: "Photos" }));
  const files = el("div", { className: "files" });
  for (const m of c.photos) files.append(filePreview(m.file, `${m.purpose}${m.deleted_at ? " (replaced)" : ""} · ${fmt(m.mime)}`));
  out.push(files);
  const back = el("a", { className: "link", textContent: "Open the farmer" });
  back.addEventListener("click", () => showFarmer(c.farmer_id));
  out.push(el("h3", { textContent: "Decision" }), await reviewForm("crop", c.id), el("p", {}, back));
  $("detail").replaceChildren(...out);
}

// ---- wiring
function fillStatuses() {
  const list = view === "farmers" ? FARMER_STATUSES : CROP_STATUSES;
  $("status").replaceChildren(...list.map((s) => el("option", { value: s, textContent: s || "all statuses" })));
}
$("keyform").addEventListener("submit", (e) => { e.preventDefault(); sessionStorage.setItem("ezina_admin_key", $("apikey").value); $("apikey").value = ""; loadList(); });
for (const b of document.querySelectorAll("nav [data-view]")) {
  b.addEventListener("click", () => {
    view = b.dataset.view;
    document.querySelectorAll("nav [data-view]").forEach((x) => x.classList.toggle("on", x === b));
    fillStatuses(); loadList();
  });
}
$("status").addEventListener("change", loadList);
$("reload").addEventListener("click", loadList);
fillStatuses();
if (key()) loadList().catch(() => {});
