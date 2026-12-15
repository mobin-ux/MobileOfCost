"use strict";

const C = { config: null, catalog: [], answers: {}, timer: null };
const STORE_KEY = "pom_calc_v1";

function adjText(rule) {
  if (rule.reject) return "رد";
  const p = rule.adjust || 0;
  if (!p) return "";
  return (p > 0 ? "+" : "−") + new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 1 }).format(Math.abs(p) * 100) + "٪";
}

function optRow(type, name, value, text, rule, checked) {
  const input = h("input", { type, name, value, checked });
  const row = h("label", { class: "opt" + (checked ? " checked" : "") + (rule.reject ? " reject" : "") },
    input, h("span", { class: "lbl" }, text),
    h("span", { class: "adj " + ((rule.adjust || 0) < 0 || rule.reject ? "neg" : "pos") }, adjText(rule)));
  input.addEventListener("change", () => {
    if (type === "radio") document.querySelectorAll(`input[name="${name}"]`).forEach((i) => i.closest(".opt").classList.toggle("checked", i.checked));
    else row.classList.toggle("checked", input.checked);
    readForm();
  });
  return row;
}

function renderSections() {
  const box = document.getElementById("sections");
  box.replaceChildren(...C.config.sections.map((sec) => {
    const body = h("div", { class: "body" });
    const ans = C.answers[sec.key];
    if (sec.type === "single") {
      for (const o of sec.options) body.append(optRow("radio", sec.key, o.key, o.label, o, (ans ?? sec.default) === o.key));
    } else if (sec.type === "checklist") {
      const set = new Set(ans || []);
      for (const it of sec.items) body.append(optRow("checkbox", sec.key, it.key, it.label, it, set.has(it.key)));
    } else if (sec.type === "battery") {
      const val = ans ?? sec.default;
      const out = h("b", { class: "num", id: "bat-val" }, val + "%");
      const range = h("input", { type: "range", min: 50, max: 100, value: val, name: sec.key, style: "width:100%" });
      const num = h("input", { type: "number", min: 0, max: 100, value: val, style: "width:80px" });
      const band = h("div", { class: "small muted", id: "bat-band" });
      const sync = (v) => { range.value = v; num.value = v; out.textContent = v + "%"; readForm(); };
      range.addEventListener("input", () => sync(range.value));
      num.addEventListener("input", () => sync(num.value));
      body.append(h("div", { style: "display:flex;gap:12px;align-items:center" }, range, num), band,
        h("div", { class: "small" }, ...sec.bands.map((b) => h("span", { class: "badge", style: "margin:2px" }, `${b.min}–${b.max}٪: ${adjText(b) || "۰"}`))));
    }
    return h("div", { class: "card calc-section" },
      h("div", { class: "card-head" }, h("h2", {}, sec.title), sec.hint ? h("span", { class: "hint" }, sec.hint) : null),
      body);
  }));
}

function readForm() {
  const a = {};
  for (const sec of C.config.sections) {
    if (sec.type === "single") a[sec.key] = document.querySelector(`input[name="${sec.key}"]:checked`)?.value ?? sec.default;
    else if (sec.type === "checklist") a[sec.key] = [...document.querySelectorAll(`input[name="${sec.key}"]:checked`)].map((i) => i.value);
    else if (sec.type === "battery") a[sec.key] = +document.querySelector(`input[name="${sec.key}"]`).value;
  }
  C.answers = a;
  save();
  clearTimeout(C.timer);
  C.timer = setTimeout(evaluate, 150);
}

function save() {
  localStorage.setItem(STORE_KEY, JSON.stringify({
    model: document.getElementById("model").value, storage: document.getElementById("storage").value, answers: C.answers,
  }));
}

function fillStorages(keep) {
  const m = C.catalog.find((x) => x.key === document.getElementById("model").value);
  const sel = document.getElementById("storage");
  sel.replaceChildren(...(m?.storages || []).map((gb) => h("option", { value: gb }, fmt.gb(gb))));
  if (keep && m?.storages.includes(+keep)) sel.value = keep;
  else if (m?.storages.length > 1) sel.value = m.storages[1] ?? m.storages[0]; // most common: 2nd tier
}

function tierBoxes(el, o, kind, names) {
  el.replaceChildren(...[["low", names[0]], ["fair", names[1]], ["max", names[2]]].map(([k, n], i) =>
    h("div", { class: `tier ${kind}` + (i === 1 ? " mid" : "") }, h("div", { class: "t" }, n), h("div", { class: "v num" }, o ? fmt.num(o[k]) : "—"))));
}

