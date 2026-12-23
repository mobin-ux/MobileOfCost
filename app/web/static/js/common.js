/* Shared helpers for all pages. No build step, no external dependencies. */
"use strict";

const API = {
  async request(method, path, body) {
    const headers = { "Accept": "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch (_) { /* not json */ }
      const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      err.status = res.status;
      throw err;
    }
    return res.status === 204 ? null : res.json();
  },
  get(path) { return this.request("GET", path); },
  put(path, body) { return this.request("PUT", path, body ?? {}); },
  post(path, body) { return this.request("POST", path, body ?? {}); },
};

const nf = new Intl.NumberFormat("fa-IR");
const nf1 = new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 1 });
const fmt = {
  num: (n) => (n == null ? "—" : nf.format(n)),
  toman: (n) => (n == null ? "—" : nf.format(n) + " تومان"),
  mil: (n) => (n == null ? "—" : nf1.format(n / 1e6)),
  pct: (x, digits = 1) => (x == null ? "—" : new Intl.NumberFormat("fa-IR", { style: "percent", maximumFractionDigits: digits }).format(x)),
  signedPct: (x) => (x == null ? "" : (x > 0 ? "+" : x < 0 ? "−" : "") + fmt.pct(Math.abs(x))),
  date: (iso) => (iso ? new Date(iso).toLocaleString("fa-IR", { dateStyle: "medium", timeStyle: "short" }) : "—"),
  ago(iso) {
    if (!iso) return "—";
    const sec = (Date.now() - new Date(iso).getTime()) / 1000;
    if (sec < 0) {
      const m = Math.round(-sec / 60);
      return m < 60 ? `${nf.format(m)} دقیقه دیگر` : `${nf.format(Math.round(m / 60))} ساعت دیگر`;
    }
    if (sec < 60) return "لحظاتی پیش";
    if (sec < 3600) return `${nf.format(Math.round(sec / 60))} دقیقه پیش`;
    if (sec < 86400) return `${nf.format(Math.round(sec / 3600))} ساعت پیش`;
    return `${nf.format(Math.round(sec / 86400))} روز پیش`;
  },
  gb: (gb) => (!gb ? "همه" : gb >= 1024 ? `${nf.format(gb / 1024)} ترابایت` : `${nf.format(gb)} گیگ`),
};

/** Tiny DOM builder: h("td", {class: "n"}, "text", childNode) */
function h(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "html") node.innerHTML = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function toast(msg, isErr = false) {
  const t = h("div", { class: "toast" + (isErr ? " err" : "") }, msg);
  document.getElementById("toast").append(t);
  setTimeout(() => t.remove(), 4500);
}

/** One spelling for every way people type a model: «آیفون ۱۵ پرومکس», "15 pro max", "15promax" → "15promax". */
function normModel(text) {
  return String(text).toLowerCase()
    .replace(/[۰-۹]/g, (d) => "۰۱۲۳۴۵۶۷۸۹".indexOf(d)).replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d))
    .replace(/ي/g, "ی").replace(/ك/g, "ک").replace(/آ/g, "ا").replace(/[\u200c\s\-_()/]+/g, "")
    .replace(/ایفون|iphone?|اپل|apple|گوشی/g, "")
    .replace(/ایکساس/g, "xs").replace(/ایکسار/g, "xr").replace(/ایکس/g, "x").replace(/اسای/g, "se")
    .replace(/پرو/g, "pro").replace(/مکس|ماکس/g, "max").replace(/پلاس/g, "plus").replace(/مینی/g, "mini")
    .replace(/ایر/g, "air").replace(/نرمال|معمولی|normal/g, "base");
}
/** Does a catalog model match what the user typed? */
function matchesModel(model, query) {
  let q = normModel(query);
  if (!q) return true;
  const hay = normModel(model.name);
  if (q.endsWith("base")) return hay === q.slice(0, -4);
  if (/^(x|xs|xr|se)/.test(q)) return hay.startsWith(q);  // "x" is not the x of "max"
  return hay.includes(q);
}

let _meta, _catalog;
async function getMeta() { return (_meta ??= await API.get("/api/meta")); }
async function getCatalog() { return (_catalog ??= await API.get("/api/catalog")); }
const label = (group, key) => (_meta?.labels?.[group]?.[key]) ?? key;

function confBadge(conf) {
  return h("span", { class: "badge " + conf }, label("confidence", conf));
}

function changeChip(change) {
  if (change == null || Math.abs(change) < 0.0005) return h("span", { class: "faint small" }, "—");
  const up = change > 0;
  return h("span", { class: "chg " + (up ? "up" : "down") }, (up ? "▲ " : "▼ ") + fmt.pct(Math.abs(change)));
}

/* ── header status + manual run ── */
async function refreshStatus() {
  const box = document.getElementById("run-status");
  try {
    const s = await API.get("/api/health");
    const last = s.last_run;
    const dot = s.running || last?.status === "running" ? "run" : last?.status === "failed" ? "err" : last ? "ok" : "";
    let text = "هنوز بروزرسانی انجام نشده";
    if (s.running || last?.status === "running") text = "در حال بررسی آگهی‌های دیوار…";
    else if (last) text = `آخرین بروزرسانی: ${fmt.ago(last.finished_at || last.started_at)}`;
    if (s.next_run && !s.running) text += ` · بعدی: ${fmt.ago(s.next_run)}`;
    box.replaceChildren(h("span", { class: "dot " + dot }), h("span", { class: "txt" }, text));
    document.querySelectorAll("[data-action=run]").forEach((b) => (b.disabled = !!s.running));
    return s;
  } catch (e) {
    box.replaceChildren(h("span", { class: "dot err" }), h("span", { class: "txt" }, "سرور در دسترس نیست"));
  }
}

async function triggerRun() {
  try {
    await API.post("/api/runs");
    toast("بروزرسانی شروع شد. چند دقیقه طول می‌کشد.");
  } catch (e) {
    toast(e.message, true);
  }
  refreshStatus();
}

document.addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-action=run]");
  if (btn) { ev.preventDefault(); triggerRun(); }
});

refreshStatus();
setInterval(refreshStatus, 30000);
