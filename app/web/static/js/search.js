/* Phone search over the live, valid Divar ads. Filters live in the URL so a search can be bookmarked. */
"use strict";

const FIELDS = { q: "q", condition: "condition", market: "market", seller: "seller", "price-max": "price_max", "battery-min": "battery_min", sort: "sort" };
const el = (id) => document.getElementById(id);
let names = {}, seq = 0;

function params() {
  const p = new URLSearchParams();
  for (const [id, key] of Object.entries(FIELDS)) {
    const v = el(id).value.trim();
    if (v && v !== "any" && !(id === "sort" && v === "deal")) p.set(key, v);
  }
  return p;
}

function diffChip(d) {
  if (d == null) return h("span", { class: "faint", title: "نمونه کافی برای مقایسه نیست" }, "—");
  if (Math.abs(d) < 0.005) return h("span", { class: "chg" }, "هم‌قیمت");
  return h("span", { class: "chg " + (d < 0 ? "down" : "up") }, `${fmt.pct(Math.abs(d))} ${d < 0 ? "ارزان‌تر" : "گران‌تر"}`);
}

async function search() {
  const mine = ++seq, p = params();
  history.replaceState(null, "", p.size ? "?" + p : location.pathname);
  if (p.has("price_max")) p.set("price_max", Math.round(parseFloat(p.get("price_max")) * 1e6));
  const res = await API.get("/api/search?" + p);
  if (mine !== seq) return; // a newer search is already on its way
  const u = res.understood;
  const what = [
    u.models.length ? (u.models.length > 4 ? `${fmt.num(u.models.length)} مدل` : u.models.map((k) => names[k]?.name_fa || k).join("، ")) : null,
    u.storage_gb ? fmt.gb(u.storage_gb) : null, ...u.words.map((w) => `«${w}»`),
  ].filter(Boolean);
  el("info").textContent = `${fmt.num(res.total)} گوشی پیدا شد` + (what.length ? ` — ${what.join(" · ")}` : "") +
    (res.total > res.items.length ? ` (${fmt.num(res.items.length)} مورد اول نمایش داده می‌شود)` : "");
  const rows = res.items.map((l) => h("tr", {},
    h("td", {}, h("a", { href: "/model/" + l.model_key }, names[l.model_key]?.name_fa || l.model_key)),
    h("td", {}, fmt.gb(l.storage_gb)),
    h("td", { class: "n" }, h("b", {}, fmt.num(l.price))),
    h("td", {}, diffChip(l.diff)),
    h("td", {}, label("conditions", l.condition)),
    h("td", { class: "n" }, l.battery_health ? fmt.num(l.battery_health) + "٪" : "—"),
    h("td", {}, l.color || "—"),
    h("td", {}, l.registered === false ? h("span", { class: "badge bad" }, "نشده") : l.registered ? h("span", { class: "badge ok" }, "شده") : "—"),
    h("td", { class: "small" }, l.district || "—"),
    h("td", { class: "small muted" }, fmt.ago(l.published_at)),
    h("td", { class: "title-cell" }, h("a", { href: l.url, target: "_blank", rel: "noopener", title: l.title }, l.title),
      ...(l.flags || []).map((f) => h("span", { class: "badge flag" }, label("flags", f)))),
  ));
  el("rows").replaceChildren(...(rows.length ? rows : [h("tr", {}, h("td", { colspan: 11, class: "skeleton" },
    "گوشی‌ای با این مشخصات در آگهی‌های فعلی نیست. فیلترها را کمتر کنید."))]));
}

const run = () => search().catch((e) => toast(e.message, true));

(async () => {
  const [catalog] = await Promise.all([getCatalog(), getMeta()]);
  names = Object.fromEntries(catalog.map((m) => [m.key, m]));
  const url = new URLSearchParams(location.search);
  for (const [id, key] of Object.entries(FIELDS)) if (url.has(key)) el(id).value = url.get(key);
  let timer;
  el("form").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 300); });
  el("form").addEventListener("submit", (e) => { e.preventDefault(); run(); });
  await search();
})().catch((e) => toast(e.message, true));
