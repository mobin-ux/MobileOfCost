"use strict";

const M = window.MODEL;
const st = { storage: 0, condition: "like_new", variant: "all", days: 30, status: "valid", snaps: [] };

function seg(storage, condition, variant) {
  return st.snaps.find((s) => s.storage_gb === storage && s.condition === condition && s.variant === variant);
}

function tiers(el, t, kind) {
  const names = [["low", "کمترین"], [kind === "sell" ? "avg" : "avg", "متوسط"], ["high", "دست بالا"]];
  el.replaceChildren(...names.map(([k, n], i) =>
    h("div", { class: `tier ${kind}` + (i === 1 ? " mid" : "") }, h("div", { class: "t" }, n), h("div", { class: "v" }, t ? fmt.mil(t[k]) : "—"))));
}

function renderCards() {
  const s = seg(st.storage, st.condition, st.variant);
  tiers(document.getElementById("sell-tiers"), s?.sell, "sell");
  tiers(document.getElementById("buy-tiers"), s?.buy, "buy");
  document.getElementById("conf").replaceChildren(s ? confBadge(s.confidence) : "");
  const rows = s ? [
    ["تعداد نمونه معتبر", fmt.num(s.sample_size)], ["قبل از حذف پرت‌ها", fmt.num(s.raw_size)],
    ["کمینه", fmt.mil(s.ask.min)], ["بیشینه", fmt.mil(s.ask.max)],
    ["صدک ۱۵", fmt.mil(s.ask.low)], ["صدک ۸۵", fmt.mil(s.ask.high)],
    ["میانه", fmt.mil(s.ask.median)], ["میانگین پیراسته", fmt.mil(s.ask.mean)],
    ["پراکندگی (IQR/میانه)", fmt.pct(s.dispersion)], ["تغییر ۲۴ ساعت", s.change == null ? "—" : fmt.signedPct(s.change)],
  ] : [["داده‌ای برای این ترکیب نیست", ""]];
  document.getElementById("stats").replaceChildren(...rows.map(([a, b]) => h("div", {}, h("span", { class: "muted" }, a), h("b", { class: "num" }, b))));
}

function renderMatrix() {
  const conds = ["new", "like_new", "used"];
  const storages = M.storages;
  const head = h("tr", {}, h("th", {}, "حافظه"), ...conds.map((c) => h("th", {}, label("conditions", c))));
  const body = storages.map((gb) => h("tr", {}, h("td", {}, fmt.gb(gb)), ...conds.map((c) => {
    const s = seg(gb, c, st.variant);
    return h("td", { class: "n" }, s ? fmt.mil(s.sell.avg) : h("span", { class: "faint" }, "—"),
      s ? h("span", { class: "faint small" }, ` (${fmt.num(s.sample_size)})`) : null);
  })));
  document.getElementById("matrix").replaceChildren(h("thead", {}, head), h("tbody", {}, ...body));
}

