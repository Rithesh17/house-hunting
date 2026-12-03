// The Property Registry — data loading and binding only. Presentation lives in the
// pages (index.html: list + card template; map/index.html: map), the shared detail
// view partials/detail.html (a native <dialog>), and styles.css.
const SUPABASE_URL = window.REGISTRY_CONFIG.url;        // config.js (shared with search.js)
const SUPABASE_ANON_KEY = window.REGISTRY_CONFIG.key;   // public anon key: SELECT only
const COLUMNS = "id,url,source,price,bedrooms,bathrooms,image_urls,building_name,address,lat,lng,street,locality,short_address,region," +
                "path_station,path_miles,walk_url,nearby,unit_tags,legit_score,fit_score,legit_label,area_tier,area_note,area_counts," +
                "verdict_summary,recommendation,red_flags,trust_reason,match_reason,first_seen_at";
const ORDER = { ok: 0, mostly: 1, caution: 2, avoid: 3 };   // "Recommended": safer areas first
const SITE_NAMES = { zillow: "Zillow", zumper: "Zumper", craigslist: "Craigslist", apartments: "Apartments.com", streeteasy: "StreetEasy", original: "Original" };
const SITE_LOGOS = { zillow: "/icons/zillow.svg", zumper: "/icons/zumper.svg", craigslist: "/icons/craigslist.svg",
                     apartments: "/icons/apartments-logo.png", streeteasy: "/icons/streeteasy.svg",
                     original: "/icons/building.svg" };   // the building's own leasing site
// Unit tags (what a unit lacks; vocabulary = scripts/lib/db.py UNIT_TAGS): the hover text
// for each tag, the same on every listing.
const TAG_INFO = {
  "Shared laundry": "Washer and dryer are shared or in the building, not inside the unit.",
  "No laundry": "The listing says there's no washer or dryer, in the unit or the building.",
  "Kitchenette": "No full kitchen: a kitchenette without a full-size stove or oven.",
  "No living room": "There's no separate living room.",
  "Railroad layout": "Rooms run in a line, so you walk through one room to reach the next.",
  "Den as bedroom": "One of the counted bedrooms is really a den, office or windowless room.",
  "Garden / basement level": "The unit is fully or partly below street level.",
  "Walk-up": "No elevator, and the unit is on the 3rd floor or higher.",
  "Half bath": "One of the counted bathrooms is a half bath (toilet and sink, no shower).",
};
// Area safety (area_tier, scripts/lib/geo.py) = the consensus rating of the region the unit
// sits in. Shown as a coloured tag beside each card's address + in the detail (user 2026-12-02,
// matching the map's colours), as the map's regions, and as the Safety filter (a checklist; the
// map legend's toggle buttons drive the same checkboxes).
const SAFETY = { ok: { label: "Safe" }, mostly: { label: "Mostly safe" }, caution: { label: "Caution" }, avoid: { label: "Avoid" } };
const slug = s => (s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const money = v => `$${Math.round(v).toLocaleString("en-US")}`;
const k = v => v >= 1000 ? `$${+(v / 1000).toFixed(1)}K` : `$${v}`;

const $ = (sel, root = document) => root.querySelector(sel);
const PAGE = document.body.dataset.page;   // "list" | "map"
const form = $('[data-role="filters"]'), list = $('[data-role="list"]');
let detail = null, map = null;
const TIERS = ["ok", "mostly", "caution", "avoid"];
const PHONE = matchMedia("(max-width: 560px)");   // = the phone breakpoint in styles.css
const bind = (name, value) => { $(`[data-bind="${name}"]`).value = value; };

// Fill every [data-slot] under `root` from listing `d` (same slots in card + detail).
function fillSlots(root, d) {
  for (const el of root.querySelectorAll("[data-slot]")) {
    const key = el.dataset.slot, v = d[key];
    if (key === "photos") {
      el.replaceChildren(...(d.image_urls || []).map(src => Object.assign(new Image(),
        { className: "photo", src, alt: d.short_address || "", loading: "lazy", referrerPolicy: "no-referrer" })));
      if (el.dataset.anchor) el.querySelectorAll(".photo").forEach((img, i) => { img.id = `${el.dataset.anchor}-${i}`; });
      el.scrollLeft = 0;
    } else if (key === "thumbs") {
      el.replaceChildren(...(d.image_urls || []).map((src, i) => {
        const a = Object.assign(document.createElement("a"), { className: "thumbs__item", href: `#photo-${i}` });
        a.setAttribute("aria-label", `Photo ${i + 1}`);
        a.append(Object.assign(new Image(), { className: "thumbs__img", src, alt: "", loading: "lazy", referrerPolicy: "no-referrer" }));
        return a;
      }));
      el.scrollLeft = 0;
    } else if (key === "legit_score" || key === "fit_score") {
      ($("[data-value]", el) || el).textContent = v == null ? "" : Math.round(v);   // chip or meter value
      el.style.setProperty("--score", v ?? 0);
    } else if (key === "price") el.textContent = v == null ? "Price on request" : money(v);
    else if (key === "path_miles") el.textContent = v == null ? "" : v.toFixed(1);
    else if (key === "path") el.toggleAttribute("data-near", d.path_miles != null && d.path_miles < 0.1);
    else if (key === "nearby") el.replaceChildren(...(v || []).map(([label, text]) => {   // [[label, sentence], ...]
      const row = Object.assign(document.createElement("div"), { className: "nearby__row" });
      row.append(Object.assign(document.createElement("dt"), { className: "nearby__label", textContent: label }),
                 Object.assign(document.createElement("dd"), { className: "nearby__text", textContent: text }));
      return row;
    }));
    else if (key === "area_tier") {   // Safe / Mostly safe / Caution / Avoid: the map area the unit sits in
      el.textContent = SAFETY[v]?.label || "";
      el.dataset.tier = v || "";
    }
    else if (key === "unit_tags") el.replaceChildren(...(v || []).map((t, i) => {   // what the unit lacks (labels only)
      const li = Object.assign(document.createElement("li"), { className: "unit-tags__tag", tabIndex: 0, textContent: t });
      const tip = TAG_INFO[t];
      if (tip) {
        li.setAttribute("aria-describedby", `tag-tip-${i}`);
        li.append(Object.assign(document.createElement("span"), { className: "info__tip", id: `tag-tip-${i}`, textContent: tip }));
        li.lastChild.setAttribute("role", "tooltip");
      }
      return li;
    }));
    else if (key === "red_flags") el.replaceChildren(...(d.red_flags || []).map(t => Object.assign(document.createElement("li"), { textContent: t })));
    else if (key === "url") el.href = d.url || "#";
    else if (key === "walk_url") { if (v) el.href = v; else el.removeAttribute("href"); }
    else if (key === "source_label") el.textContent = d.source === "original" ? "Original site" : "";
    else if (key === "source_logo") {   // site logo from icons/; the site's name is its alt text
      el.src = SITE_LOGOS[d.source] || ""; el.alt = SITE_NAMES[d.source] || d.source || "original listing";
      el.hidden = d.source === "original";   // the building's own site: tinted outline icon instead
    }
    else if (key === "source_bldg") el.hidden = d.source !== "original";
    else if (key === "maps") {   // search the full address; fall back to the coordinates
      const q = d.address || (d.lat != null && d.lng != null ? `${d.lat},${d.lng}` : "");
      if (q) el.href = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(q)}`;
      else el.removeAttribute("href");
    } else if (key === "home_link") {   // map card: the name opens the full card on the main page
      if (PAGE === "map") el.href = `/?id=${encodeURIComponent(d.id)}`;
      else el.removeAttribute("href");
    } else if (key === "map_page") {   // our own map, opened on this listing (not shown on the map itself)
      if (PAGE !== "map" && d.lat != null) el.href = `/map/?id=${encodeURIComponent(d.id)}`;
      else el.removeAttribute("href");
    } else if (key === "region_link") {   // neighborhood name -> its section of the article
      el.textContent = d.region || ""; el.href = `/neighborhood/#${slug(d.region)}`;
    } else if (key === "permalink") el.href = `?id=${encodeURIComponent(d.id)}`;
    else if (key === "bedrooms" || key === "bathrooms") el.textContent = v ?? "–";
    else el.textContent = v ?? "";
  }
}

