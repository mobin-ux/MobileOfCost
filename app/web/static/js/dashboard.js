"use strict";

const state = { condition: "like_new", variant: "all", q: "", onlyData: true, prices: null };

function matches(model, q) {
  if (!q) return true;
  const hay = (model.name + " " + model.name_fa + " " + model.key).toLowerCase().replace(/\s+/g, "");
  return hay.includes(q.toLowerCase().replace(/\s+/g, ""));
}

function priceCells(s) {
  const cell = (v, cls) => h("td", { class: "n " + cls }, fmt.mil(v));
  return [
    cell(s.sell.low, "sell"), cell(s.sell.avg, "sell mid"), cell(s.sell.high, "sell"),
    cell(s.buy.low, "buy"), cell(s.buy.avg, "buy mid"), cell(s.buy.high, "buy"),
  ];
}

async function render() {
  const [catalog, meta] = await Promise.all([getCatalog(), getMeta()]);
  const f = meta.filters;
  const pr = f.price.min || f.price.max ? ` · قیمت ${fmt.mil(f.price.min) || "۰"}–${f.price.max ? fmt.mil(f.price.max) : "∞"} م` : "";
  document.getElementById("scope-pill").textContent = `${meta.city_names.join("، ")} · ${fmt.num(f.max_age_days)} روز اخیر${pr}`;
  const tbody = document.getElementById("rows");
  const items = state.prices?.items || [];
  const bySeg = new Map();
  for (const s of items) {
    if (s.condition !== state.condition) continue;
    if (!bySeg.has(s.model_key)) bySeg.set(s.model_key, []);
    bySeg.get(s.model_key).push(s);
  }
  const rows = [];
  for (const m of catalog) {
    if (!matches(m, state.q)) continue;
    const segs = (bySeg.get(m.key) || []).sort((a, b) => a.storage_gb - b.storage_gb);
    const perStorage = segs.filter((s) => s.storage_gb > 0);
    if (state.onlyData && !perStorage.length) continue;
    rows.push(
      h("tr", { class: "model-row" },
        h("td", { colspan: 10 },
          h("span", { class: "mname" }, m.name_fa), h("span", { class: "myear" }, m.name + " · " + m.year),
          m.tracked ? h("a", { class: "more", href: "/model/" + m.key }, "جزئیات و نمودار ←")
                    : h("span", { class: "badge", style: "margin-inline-start:12px" }, m.upcoming ? "هنوز عرضه نشده" : "دسته دیوار ندارد"),
        ))
    );
    if (!perStorage.length) {
      rows.push(h("tr", { class: "empty-row" }, h("td", { colspan: 10 }, "برای این فیلتر داده‌ای موجود نیست")));
      continue;
    }
    for (const s of perStorage) {
      rows.push(
        h("tr", {},
          h("td", {}, fmt.gb(s.storage_gb)),
          h("td", { class: "n" }, fmt.num(s.sample_size), s.raw_size > s.sample_size ? h("span", { class: "faint small" }, ` / ${fmt.num(s.raw_size)}`) : null),
          ...priceCells(s),
          h("td", {}, changeChip(s.change)),
          h("td", {}, confBadge(s.confidence)),
        )
      );
    }
  }
  tbody.replaceChildren(...(rows.length ? rows : [h("tr", {}, h("td", { colspan: 10, class: "skeleton" },
    state.prices?.run_id ? "موردی یافت نشد" : "هنوز قیمتی محاسبه نشده — «بروزرسانی الان» را بزنید (اولین اجرا چند دقیقه طول می‌کشد)."))]));
}

async function loadPrices() {
  state.prices = await API.get(`/api/prices?variant=${encodeURIComponent(state.variant)}`);
  document.getElementById("csv").href = `/api/export/prices.csv?variant=${encodeURIComponent(state.variant)}`;
  document.getElementById("k-time").textContent = fmt.date(state.prices.computed_at);
  document.getElementById("k-ago").textContent = fmt.ago(state.prices.computed_at);
  render();
}

async function loadSummary() {
  const s = await API.get("/api/listings/summary");
  await getMeta();
  const excluded = Object.values(s.reasons).reduce((a, b) => a + b, 0) - (s.reasons.pending_detail || 0);
  document.getElementById("k-active").textContent = fmt.num(s.active);
  document.getElementById("k-valid").textContent = fmt.num(s.valid - (s.outliers || 0));
  document.getElementById("k-valid-sub").textContent = `${fmt.num(s.outliers || 0)} قیمت پرت/تکراری هم کنار گذاشته شد`;
  document.getElementById("k-excluded").textContent = fmt.num(excluded);
  const list = Object.entries(s.reasons).sort((a, b) => b[1] - a[1])
    .map(([k, v]) => h("span", { class: "badge" }, `${label("exclude_reasons", k)}: ${fmt.num(v)}`));
  document.getElementById("reasons").replaceChildren(...list);
}

async function init() {
  const meta = await getMeta();
  const sel = document.getElementById("variant");
  for (const v of meta.variants) sel.append(h("option", { value: v }, label("variants", v)));
  sel.addEventListener("change", () => { state.variant = sel.value; loadPrices(); });
  document.querySelectorAll("#cond-seg button").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#cond-seg button").forEach((x) => x.classList.toggle("on", x === b));
      state.condition = b.dataset.v;
      render();
    })
  );
  document.getElementById("q").addEventListener("input", (e) => { state.q = e.target.value.trim(); render(); });
  document.getElementById("only-data").addEventListener("change", (e) => { state.onlyData = e.target.checked; render(); });
  document.getElementById("toggle-reasons").addEventListener("click", (e) => {
    e.preventDefault();
    document.getElementById("reasons-card").classList.toggle("hidden");
  });
  await Promise.all([loadPrices(), loadSummary()]);
  setInterval(() => { loadPrices(); loadSummary(); }, 120000);
}

init().catch((e) => toast(e.message, true));