async function renderChart() {
  const svg = document.getElementById("chart");
  const W = 640, H = 240, P = { l: 52, r: 12, t: 12, b: 28 };
  const data = await API.get(`/api/prices/history?model=${M.key}&storage=${st.storage}&condition=${st.condition}&variant=${st.variant}&days=${st.days}`);
  svg.replaceChildren();
  const ns = "http://www.w3.org/2000/svg";
  const s = (tag, attrs) => { const e = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
  if (data.length < 2) {
    const t = s("text", { x: W / 2, y: H / 2, "text-anchor": "middle" }); t.textContent = data.length ? "برای نمودار حداقل دو بروزرسانی لازم است" : "داده‌ای نیست";
    svg.append(t); return;
  }
  const xs = data.map((d) => new Date(d.computed_at).getTime());
  if (Math.max(...xs) - Math.min(...xs) < 60000) {
    const t = s("text", { x: W / 2, y: H / 2, "text-anchor": "middle" }); t.textContent = "برای نمودار حداقل دو بروزرسانی در زمان‌های متفاوت لازم است";
    svg.append(t); return;
  }
  const lo = Math.min(...data.map((d) => d.ask.low)), hi = Math.max(...data.map((d) => d.ask.high));
  const pad = (hi - lo) * 0.1 || hi * 0.05;
  const y0 = lo - pad, y1 = hi + pad, x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = (t) => P.l + ((t - x0) / (x1 - x0 || 1)) * (W - P.l - P.r);
  const Y = (v) => H - P.b - ((v - y0) / (y1 - y0)) * (H - P.t - P.b);
  for (let i = 0; i <= 4; i++) {
    const v = y0 + ((y1 - y0) * i) / 4;
    svg.append(s("line", { x1: P.l, x2: W - P.r, y1: Y(v), y2: Y(v), stroke: "#eef0f3" }));
    const t = s("text", { x: P.l - 6, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = fmt.mil(v); svg.append(t);
  }
  const band = data.map((d, i) => `${X(xs[i])},${Y(d.ask.high)}`).join(" ") + " " +
    data.map((d, i) => `${X(xs[i])},${Y(d.ask.low)}`).reverse().join(" ");
  svg.append(s("polygon", { points: band, fill: "#ccfbf1", opacity: 0.7 }));
  svg.append(s("polyline", { points: data.map((d, i) => `${X(xs[i])},${Y(d.sell.avg)}`).join(" "), fill: "none", stroke: "#047857", "stroke-width": 2 }));
  svg.append(s("polyline", { points: data.map((d, i) => `${X(xs[i])},${Y(d.buy.avg)}`).join(" "), fill: "none", stroke: "#4338ca", "stroke-width": 2, "stroke-dasharray": "5 4" }));
  [0, data.length - 1].forEach((i) => {
    const t = s("text", { x: X(xs[i]), y: H - 8, "text-anchor": i ? "end" : "start" });
    t.textContent = new Date(xs[i]).toLocaleDateString("fa-IR", { month: "short", day: "numeric" }); svg.append(t);
  });
  const lg = s("text", { x: W - P.r, y: P.t + 4, "text-anchor": "end" }); lg.textContent = "— فروش متوسط   - - خرید متوسط"; svg.append(lg);
}

async function renderListings() {
  const params = new URLSearchParams({
    model: M.key, status: st.status, limit: 300, market: st.variant === "unregistered" ? "unregistered" : "registered",
  });
  if (st.storage) params.set("storage", st.storage);
  if (st.condition !== "all") params.set("condition", st.condition);
  const res = await API.get("/api/listings?" + params);
  document.getElementById("list-total").textContent = `(${fmt.num(res.total)})`;
  const yesNo = (v) => (v == null ? h("span", { class: "faint" }, "—") : h("span", { class: "badge " + (v ? "ok" : "bad") }, v ? "دارد" : "ندارد"));
  const rows = res.items.map((l) => h("tr", {},
    h("td", { class: "n" }, h("b", {}, fmt.num(l.price))),
    h("td", {}, l.storage_gb ? fmt.gb(l.storage_gb) : "—"),
    h("td", {}, l.condition ? label("conditions", l.condition) : "—"),
    h("td", { class: "n" }, l.battery_health ? fmt.num(l.battery_health) + "٪" : "—"),
    h("td", {}, l.part_region ? label("regions", l.part_region) : "—"),
    h("td", {}, yesNo(l.registered)),
    h("td", { class: "n" }, l.sim_count ? fmt.num(l.sim_count) : "—"),
    h("td", {}, l.is_shop ? "فروشگاه" : "شخصی"),
    h("td", { class: "small" }, fmt.ago(l.published_at)),
    h("td", { class: "title-cell" }, h("a", { href: l.url, target: "_blank", rel: "noopener", title: l.title }, l.title)),
    h("td", {},
      l.exclude_reason ? h("span", { class: "badge bad" }, label("exclude_reasons", l.exclude_reason)) : null,
      l.stat_outlier ? h("span", { class: "badge bad" }, "قیمت پرت") : null,
      l.is_duplicate ? h("span", { class: "badge" }, "تکراری") : null,
      ...(l.flags || []).map((f) => h("span", { class: "badge flag" }, label("flags", f)))),
  ));
  document.getElementById("listings").replaceChildren(...(rows.length ? rows : [h("tr", {}, h("td", { colspan: 10, class: "skeleton" }, "آگهی‌ای نیست"))]));
}

function refreshAll() {
  const ml = document.getElementById("mkt-label");
  if (ml) ml.textContent = st.variant === "unregistered" ? "رجیستر نشده" : "رجیستر شده";
  renderCards(); renderMatrix(); renderChart(); renderListings();
}

function bindSeg(id, key, cb) {
  document.querySelectorAll(`#${id} button`).forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(`#${id} button`).forEach((x) => x.classList.toggle("on", x === b));
    st[key] = isNaN(+b.dataset.v) ? b.dataset.v : +b.dataset.v;
    cb();
  }));
}

async function init() {
  const meta = await getMeta();
  document.getElementById("storages-txt").textContent = M.storages.map(fmt.gb).join("، ");
  const link = document.getElementById("divar-link");
  if (link) link.href = `https://divar.ir/s/tehran/mobile-phones/apple?q=${encodeURIComponent(M.name)}`;
  const pills = document.getElementById("storage-pills");
  for (const gb of [0, ...M.storages]) {
    pills.append(h("button", { class: "pill" + (gb === 0 ? " on" : ""), "data-v": gb, onclick: (e) => {
      pills.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === e.currentTarget));
      st.storage = gb; refreshAll();
    } }, fmt.gb(gb)));
  }
  const sel = document.getElementById("variant");
  for (const v of meta.variants) sel.append(h("option", { value: v }, label("variants", v)));
  sel.addEventListener("change", async () => { st.variant = sel.value; await loadSnaps(); refreshAll(); });
  document.querySelector("#status-tabs").insertAdjacentElement("beforebegin",
    h("span", { class: "small muted" }, "بازار: ", h("b", { id: "mkt-label" }, "")));
  bindSeg("cond-seg", "condition", refreshAll);
  bindSeg("days-seg", "days", renderChart);
  document.querySelectorAll("#status-tabs button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("#status-tabs button").forEach((x) => x.classList.toggle("on", x === b));
    st.status = b.dataset.v; renderListings();
  }));
  await loadSnaps();
  refreshAll();
}

async function loadSnaps() {
  st.snaps = (await API.get(`/api/prices?model=${M.key}&variant=${st.variant}`)).items;
}

init().catch((e) => toast(e.message, true));
