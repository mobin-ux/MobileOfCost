/* Settings page: ad age window + global / per-model price ranges. Prices are edited in million toman. */
"use strict";

const M = 1e6;
const $ = (id) => document.getElementById(id);
const toMil = (v) => (v == null ? "" : String(v / M));
const fromMil = (s) => {
  const v = String(s).trim();
  return v === "" ? null : Math.round(parseFloat(v) * M);
};
let defaults = null;

function rangeText(r) {
  if (!r || (r.min == null && r.max == null)) return "بدون محدودیت";
  return `${r.min == null ? "۰" : fmt.mil(r.min)} تا ${r.max == null ? "∞" : fmt.mil(r.max)} م`;
}

function fill(f, catalog, medians) {
  $("age").value = f.max_age_days;
  $("pmin").value = toMil(f.price.min);
  $("pmax").value = toMil(f.price.max);
  const rows = catalog.filter((m) => m.tracked).map((m) => {
    const r = f.model_prices[m.key] || {};
    const min = h("input", { type: "number", min: 0, step: 1, value: toMil(r.min), "data-key": m.key, "data-k": "min", placeholder: "—" });
    const max = h("input", { type: "number", min: 0, step: 1, value: toMil(r.max), "data-key": m.key, "data-k": "max", placeholder: "—" });
    const active = h("td", { class: "dim" });
    const refresh = () => {
      const own = { min: fromMil(min.value), max: fromMil(max.value) };
      active.textContent = own.min != null || own.max != null ? rangeText(own) + " (اختصاصی)" : rangeText(readGlobal()) + " (کلی)";
    };
    min.addEventListener("input", refresh);
    max.addEventListener("input", refresh);
    refresh();
    return h("tr", {},
      h("td", {}, h("a", { href: `/model/${m.key}` }, m.name_fa || m.name)),
      h("td", {}, min), h("td", {}, max),
      h("td", { class: "n" }, medians.get(m.key) ? fmt.mil(medians.get(m.key)) + " م" : "—"),
      active);
  });
  $("mp-rows").replaceChildren(...rows);
}

const readGlobal = () => ({ min: fromMil($("pmin").value), max: fromMil($("pmax").value) });

function collect() {
  const model_prices = {};
  document.querySelectorAll("#mp-rows input").forEach((inp) => {
    const v = fromMil(inp.value);
    if (v == null) return;
    (model_prices[inp.dataset.key] ??= { min: null, max: null })[inp.dataset.k] = v;
  });
  return { max_age_days: parseFloat($("age").value), price: readGlobal(), model_prices };
}

async function save() {
  const body = collect();
  if (!(body.max_age_days > 0)) return toast("سن آگهی باید بیشتر از صفر باشد", true);
  try {
    const res = await API.put("/api/settings/filters", body);
    toast(res.recomputing ? "ذخیره شد — قیمت‌ها در حال محاسبه مجدد است." : "ذخیره شد — در پایان بروزرسانی جاری اعمال می‌شود.");
    refreshStatus();
  } catch (e) {
    toast(e.message, true);
  }
}

async function init() {
  const [data, catalog, meta, prices] = await Promise.all([
    API.get("/api/settings/filters"), getCatalog(), getMeta(), API.get("/api/prices").catch(() => ({ items: [] })),
  ]);
  defaults = data.defaults;
  $("changed").textContent = data.updated_at ? `آخرین تغییر تنظیمات: ${fmt.date(data.updated_at)}` : "تنظیمات روی حالت پیش‌فرض است.";
  $("city").value = meta.city_names.join("، ");
  const medians = new Map();
  // reference: median of the biggest registered-market group per model
  const best = new Map();
  for (const s of prices.items) {
    if (s.variant !== "all") continue;
    const cur = best.get(s.model_key);
    if (!cur || s.sample_size > cur.sample_size) best.set(s.model_key, s);
  }
  for (const [k, s] of best) medians.set(k, s.ask.median);
  $("age-presets").replaceChildren(...[1, 2, 3, 7, 14, 30].map((d) =>
    h("button", { class: "btn", type: "button", onclick: () => { $("age").value = d; } }, `${fmt.num(d)} روز`)));
  fill(data.filters, catalog, medians);
  ["pmin", "pmax"].forEach((id) => $(id).addEventListener("input", () =>
    document.querySelectorAll("#mp-rows input").forEach((i) => i.dispatchEvent(new Event("input")))));
  $("save").addEventListener("click", save);
  $("restore").addEventListener("click", () => fill(defaults, catalog, medians));
}

init().catch((e) => toast(e.message, true));