async function evaluate() {
  const body = {
    model_key: document.getElementById("model").value,
    storage_gb: +document.getElementById("storage").value,
    answers: C.answers,
  };
  const manual = +document.getElementById("manual-price").value;
  if (manual > 0) body.market_price = manual;
  const margin = document.getElementById("margin").value;
  if (margin !== "") body.target_margin = +margin / 100;
  let r;
  try { r = await API.post("/api/calculator/evaluate", body); } catch (e) { toast(e.message, true); return; }

  const icons = { buy: "✓", caution: "⚠", reject: "✕", no_data: "؟" };
  const v = document.getElementById("verdict");
  v.className = "verdict " + r.verdict;
  v.textContent = `${icons[r.verdict]}  ${r.verdict_text}`;
  document.getElementById("r-title").textContent = `${r.model_name} · ${fmt.gb(r.storage_gb)}`;
  const mk = r.market;
  const srcTxt = { exact: "دقیق", condition: "همان وضعیت", storage_all_conditions: "همه وضعیت‌ها", low_sample: "نمونه کم", manual: "دستی" };
  document.getElementById("r-market").textContent = mk
    ? `میانه بازار (${label("conditions", mk.condition)}): ${fmt.toman(mk.ask_median)} · منبع: ${srcTxt[mk.source.split(":")[0]] || mk.source}${mk.source.includes("unregistered") ? " (بازار رجیستر نشده)" : ""}${mk.sample_size ? ` · ${fmt.num(mk.sample_size)} آگهی` : ""}`
    : "قیمت بازار موجود نیست";
  document.getElementById("r-grade").textContent = r.grade || "—";
  tierBoxes(document.getElementById("r-buy"), r.buy, "buy", ["پیشنهاد اول", "قیمت منصفانه", "حداکثر (دست بالا)"]);
  tierBoxes(document.getElementById("r-sell"), r.resale, "sell", ["کمترین", "متوسط", "دست بالا"]);
  document.getElementById("r-stats").replaceChildren(
    h("div", {}, h("span", { class: "muted" }, "مجموع کسورات/افزایش"), h("b", { class: "num" }, fmt.signedPct(r.total_adjust) || "۰٪")),
    h("div", {}, h("span", { class: "muted" }, "حاشیه سود اعمال‌شده"), h("b", { class: "num" }, fmt.pct(r.margin))),
    h("div", {}, h("span", { class: "muted" }, "سود مورد انتظار"), h("b", { class: "num", style: "color:var(--sell)" }, fmt.toman(r.expected_profit))),
    h("div", {}, h("span", { class: "muted" }, "تعداد ریسک"), h("b", { class: "num" }, fmt.num(r.risks))),
  );
  document.getElementById("r-adj").replaceChildren(...(r.adjustments.length ? r.adjustments.map((a) =>
    h("div", {}, h("span", {}, a.risk ? "⚠ " : "", a.label),
      h("b", { class: "num", style: `color:${a.percent < 0 ? "var(--danger)" : "var(--sell)"}` }, `${fmt.signedPct(a.percent)}  ${a.amount ? "(" + fmt.num(a.amount) + ")" : ""}`))) :
    [h("div", { class: "faint" }, "بدون کسورات — دستگاه در وضعیت مبنای بازار است")]));
  document.getElementById("r-flags").replaceChildren(...r.flags.map((f) => h("span", { class: "badge flag" }, f)));
}

async function init() {
  const [config, catalog] = await Promise.all([API.get("/api/calculator/config"), getCatalog(), getMeta()]);
  C.config = config;
  C.catalog = catalog;
  const saved = JSON.parse(localStorage.getItem(STORE_KEY) || "null");
  const urlModel = new URLSearchParams(location.search).get("model");
  C.answers = saved?.answers || {};

  const sel = document.getElementById("model");
  const byYear = {};
  for (const m of catalog) (byYear[m.year] ??= []).push(m);
  for (const year of Object.keys(byYear).sort((a, b) => b - a)) {
    sel.append(h("optgroup", { label: `سال ${fmt.num(+year)}` }, ...byYear[year].map((m) => h("option", { value: m.key }, m.name))));
  }
  sel.value = urlModel || saved?.model || catalog[0].key;
  fillStorages(urlModel ? null : saved?.storage);
  sel.addEventListener("change", () => { fillStorages(); save(); evaluate(); });
  document.getElementById("storage").addEventListener("change", () => { save(); evaluate(); });
  document.getElementById("manual-price").addEventListener("input", () => { clearTimeout(C.timer); C.timer = setTimeout(evaluate, 300); });
  document.getElementById("margin").addEventListener("input", () => { clearTimeout(C.timer); C.timer = setTimeout(evaluate, 300); });
  document.getElementById("reset").addEventListener("click", () => { C.answers = {}; renderSections(); readForm(); });
  document.getElementById("guide").replaceChildren(...(config.checklist_guide || []).map((g) => h("li", {}, g)));
  renderSections();
  readForm();
}

init().catch((e) => toast(e.message, true));