// Each listing has a shareable URL (?id=<id>); the dialog follows the address bar.
const byId = new Map();
const linkedId = () => new URLSearchParams(location.search).get("id") ||
                       (location.hash.match(/^#id=(.+)$/) || [])[1];

let current = null;   // listing shown in the dialog (for the copy / share buttons)

function openDetail(d, push = true) {
  // Switching listings while the card is open replaces the entry, so closing returns to
  // the page instead of re-opening the previous listing.
  if (push) history[detail.open && history.state?.id ? "replaceState" : "pushState"]({ id: d.id }, "", `?id=${encodeURIComponent(d.id)}`);
  current = d;
  fillSlots(detail, d);
  detail.scrollTop = 0;
  if (!detail.open) PAGE === "map" ? detail.show() : detail.showModal();
  $(".detail__grid", detail).scrollTop = 0;   // map: side panel, map stays usable
  markPin(d);
  if (map && d.lat != null) {   // keep the pin visible beside / above the card
    const r = detail.getBoundingClientRect(), m = map.getContainer().getBoundingClientRect();
    const phone = PHONE.matches;
    const pad = phone ? { bottom: m.bottom - r.top, top: 0, left: 0, right: 0 } : { right: m.right - r.left, top: 0, bottom: 0, left: 0 };
    focusPin(d, pad);
  }
}

function syncFromUrl() {
  const d = byId.get(linkedId());
  if (d && detail.open && current?.id === d.id) return;   // already showing it: keep its scroll state
  // Map on phones: a listing in the address bar shows as the short card first (arriving from
  // "View in Map", a shared link, or closing the full card); the full card opens from it.
  if (d && PAGE === "map" && PHONE.matches && !detail.open) { if (peeked?.id !== d.id) showPeek(d); return; }
  if (d) openDetail(d, false);
  else { if (detail.open) detail.close(); hidePeek(); }
}

function wireDetail() {
// Map: the card sits beside a live map, so a click elsewhere must not light-dismiss it (a
// click on another pin would close it and its history step would then close the new card).
// It closes with its ✕ / Esc, or a click on empty map (see initMap).
if (PAGE === "map") detail.setAttribute("closedby", "closerequest");
// Navbar links work even while the card is open: on the list page the modal makes the navbar
// unclickable, so a click landing on a navbar link navigates there directly, skipping the
// card's history step-back (which would otherwise race the navigation).
let leaving = false;
document.addEventListener("pointerdown", e => {   // pointerdown: before the modal's light-dismiss
  if (!detail.open || e.button !== 0) return;
  const link = [...document.querySelectorAll(".navbar a[href]")].find(a => {   // inert under a modal,
    const r = a.getBoundingClientRect();                                        // so test the geometry
    return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
  });
  if (!link) return;
  e.preventDefault(); e.stopPropagation();
  leaving = true;
  location.href = link.href;
}, true);
detail.addEventListener("close", () => {
  markPin(null);
  if (leaving || !linkedId()) return;
  if (history.state?.id) history.back();             // opened here: step back to the list
  else history.replaceState(null, "", location.pathname);  // arrived via a shared link
});

// Thumbnail strip: show that photo in the main slider without touching the URL (a #photo-N
// hash would add history entries and re-render the card, resetting both strips).
detail.addEventListener("click", e => {
  const thumb = e.target.closest(".thumbs__item");
  if (!thumb) return;
  e.preventDefault();
  const photo = detail.querySelector(thumb.hash), track = photo?.parentElement;
  if (photo) track.scrollTo({ left: track.scrollLeft + photo.getBoundingClientRect().left - track.getBoundingClientRect().left,
                              behavior: "smooth" });
});

// Copy: the full address as written. Share: a link to this listing (plain URL + rich hyperlink).
detail.addEventListener("click", async e => {
  const btn = e.target.closest("[data-action]");
  if (!btn || !current) return;
  if (btn.dataset.action === "copy-address") {
    await navigator.clipboard.writeText(current.address || current.short_address || "");
  } else {
    const url = `${location.origin}${location.pathname}?id=${encodeURIComponent(current.id)}`;
    const name = current.street || current.short_address || "Listing";
    const html = `<a href="${url}">${name.replace(/[<&]/g, c => c === "<" ? "&lt;" : "&amp;")}</a>`;
    await navigator.clipboard.write([new ClipboardItem({
      "text/plain": new Blob([url], { type: "text/plain" }),
      "text/html": new Blob([html], { type: "text/html" }) })]);
  }
  btn.toggleAttribute("data-copied", true);
  setTimeout(() => btn.removeAttribute("data-copied"), 1400);
});
}

function makeCard(d) {
  const card = $("#card-template").content.firstElementChild.cloneNode(true);
  fillSlots(card, d);
  Object.assign(card.dataset, { id: d.id, station: d.path_station ?? "", region: d.region ?? "", price: d.price ?? "",
                                beds: d.bedrooms ?? "", baths: d.bathrooms ?? "", trust: d.legit_score ?? "",
                                match: d.fit_score ?? "", miles: d.path_miles ?? "",
                                added: d.first_seen_at ? Date.parse(d.first_seen_at) : "" });
  card.addEventListener("click", e => {
    const link = e.target.closest("a");
    if (link && !link.classList.contains("card__link")) return;      // e.g. Directions: open it normally
    if (link && (e.ctrlKey || e.metaKey || e.shiftKey || e.button)) return;   // listing link in a new tab
    // clicks on the photo arrows (CSS ::scroll-button) keep their default (flip photo)
    const t = $(".card__track", card).getBoundingClientRect();
    const onArrow = e.clientY > t.top + t.height / 2 - 18 && e.clientY < t.top + t.height / 2 + 18 &&
                    (e.clientX < t.left + 40 || e.clientX > t.right - 40);
    if (onArrow) return;
    e.preventDefault();
    openDetail(d);
  });
  return card;
}

// A checklist filter (popover on phones, inline in the desktop sidebar): one ticked-by-default
// checkbox per value.
function buildChecklist(name, values, label = v => v) {
  $(`[data-options="${name}"]`)?.replaceChildren(...values.map(v => {
    const row = Object.assign(document.createElement("label"), { className: "bedbath__option" });
    const box = Object.assign(document.createElement("input"), { type: "checkbox", name, value: v });
    box.checked = box.defaultChecked = true;
    row.append(box, document.createTextNode(label(v)));
    return row;
  }));
}
// "All x" when every box (or none) is ticked, the single pick, or "N x".
function checklistSummary(name, picked, all, plural, label = v => v) {
  const n = form.querySelectorAll(`[name="${name}"]`).length;
  return !picked.length || picked.length === n ? all : picked.length === 1 ? label(picked[0]) : `${picked.length} ${plural}`;
}

// Filters (home list and map): match listing data, then show the matching cards / pins.
let ROWS = [];
const asFeatures = rows => ({ type: "FeatureCollection", features: rows.filter(d => d.lat != null && d.lng != null)
  .map(d => ({ type: "Feature", properties: { id: d.id }, geometry: { type: "Point", coordinates: [d.lng, d.lat] } })) });

// Map pins are per BUILDING (user 2026-12-03): every unit at one street address shares one pin,
// and a cluster's number counts buildings. Key: the street + town, else the rounded coordinates.
const buildingKey = d => {
  const st = (d.street || "").toLowerCase().replace(/[.,']/g, "").replace(/\bstreet\b/g, "st")
    .replace(/\bavenue\b/g, "ave").replace(/\s+/g, " ").trim();
  return st ? `${st}|${(d.locality || "").toLowerCase().split(",")[0].trim()}`
            : `${(+d.lat).toFixed(4)},${(+d.lng).toFixed(4)}`;
};
let buildings = new Map();   // key -> the shown units in that building (cheapest first)
function asBuildings(rows) {
  buildings = new Map();
  for (const d of rows) {
    if (d.lat == null || d.lng == null) continue;
    const k = buildingKey(d);
    (buildings.get(k) || buildings.set(k, []).get(k)).push(d);
  }
  for (const g of buildings.values()) g.sort((a, b) => (a.price ?? 1e9) - (b.price ?? 1e9));
  return { type: "FeatureCollection", features: [...buildings].map(([key, g]) =>
    ({ type: "Feature", properties: { key, id: g[0].id, n: g.length }, geometry: { type: "Point", coordinates: [g[0].lng, g[0].lat] } })) };
}
// The unit's number for the building list's address line ("#1101"; a plan/floor label otherwise).
function unitLabel(d) {
  const m = (d.address || "").split(",")[0].match(/(?:#\s*|\b(?:apt|unit|suite|ste)\.?\s+)([\w-]+)\s*$/i);
  if (m) return `#${m[1]}`;
  const t = (d.title || "").match(/#\s*([\w-]+)|\(([^)]+)\)\s*$/);
  return t ? (t[1] ? `#${t[1]}` : t[2]) : "";
}

// Highlight one listing's pin on the map (null clears it).
const markPin = d => map?.getSource("selected")?.setData(asFeatures(d ? [d] : []));

const bedbathKey = d => `${d.bedrooms ?? "?"}-${d.bathrooms ?? "?"}`;
const bedbathLabel = key => { const [b, a] = key.split("-"); return `${b} bd / ${a} ba`; };

function apply() {
  const f = Object.fromEntries(new FormData(form));
  const combos = new FormData(form).getAll("bedbath");   // multi-select: any of the ticked combos
  const sources = new FormData(form).getAll("source");
  const stations = new FormData(form).getAll("station"), regions = new FormData(form).getAll("region");
  const tiers = pickedTiers();                                        // area safety ([] = all)
  const tmin = +f.tmin || 0, mmin = +f.mmin || 0;                      // minimum Trust / Match
  const lo = Math.min(+f.pmin, +f.pmax), hi = Math.max(+f.pmin, +f.pmax), top = +form.elements.pmax.max;
  const others = ROWS.filter(d => (!stations.length || stations.includes(d.path_station)) &&
                                  (!regions.length || regions.includes(d.region)) &&
                                  (!combos.length || combos.includes(bedbathKey(d))) &&
                                  (!sources.length || sources.includes(d.source)) &&
                                  (!tiers.length || tiers.includes(d.area_tier)) &&
                                  (d.legit_score ?? 0) >= tmin && (d.fit_score ?? 0) >= mmin);
  const shown = others.filter(d => (d.price ?? 0) >= lo && (d.price ?? 0) <= hi);
  const ids = new Set(shown.map(d => d.id));
  if (list) list.querySelectorAll(".card").forEach(c => { c.hidden = !ids.has(c.dataset.id); });
  syncGroupHeadings();
  shownRows = shown;
  map?.getSource("listings")?.setData(asBuildings(shown));

  // histogram: listings passing the other filters, bars inside [lo, hi] lit
  const bins = 28, w = top / bins, counts = Array(bins).fill(0);
  others.forEach(d => counts[Math.min(bins - 1, Math.floor((d.price ?? 0) / w))]++);
  const peak = Math.max(1, ...counts);
  $('[data-bind="price-hist"]').replaceChildren(...counts.map((n, i) => {
    const bar = Object.assign(document.createElement("span"), { className: "price-filter__bar",
                              title: `${money(i * w)}–${money((i + 1) * w)}: ${n}` });
    bar.style.setProperty("--h", `${n ? Math.max(6, n / peak * 100) : 2}%`);
    bar.toggleAttribute("data-on", (i + 1) * w > lo && i * w < hi);
    return bar;
  }));
  $(".price-filter__range").style.setProperty("--lo", `${lo / top * 100}%`);
  $(".price-filter__range").style.setProperty("--hi", `${hi / top * 100}%`);
  bind("price-min", lo > 0 ? money(lo) : "No min");
  bind("price-max", hi < top ? money(hi) : "No max");
  bind("price-summary", lo > 0 && hi < top ? `${k(lo)} – ${k(hi)}` : lo > 0 ? `From ${k(lo)}` : hi < top ? `Up to ${k(hi)}` : "Any price");
  const boxes = [...form.querySelectorAll('[name="bedbath"]')];
  const isDefault = boxes.every(b => b.checked === b.defaultChecked);
  bind("bedbath-summary", isDefault ? "2+ beds" : !combos.length || combos.length === boxes.length ? "Any beds / baths"
                        : combos.length === 1 ? bedbathLabel(combos[0]) : `${combos.length} selected`);
  bind("source-summary", checklistSummary("source", sources, "All sources", "sources", v => SITE_NAMES[v] || v));
  const allStations = checklistSummary("station", stations, "", "") === "";
  const allRegions = checklistSummary("region", regions, "", "") === "";
  bind("station-summary", checklistSummary("station", stations, "All stations", "stations"));
  bind("region-summary", checklistSummary("region", regions, "All neighborhoods", "neighborhoods"));
  bind("tier-summary", !tiers.length ? "All areas" : tiers.length === 1 ? SAFETY[tiers[0]].label : `${tiers.length} levels`);
  bind("score-summary", tmin || mmin ? [tmin && `Trust ${tmin}+`, mmin && `Match ${mmin}+`].filter(Boolean).join(" · ") : "Any score");
  bind("tmin-value", tmin ? `${tmin}+` : "Any");
  bind("mmin-value", mmin ? `${mmin}+` : "Any");
  form.toggleAttribute("data-active", !allStations || !allRegions || !isDefault || lo > 0 || hi < top ||
                                      tiers.length > 0 || tmin > 0 || mmin > 0);
  paintTierPick();
  saveFilters();
  bind("count", `Showing ${shown.length} listing${shown.length === 1 ? "" : "s"}`);
}

function initFilters(rows) {
  ROWS = rows;
  const uniq = key => [...new Set(rows.map(d => d[key]).filter(v => v != null))].sort((a, b) => a < b ? -1 : 1);
  buildChecklist("station", uniq("path_station"));
  buildChecklist("region", uniq("region"));
  const keys = [...new Set(rows.map(bedbathKey))].filter(x => !x.includes("?"))
    .sort((a, b) => a.split("-").map(Number).reduce((s, n, i) => s || n - b.split("-").map(Number)[i], 0));
  $('[data-options="bedbath"]').replaceChildren(...keys.map(key => {
    const label = Object.assign(document.createElement("label"), { className: "bedbath__option" });
    // default: every combination except 1-bedroom units (user ticks those in to see them)
    const box = Object.assign(document.createElement("input"), { type: "checkbox", name: "bedbath", value: key });
    box.checked = box.defaultChecked = !key.startsWith("1-");
    label.append(box,
                 document.createTextNode(bedbathLabel(key)));
    return label;
  }));
  const top = Math.ceil(Math.max(0, ...rows.map(d => d.price || 0)) / 100) * 100;
  for (const n of ["pmin", "pmax"]) form.elements[n].max = top;
  form.elements.pmax.value = form.elements.pmax.defaultValue = top;
  bind("price-top", k(top));
  form.addEventListener("input", apply);
  // "Clear filters" clears everything, including Beds/Baths (every combination, 1-beds too).
  // Only a first visit starts at the "2+ beds" default.
  form.addEventListener("reset", () => setTimeout(() => {
    form.querySelectorAll('[name="bedbath"], [name="source"], [name="station"], [name="region"], [name="tier"]')
      .forEach(b => { b.checked = true; });
    apply();
  }));
  buildChecklist("source", uniq("source"), v => SITE_NAMES[v] || v);
  buildChecklist("tier", TIERS, t => SAFETY[t].label);
  form.querySelectorAll('[name="tier"]').forEach(b => b.after(   // the map's colour beside each level
    Object.assign(document.createElement("i"), { className: `map-legend__swatch map-legend__swatch--${b.value}` })));
  restoreFilters();
  const stack = () => form.toggleAttribute("data-stacked",
    form.closest(".browse") ? SIDEBAR.matches : !!form.closest(".map-filters") && !PHONE.matches);
  stack();
  SIDEBAR.addEventListener("change", stack);
  PHONE.addEventListener("change", stack);
  // Desktop main page: the filters sit in a left sidebar, each a row that opens in place,
  // so a click on its toggle expands it instead of opening the phone popover.
  form.addEventListener("click", e => {
    const t = e.target.closest(".filter__control[popovertarget]");
    if (!t || !form.hasAttribute("data-stacked")) return;
    e.preventDefault();
    const f = t.closest(".filter");
    t.setAttribute("aria-expanded", String(f.toggleAttribute("data-open")));
  });
}

// The same filters carry between the home page and the map (saved in this browser).
// Checklists save what the viewer CHANGED from the default (ticked or unticked), so an
// option that appears later (a new source, a new bed/bath combo) starts at its default.
const FILTER_KEY = "registry.filters.v3";   // v3: checklists store changes from the default
// The Safety pick only lasts for this tab (home <-> map); every new visit starts at all levels (user 2026-12-02).
const SESSION_LISTS = ["tier"], SESSION_KEY = "registry.filters.session";
const CHECKLISTS = ["bedbath", "source", "station", "region", "tier"];
const SIDEBAR = matchMedia("(min-width: 1100px)");   // = the sidebar breakpoint in styles.css
function saveFilters() {
  const data = Object.fromEntries(new FormData(form));
  for (const name of CHECKLISTS) {
    const boxes = [...form.querySelectorAll(`[name="${name}"]`)];
    data[name] = { on: boxes.filter(b => b.checked && !b.defaultChecked).map(b => b.value),
                   off: boxes.filter(b => !b.checked && b.defaultChecked).map(b => b.value) };
  }
  const tab = Object.fromEntries(SESSION_LISTS.map(n => [n, data[n]]));
  for (const n of SESSION_LISTS) delete data[n];
  try { localStorage.setItem(FILTER_KEY, JSON.stringify(data)); sessionStorage.setItem(SESSION_KEY, JSON.stringify(tab)); } catch {}
}
function restoreFilters() {
  let saved, tab;
  try { saved = JSON.parse(localStorage.getItem(FILTER_KEY) || "null");
        tab = JSON.parse(sessionStorage.getItem(SESSION_KEY) || "null"); } catch {}
  if (!saved && !tab) return;
  saved = { ...saved };
  for (const n of SESSION_LISTS) saved[n] = tab?.[n];   // never from an older visit
  for (const name of CHECKLISTS) {
    const { on = [], off = [] } = saved[name] || {};
    for (const box of form.querySelectorAll(`[name="${name}"]`))
      box.checked = on.includes(box.value) || (box.defaultChecked && !off.includes(box.value));
  }
  for (const [name, value] of Object.entries(saved)) {
    if (CHECKLISTS.includes(name)) continue;
    const el = form.elements[name];
    if (!el) continue;
    if (el.tagName === "SELECT" && ![...el.options].some(o => o.value === value)) continue;
    el.value = el.type === "range" ? Math.min(+value, +el.max) : value;
  }
}

// Sort: first click on a key sorts high -> low (distance: near -> far; added: newest first);
// clicking it again reverses.
// "Recommended" (rank = load order: area tier, then match) is fixed: it never reverses.
const DEFAULT_DIR = { rank: "asc", added: "desc", price: "desc", trust: "desc", match: "desc", miles: "asc" };
function onSort(e) {
  const btn = e.target.closest(".sort__btn");
  if (!btn) return;
  const key = btn.dataset.sort;
  const dir = key !== "rank" && btn.getAttribute("aria-checked") === "true" ? (btn.dataset.dir === "asc" ? "desc" : "asc") : DEFAULT_DIR[key];
  form.querySelectorAll(".sort__btn").forEach(b => b.setAttribute("aria-checked", String(b === btn)));
  btn.dataset.dir = dir;
  bind("sort-summary", key === "rank" ? btn.textContent : `${btn.textContent} ${dir === "asc" ? "↑" : "↓"}`);
  if ($("#sort-menu").matches(":popover-open")) $("#sort-menu").hidePopover();
  const val = c => c.dataset[key] === "" ? null : +c.dataset[key];
  const cards = [...list.querySelectorAll(".card")].sort((a, b) => {
    const x = val(a), y = val(b);
    if (x === null || y === null) return (x === null) - (y === null);   // missing values last
    return dir === "asc" ? x - y : y - x;
  });
  list.append(...cards);
  groupHeadings(key === "added");
}

// "Recently added" sort: section headings by when the listing was first seen (local
// calendar days): Today, Yesterday, In the last week (the 5 days before yesterday), Older.
function addedGroup(ms) {
  if (!ms) return "Older";
  const day = t => new Date(t).setHours(0, 0, 0, 0);
  const days = Math.round((day(Date.now()) - day(+ms)) / 864e5);   // round: DST days are 23/25 h
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days <= 6 ? "In the last week" : "Older";
}
function groupHeadings(on) {
  list.querySelectorAll(".listings__group").forEach(h => h.remove());
  if (!on) return;
  let last = null;
  for (const card of list.querySelectorAll(".card")) {
    const g = addedGroup(card.dataset.added);
    if (g === last) continue;
    card.before(Object.assign(document.createElement("h2"), { className: "listings__group", textContent: g }));
    last = g;
  }
  syncGroupHeadings();
}
function syncGroupHeadings() {   // a heading hides when the filters leave its section empty
  for (const h of list?.querySelectorAll(".listings__group") || []) {
    let n = h.nextElementSibling, any = false;
    for (; n && !n.classList.contains("listings__group"); n = n.nextElementSibling) if (!n.hidden) { any = true; break; }
    h.hidden = !any;
  }
}

function initList(rows) {
  initFilters(rows);
  list.append(...rows.map((d, i) => { const c = makeCard(d); c.dataset.rank = i; return c; }));
  list.dataset.loaded = "";
  form.addEventListener("click", onSort);
  apply();
}

// Map: OpenMapTiles vector tiles (OpenStreetMap data) served by OpenFreeMap, drawn with
// MapLibre. Zoomed out, nearby listings merge into a numbered cluster; zoomed in, each
// listing is a pin that opens the detail panel. Clustering is MapLibre's built-in GeoJSON
// clustering, so only the visible clusters/pins are drawn.
// The free base style compares tile values that some features lack (a POI's "rank", a
// building's height); each miss logs "Expected value to be of type number, but found null".
// Patch the style before use so a missing value counts as 0.
async function baseStyle() {
  const style = await fetch("https://tiles.openfreemap.org/styles/liberty").then(r => r.json());
  const num = x => Array.isArray(x) && x[0] === "get" ? ["to-number", x, 0] : x;
  const fix = e => !Array.isArray(e) ? e
    : ["<", "<=", ">", ">="].includes(e[0]) ? [e[0], ...e.slice(1).map(num)] : e.map(fix);
  for (const layer of style.layers) {
    if (layer.filter) layer.filter = fix(layer.filter);
    for (const k of ["fill-extrusion-height", "fill-extrusion-base"])
      if (layer.paint?.[k]) layer.paint[k] = ["coalesce", layer.paint[k], 0];
  }
  return style;
}

// Area safety overlay (user 2026-12-02): each region (Jersey City's official neighborhoods,
// at Census block-group level, plus Hoboken / Weehawken / Union City / West New York) tinted and outlined by its
// consensus rating (regions/jersey_city_safety.yaml -> safety-areas.geojson, clipped to the
// shoreline). Readable at a glance but not overwhelming: a light tint over the buildings, a
// solid border, beneath road labels and pins. No hover card (user 2026-12-02).
// Selecting a pin (a tap, or arriving with ?id=): zoom out as far as possible while no pins in
// view are merged into a cluster, but never further out than PIN_MIN_ZOOM (user 2026-12-02: about a
// dozen blocks across on a phone). Clusters follow the listings source (CLUSTER_PX within one whole
// zoom level, none above CLUSTER_MAX), so this checks the pins the filters show, in the part of
// the map not covered by the card, at each candidate zoom.
const PIN_MIN_ZOOM = 15, CLUSTER_PX = 50, CLUSTER_MAX = 15;   // = clusterRadius / clusterMaxZoom below
let shownRows = [];   // listings the filters currently show (apply())
const merc = (lng, lat, z) => {   // Web Mercator pixel position at zoom z (512px tiles)
  const ws = 512 * 2 ** z, s = Math.sin(lat * Math.PI / 180);
  return [(lng + 180) / 360 * ws, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * ws];
};
function pinZoom(d, pad) {
  const c = map.getContainer(), W = c.clientWidth, H = c.clientHeight;
  const pts = [...buildings.values()].map(g => g[0]);   // one pin per building
  for (let z = PIN_MIN_ZOOM; z <= CLUSTER_MAX + 1; z += 0.25) {
    if (z > CLUSTER_MAX + 0.999) return z;   // past clustering: every pin stands alone
    const [tx, ty] = merc(d.lng, d.lat, z);
    const left = tx - pad.left - (W - pad.left - pad.right) / 2, top = ty - pad.top - (H - pad.top - pad.bottom) / 2;
    const zc = Math.floor(z), at = pts.map(r => merc(r.lng, r.lat, zc));
    const clustered = pts.some((r, i) => {
      const [x, y] = merc(r.lng, r.lat, z);
      if (x < left || x > left + W || y < top || y > top + H - pad.bottom) return false;   // not in view
      return at.some((q, j) => j !== i && Math.hypot(q[0] - at[i][0], q[1] - at[i][1]) <= CLUSTER_PX);
    });
    if (!clustered) return z;
  }
  return CLUSTER_MAX + 1;
}
function focusPin(d, pad) {
  map.easeTo({ center: [d.lng, d.lat], zoom: pinZoom(d, pad), padding: pad, duration: 700 });
}

const TIER_COLOR = { ok: "#2f9e5a", mostly: "#9cb52c", caution: "#e0892b", avoid: "#d4453b" };
async function addSafetyAreas() {
  const data = await fetch("/safety-areas.geojson").then(r => r.ok ? r.json() : null).catch(() => null);
  if (!data) return;
  map.addSource("safety", { type: "geojson", data });
  const below = map.getStyle().layers.find(l => l.type === "symbol")?.id;   // under every label
  const color = ["match", ["get", "tier"], "ok", TIER_COLOR.ok, "mostly", TIER_COLOR.mostly, "caution", TIER_COLOR.caution, TIER_COLOR.avoid];
  const region = ["==", ["get", "kind"], "region"];
  map.addLayer({ id: "safety-fill", type: "fill", source: "safety", filter: region,
    paint: { "fill-color": color, "fill-opacity": 0.2 } }, below);
  map.addLayer({ id: "safety-seams", type: "line", source: "safety", filter: region,   // between same-rated neighborhoods
    layout: { "line-join": "round" },
    paint: { "line-color": color, "line-opacity": 0.35, "line-width": ["interpolate", ["linear"], ["zoom"], 11, 0.5, 15, 1] } }, below);
  map.addLayer({ id: "safety-line", type: "line", source: "safety", filter: ["==", ["get", "kind"], "tier"],   // where the rating changes
    layout: { "line-join": "round" },
    paint: { "line-color": color, "line-opacity": 0.95, "line-width": ["interpolate", ["linear"], ["zoom"], 11, 1.5, 15, 3] } }, below);
  // legend, top right: each colour is a toggle (multi-select); ticked ones show only the units
  // in those areas and keep their regions bright on the map (none ticked = everything)
  const legend = Object.assign(document.createElement("div"), { className: "map-legend" });
  legend.setAttribute("role", "group");
  legend.setAttribute("aria-label", "Show units by area safety (choose any)");
  for (const t of ["ok", "mostly", "caution", "avoid"]) {
    const b = Object.assign(document.createElement("button"), { type: "button", className: "map-legend__item" });
    b.dataset.tier = t;
    b.setAttribute("aria-pressed", "false");
    b.append(Object.assign(document.createElement("i"), { className: `map-legend__swatch map-legend__swatch--${t}` }), SAFETY[t].label);
    b.addEventListener("click", () => {   // toggle this level; the Safety filter's checkboxes follow
      const pick = new Set(pickedTiers());
      pick.has(t) ? pick.delete(t) : pick.add(t);
      form.querySelectorAll('[name="tier"]').forEach(x => { x.checked = !pick.size || pick.has(x.value); });
      apply();
    });
    legend.append(b);
  }
  map.getContainer().append(legend);
  paintTierPick();
}

// Safety levels picked in the filter ([] = all: every box ticked, or none).
function pickedTiers() {
  const on = [...form.querySelectorAll('[name="tier"]:checked')].map(b => b.value);
  return on.length === TIERS.length ? [] : on;
}
// The legend mirrors them: picked buttons pressed, unpicked regions faded.
function paintTierPick() {
  const pick = pickedTiers();
  document.querySelectorAll(".map-legend__item").forEach(b => b.setAttribute("aria-pressed", pick.includes(b.dataset.tier)));
  if (!map?.getLayer("safety-fill")) return;
  const on = (bright, dim) => pick.length ? ["case", ["in", ["get", "tier"], ["literal", pick]], bright, dim] : bright;
  map.setPaintProperty("safety-fill", "fill-opacity", on(0.2, 0.05));
  map.setPaintProperty("safety-seams", "line-opacity", on(0.35, 0.1));
  map.setPaintProperty("safety-line", "line-opacity", on(0.95, 0.25));
}

async function initMap(rows) {
  const gold = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#c9a45c";
  const navy = getComputedStyle(document.documentElement).getPropertyValue("--paper").trim() || "#101c2e";
  const placed = rows.filter(d => d.lat != null && d.lng != null);
  map = new maplibregl.Map({ container: "map", style: await baseStyle(),
                             center: [-74.045, 40.727], zoom: 12.5, attributionControl: { compact: true } });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  // POI icons the base style names but its sprite sheet lacks (office, gate, ...): draw nothing.
  map.on("styleimagemissing", e => {
    if (!map.hasImage(e.id)) map.addImage(e.id, { width: 1, height: 1, data: new Uint8Array(4) });
  });
  map.on("load", async () => {
    const icon = Object.assign(new Image(64, 84), { src: "/icons/map-pin.svg" });
    await icon.decode();
    map.addImage("pin", icon, { pixelRatio: 1 });
    await addSafetyAreas();
    map.addSource("listings", { type: "geojson", cluster: true, clusterRadius: CLUSTER_PX, clusterMaxZoom: CLUSTER_MAX,
      data: asBuildings(placed) });
    map.addLayer({ id: "cluster-halo", type: "circle", source: "listings", filter: ["has", "point_count"],
      paint: { "circle-color": gold, "circle-opacity": 0.3, "circle-radius": ["step", ["get", "point_count"], 19, 10, 24, 25, 30] } });
    map.addLayer({ id: "clusters", type: "circle", source: "listings", filter: ["has", "point_count"],
      paint: { "circle-color": gold, "circle-radius": ["step", ["get", "point_count"], 14, 10, 18, 25, 23] } });
    map.addLayer({ id: "cluster-count", type: "symbol", source: "listings", filter: ["has", "point_count"],
      layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": ["Noto Sans Bold"], "text-size": 13 },
      paint: { "text-color": navy } });
    // single listing: teardrop pin with a house (icons/map-pin.svg), tip on the location
    map.addLayer({ id: "pins", type: "symbol", source: "listings", filter: ["!", ["has", "point_count"]],
      layout: { "icon-image": "pin", "icon-size": 0.45, "icon-anchor": "bottom", "icon-allow-overlap": true } });
    // the chosen unit: its own unclustered source, so it shows even where its neighbours cluster
    map.addSource("selected", { type: "geojson", data: asFeatures([]) });
    map.addLayer({ id: "pin-selected", type: "symbol", source: "selected",
      layout: { "icon-image": "pin", "icon-size": 0.65, "icon-anchor": "bottom", "icon-allow-overlap": true } });
    map.on("click", "clusters", async e => {   // zoom into a cluster
      const f = e.features[0];
      const z = await map.getSource("listings").getClusterExpansionZoom(f.properties.cluster_id);
      map.easeTo({ center: f.geometry.coordinates, zoom: z });
    });
    map.on("click", "pins", e => {   // a building: one unit opens as before, several list their units
      const g = buildings.get(e.features[0].properties.key) || [byId.get(e.features[0].properties.id)];
      g.length > 1 ? showGroup(g) : (hideGroup(), pickPin(g[0]));
    });
    map.on("click", "pin-selected", e => pickPin(byId.get(e.features[0].properties.id)));
    map.on("click", e => {   // empty map closes the card (and the phone's short card)
      if (map.queryRenderedFeatures(e.point, { layers: ["pins", "pin-selected", "clusters"] }).length) return;
      if (detail.open) detail.close();
      hidePeek(); hideGroup();
    });
    for (const l of ["clusters", "pins", "pin-selected"]) {
      map.on("mouseenter", l, () => { map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", l, () => { map.getCanvas().style.cursor = ""; });
    }
    // PATH stations: a map layer (locked to the exact coordinates at every zoom) using
    // icons/path-station.svg, whose pointer tip sits on the station; name on hover.
    const station = Object.assign(new Image(88, 74), { src: "/icons/path-station.svg" });
    await station.decode();
    map.addImage("path-station", station, { pixelRatio: 2 });
    const stations = await fetch("/path-stations.json").then(r => r.json());
    map.addSource("stations", { type: "geojson", data: { type: "FeatureCollection", features: stations.map(s =>
      ({ type: "Feature", properties: { name: s.name }, geometry: { type: "Point", coordinates: [s.lng, s.lat] } })) } });
    map.addLayer({ id: "stations", type: "symbol", source: "stations",
      layout: { "icon-image": "path-station", "icon-anchor": "bottom", "icon-allow-overlap": true, "icon-ignore-placement": true } },
      "cluster-halo");   // beneath every listing layer, so house pins and clusters draw on top
    const tip = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: [0, -38], className: "station-tip" });
    map.on("mouseenter", "stations", e => tip.setLngLat(e.features[0].geometry.coordinates)
      .setText(`${e.features[0].properties.name} PATH station`).addTo(map));
    map.on("mouseleave", "stations", () => tip.remove());
    if (placed.length) {
      const b = new maplibregl.LngLatBounds();
      placed.forEach(d => b.extend([d.lng, d.lat]));
      map.fitBounds(b, { padding: 40, duration: 0 });
    }
    // map credits: start collapsed to the (i) button (MapLibre opens them on load)
    const credits = map.getContainer().querySelector(".maplibregl-ctrl-attrib");
    credits?.classList.remove("maplibregl-compact-show");
    credits?.removeAttribute("open");
    apply();   // filters chosen before the map finished loading
    if (current && detail.open) openDetail(current, false);   // a shared ?id= link opened before the map was ready
    if (peeked) showPeek(peeked);
  });
  initFilters(rows);
  apply();
  wireMapFilters();
  wirePeek();
  wireGroup();
}

// Phones: a tapped pin first shows the short card (price, address + safety, PATH); a tap on
// it or a swipe up opens the full card. Wider screens (or a card already open) go straight there.
const peek = $(".map-peek");
let peeked = null;
function pickPin(d) {
  if (!PHONE.matches || detail.open) { hidePeek(true); openDetail(d); return; }
  showPeek(d);
}
function showPeek(d) {   // the address bar names the shown listing (?id=), without a history step
  peeked = d;
  fillSlots(peek, d);
  peek.hidden = false;
  if (linkedId() !== d.id) history.replaceState(null, "", `?id=${encodeURIComponent(d.id)}`);
  if (!map?.getLayer("pin-selected")) return;   // map still loading: its load handler calls back
  markPin(d);
  const r = peek.getBoundingClientRect(), m = map.getContainer().getBoundingClientRect();
  focusPin(d, { bottom: m.bottom - r.top, top: 0, left: 0, right: 0 });
}
function hidePeek(keepUrl = false) {
  if (!peek || peek.hidden) return;
  peek.hidden = true; peeked = null;
  if (!keepUrl && linkedId() && !detail.open) history.replaceState(null, "", location.pathname);
  if (!detail.open) markPin(null);
}
function wirePeek() {
  if (!peek) return;
  const full = () => { const d = peeked; hidePeek(true); if (d) openDetail(d); };   // closing it comes back here
  let y0 = null;
  peek.addEventListener("pointerdown", e => { y0 = e.clientY; peek.setPointerCapture(e.pointerId); });   // keep the swipe's end
  peek.addEventListener("pointerup", e => {   // swipe up (40px+) opens the full card
    if (y0 != null && y0 - e.clientY > 40) { y0 = null; full(); }
  });
  peek.addEventListener("click", e => {
    if (e.target.closest(".directions-link")) return;   // Directions opens Google Maps
    e.preventDefault();
    full();
  });
  addEventListener("keydown", e => { if (e.key === "Escape") hidePeek(); });
  // The full card: a swipe down (with its content scrolled to the top) collapses it back to the
  // short card, like a tap on the map outside it (closing steps back to the short card's URL).
  let t0 = null;
  detail.addEventListener("touchstart", e => {
    t0 = PHONE.matches && $(".detail__grid", detail).scrollTop <= 0 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
  }, { passive: true });
  detail.addEventListener("touchend", e => {
    if (!t0) return;
    const t = e.changedTouches[0], dy = t.clientY - t0.y, dx = Math.abs(t.clientX - t0.x);
    t0 = null;
    if (dy > 60 && dy > dx * 1.5) detail.close();
  });
}

// A building with several units (user 2026-12-03): its pin opens a list of the units' short cards
// (price, unit address + safety, PATH). Wider screens: a floating panel; phones: a bottom sheet
// about 1.8 cards tall that scrolls, its top/bottom edge fading while there is more. A card opens
// that unit's full card.
let group = null, groupList = null;
function wireGroup() {
  if (!peek) return;
  group = Object.assign(document.createElement("section"), { className: "map-group", hidden: true });
  group.setAttribute("aria-label", "Units in this building");
  const head = Object.assign(document.createElement("div"), { className: "map-group__head" });
  head.append(Object.assign(document.createElement("h2"), { className: "map-group__title" }),
              Object.assign(document.createElement("button"), { type: "button", className: "map-group__close",
                                                                 ariaLabel: "Close", textContent: "×" }));
  groupList = Object.assign(document.createElement("div"), { className: "map-group__list" });
  group.append(head, groupList);
  peek.after(group);
  $(".map-group__close", group).addEventListener("click", () => hideGroup());
  groupList.addEventListener("scroll", fadeGroupEdges, { passive: true });
  groupList.addEventListener("click", e => {
    if (e.target.closest(".directions-link")) return;   // Directions opens Google Maps
    const item = e.target.closest(".map-group__item");
    if (!item) return;
    e.preventDefault();
    const d = byId.get(item.dataset.id);
    hideGroup(true);
    openDetail(d);
  });
  addEventListener("keydown", e => { if (e.key === "Escape") hideGroup(); });
}
function showGroup(units) {
  if (detail.open) detail.close();
  hidePeek(true);
  const d0 = units[0];
  $(".map-group__title", group).textContent =
    `${d0.building_name || d0.street || d0.short_address || "This building"} · ${units.length} units`;
  groupList.replaceChildren(...units.map(d => {
    const item = Object.assign(document.createElement("article"), { className: "map-group__item" });
    item.dataset.id = d.id;
    item.append($(".card__body", peek).cloneNode(true));
    fillSlots(item, d);
    const u = unitLabel(d);
    $(".card__addr", item).textContent = `${d.street || d.short_address || ""}${u ? ` ${u}` : ""}`;
    return item;
  }));
  group.hidden = false;
  groupList.scrollTop = 0;
  // phones: the sheet shows ~1.8 cards, so the next one peeks out and invites a scroll
  const first = groupList.firstElementChild;
  if (first) group.style.setProperty("--item-h", `${first.offsetHeight + 10}px`);
  fadeGroupEdges();
  markPin(d0);
  if (map) {
    const r = group.getBoundingClientRect(), m = map.getContainer().getBoundingClientRect();
    focusPin(d0, PHONE.matches ? { bottom: m.bottom - r.top, top: 0, left: 0, right: 0 }
                               : { right: m.right - r.left, top: 0, bottom: 0, left: 0 });
  }
}
function hideGroup(keepPin = false) {
  if (!group || group.hidden) return;
  group.hidden = true;
  if (!keepPin && !detail.open) markPin(null);
}
function fadeGroupEdges() {   // fade an edge only while there is more to scroll that way
  const l = groupList, more = l.scrollHeight - l.clientHeight - l.scrollTop;
  l.style.setProperty("--fade-top", l.scrollTop > 2 ? "28px" : "0px");
  l.style.setProperty("--fade-bottom", more > 2 ? "36px" : "0px");
}

// Map filters sit behind the top-left "Filters" button. Wider screens: a floating vertical list
// (like the home page's sidebar), applied live. Phones: a panel over the whole map whose changes
// show after "Apply filters"; its close button puts back what was there.
function wireMapFilters() {
  const panel = $(".map-filters"), btn = $(".map-filters__open");
  if (!btn) return;
  let saved = null;
  const snapshot = () => [...form.elements].filter(el => el.name).map(el => [el, el.type === "checkbox" ? el.checked : el.value]);
  const close = () => { panel.removeAttribute("data-open"); btn.setAttribute("aria-expanded", "false"); };
  btn.addEventListener("click", () => {
    if (panel.hasAttribute("data-open")) { close(); return; }
    saved = snapshot();
    panel.setAttribute("data-open", ""); btn.setAttribute("aria-expanded", "true");
  });
  panel.addEventListener("click", e => {
    const a = e.target.closest("[data-action]")?.dataset.action;
    if (a === "filters-apply") { close(); apply(); }
    if (a === "filters-close") {
      if (PHONE.matches) for (const [el, v] of saved || []) el.type === "checkbox" ? el.checked = v : el.value = v;
      close(); apply();
    }
  });
}

// The navbar's real height (one line on desktop, two on phones) for the map page's floating cards.
const navbar = $(".navbar");
if (navbar) new ResizeObserver(() => document.documentElement.style.setProperty("--nav-h", `${navbar.offsetHeight}px`)).observe(navbar);

async function load() {
  try {
    const [partial, r] = await Promise.all([
      fetch("/partials/detail.html").then(x => x.text()),
      fetch(`${SUPABASE_URL}/rest/v1/listings?select=${COLUMNS}`,
            { headers: { apikey: SUPABASE_ANON_KEY, Authorization: `Bearer ${SUPABASE_ANON_KEY}` } }),
    ]);
    document.body.insertAdjacentHTML("beforeend", partial);
    detail = $("#detail");
    wireDetail();
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const rows = (await r.json()).filter(d => d.legit_label !== "likely-scam")
      .sort((a, b) => (ORDER[a.area_tier] ?? 3) - (ORDER[b.area_tier] ?? 3) || (b.fit_score ?? -1) - (a.fit_score ?? -1));
    rows.forEach(d => byId.set(d.id, d));
    window.REGISTRY_ROWS = rows;   // navbar search (search.js) reuses these instead of fetching again
    if (PAGE === "map") initMap(rows); else initList(rows);
    addEventListener("popstate", syncFromUrl);
    syncFromUrl();
  } catch (e) {
    console.error(e);
    bind("count", "Couldn't load listings. Try again shortly.");
  }
}
load();
