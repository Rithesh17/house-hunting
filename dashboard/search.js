// Search bar: fuzzy match over each listing's building name and address, top 5 shown as compact
// listing rows (the list card without photos or Directions). Picking one opens its detail view in
// place (list / map pages, via registry.js), or goes to /?id=<id> elsewhere. Matching runs in the
// browser; no extra service.
// Where it sits (user 2026-12-05): home page = above the filters (desktop: top of the sidebar;
// phones: under the title, above the Filters / Sort toggles); map = the toolbar beside the Filters
// button (phones: a floating bar above Filters and the safety legend); other pages = the navbar.
// Map only: the last row "Show <address> on the map" looks the typed address up (OpenStreetMap
// Nominatim, one request per explicit pick, never while typing) and drops a plain pin with a box
// giving the address and the safety rating of the map area it falls in.
(() => {
  const cfg = window.REGISTRY_CONFIG, nav = document.querySelector(".navbar");
  if (!cfg || !nav) return;
  const MAX = 5;
  const COLS = "id,building_name,street,short_address,address,locality,price,bedrooms,bathrooms," +
               "path_station,path_miles,legit_score,fit_score,legit_label";
  const PAGE = document.body.dataset.page;
  const home = PAGE === "list" && document.querySelector(".browse");
  const toolbar = PAGE === "map" && document.querySelector(".map-toolbar");

  const box = Object.assign(document.createElement("div"), { className: "search" });
  box.setAttribute("role", "search");
  box.innerHTML = `
    <input class="search__input" type="search" placeholder="${toolbar ? "Search address, building or any street" : "Search address or building"}"
           autocomplete="off" spellcheck="false" role="combobox" aria-label="Search listings by address or building name"
           aria-expanded="false" aria-controls="search-results" aria-autocomplete="list" />
    <ul class="search__results" id="search-results" role="listbox" aria-label="Matching listings" hidden></ul>`;
  if (home) { box.classList.add("search--page"); home.prepend(box); }
  else if (toolbar) { box.classList.add("search--map"); toolbar.append(box); }
  else nav.append(box);
  const input = box.querySelector(".search__input"), list = box.querySelector(".search__results");

  // --- data: reuse the page's rows when registry.js loaded them, else fetch once -------
  let loading = null, index = null;
  const rows = () => window.REGISTRY_ROWS ? Promise.resolve(window.REGISTRY_ROWS)
    : (loading ||= fetch(`${cfg.url}/rest/v1/listings?select=${COLS}`,
                         { headers: { apikey: cfg.key, Authorization: `Bearer ${cfg.key}` } })
        .then(r => r.ok ? r.json() : []).then(r => r.filter(d => d.legit_label !== "likely-scam")));

  // --- fuzzy matching ------------------------------------------------------------------
  const ABBR = { street: "st", avenue: "ave", av: "ave", boulevard: "blvd", drive: "dr", place: "pl",
                 road: "rd", lane: "ln", court: "ct", terrace: "ter", square: "sq", parkway: "pkwy",
                 north: "n", south: "s", east: "e", west: "w", saint: "st", mount: "mt" };
  const norm = s => (s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
                              .replace(/[^a-z0-9]+/g, " ").trim();
  const words = s => norm(s).split(" ").filter(Boolean).map(w => ABBR[w] || w);
  // edit distance <= 1 (one insert, delete, substitute or adjacent swap)
  function near(a, b) {
    if (a === b) return true;
    if (Math.abs(a.length - b.length) > 1) return false;
    let i = 0;
    while (i < a.length && i < b.length && a[i] === b[i]) i++;
    if (a.length === b.length)
      return a.slice(i + 1) === b.slice(i + 1) ||
             (a[i] === b[i + 1] && a[i + 1] === b[i] && a.slice(i + 2) === b.slice(i + 2));
    return a.length > b.length ? a.slice(i + 1) === b.slice(i) : a.slice(i) === b.slice(i + 1);
  }
  function wordScore(q, ws) {
    const digits = /\d/.test(q);   // house / unit numbers: exact or prefix only (112 must not match 122)
    let best = 0;
    for (const w of ws) {
      let s = 0;
      if (w === q) s = 3;
      else if (w.startsWith(q)) s = 2.4;
      else if (!digits && q.length >= 3 && w.includes(q)) s = 1.4;
      else if (!digits && q.length >= 4 && (near(q, w) || near(q, w.slice(0, q.length)))) s = 1.1;
      if (s > best) best = s;
    }
    return best;
  }
  function buildIndex(data) {
    return data.map(d => {
      const addr = [d.address || d.short_address || d.street, d.locality].filter(Boolean).join(" ");
      return { d, name: words(d.building_name), addr: words(addr),
               flat: ` ${norm(d.building_name)} ${norm(addr)} `.replace(/\s+/g, " ") };
    });
  }
  function search(q) {
    const qs = words(q), phrase = norm(q);
    if (!qs.length) return [];
    const out = [];
    for (const e of index) {
      let total = 0;
      for (const t of qs) {
        const s = Math.max(wordScore(t, e.name) * 1.15, wordScore(t, e.addr));
        if (!s) { total = 0; break; }   // every typed word must match something
        total += s;
      }
      if (!total) continue;
      if (phrase.length > 2 && e.flat.includes(` ${phrase}`)) total += 2;   // typed in order
      out.push([total, e.d]);
    }
    return out.sort((a, b) => b[0] - a[0] || (b[1].fit_score ?? 0) - (a[1].fit_score ?? 0))
              .slice(0, MAX).map(x => x[1]);
  }

  // --- results: the list card's details, minus photos and the Directions button ---------
  const money = v => `$${Math.round(v).toLocaleString("en-US")}`;
  const el = (tag, cls, text) => Object.assign(document.createElement(tag), cls ? { className: cls } : {},
                                               text != null ? { textContent: text } : {});
  function row(d, i) {
    const li = el("li", "search__item");
    Object.assign(li, { id: `search-opt-${i}` });
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", "false");
    const a = el("a", "search__link");
    a.href = `/?id=${encodeURIComponent(d.id)}`;
    a.tabIndex = -1;
    // line 1: name / address (what the viewer searched for); line 2: price + beds/baths
    const addr = d.short_address || d.address || d.street || "";
    const title = el("span", "search__title");
    if (d.building_name) title.append(el("span", "search__name", d.building_name), el("span", "search__addr", addr));
    else title.append(el("span", "search__name", addr));
    a.append(title);
    const top = el("span", "search__top");
    const price = el("span", "search__price", d.price == null ? "Price on request" : money(d.price));
    if (d.price != null) price.append(el("span", "price__per", "/mo"));
    top.append(price, el("span", "beds", `${d.bedrooms ?? "–"} bd / ${d.bathrooms ?? "–"} ba`));
    a.append(top);
    const meta = el("span", "search__meta");
    if (d.path_station) {
      const p = el("span", "search__path");
      const logo = Object.assign(new Image(), { className: "path-info__logo", src: "/icons/Path_logo.png", alt: "PATH" });
      p.append(logo, el("span", null, d.path_miles != null && d.path_miles < 0.1 ? `Next to ${d.path_station}`
                                     : `${d.path_station} ${d.path_miles?.toFixed(1) ?? ""} mi`));
      meta.append(p);
    }
    const scores = el("span", "scores");
    for (const [label, v] of [["Trust", d.legit_score], ["Match", d.fit_score]]) {
      if (v == null) continue;
      const s = el("span", "score", String(Math.round(v)));
      s.dataset.label = label;
      s.style.setProperty("--score", v);
      scores.append(s);
    }
    meta.append(scores);
    a.append(meta);
    li.append(a);
    li.addEventListener("mousedown", e => e.preventDefault());   // keep focus in the box
    li.addEventListener("click", e => { if (!(e.ctrlKey || e.metaKey || e.shiftKey || e.button)) { e.preventDefault(); pick(d); } });
    return li;
  }

  let hits = [], active = -1;
  function show(open) {
    list.hidden = !open;
    input.setAttribute("aria-expanded", String(open));
    if (!open) { active = -1; input.removeAttribute("aria-activedescendant"); }
  }
  function setActive(i) {
    const items = list.querySelectorAll(".search__item");
    if (!items.length) return;
    active = (i + items.length) % items.length;
    items.forEach((li, k) => li.setAttribute("aria-selected", String(k === active)));
    input.setAttribute("aria-activedescendant", items[active].id);
    items[active].scrollIntoView({ block: "nearest" });
  }
  // map only: the last row offers to find the typed text as an address
  function addressRow(q, i) {
    const li = el("li", "search__item search__item--place");
    Object.assign(li, { id: `search-opt-${i}` });
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", "false");
    const a = el("a", "search__link search__link--place");
    a.href = "#";
    a.tabIndex = -1;
    a.append(el("span", "search__place-icon"), el("span", "search__place-text"));
    a.lastChild.append("Show ", el("strong", null, q), " on the map");
    li.append(a);
    li.addEventListener("mousedown", e => e.preventDefault());
    li.addEventListener("click", e => { e.preventDefault(); lookUp(q); });
    return li;
  }
  async function update() {
    const q = input.value.trim();
    if (!q) { show(false); return; }
    if (!index) index = buildIndex(await rows());
    if (input.value.trim() !== q) return;   // typed on while the data loaded
    hits = search(q);
    const items = hits.map(row);
    if (toolbar && q.length >= 3) items.push(addressRow(q, items.length));
    else if (!hits.length) items.push(el("li", "search__empty", "No matching listings"));
    list.replaceChildren(...items);
    active = -1;
    show(true);
  }
  function pick(d) {
    show(false);
    input.blur();
    clearPlace();
    // list / map page: open the detail view in place (registry.js); elsewhere, go to the listing
    if (typeof openDetail === "function" && typeof byId !== "undefined" && byId.has(d.id)) openDetail(byId.get(d.id));
    else location.href = `/?id=${encodeURIComponent(d.id)}`;
  }

  input.addEventListener("input", update);
  input.addEventListener("focus", () => { if (input.value.trim()) update(); else rows(); });   // warm the data
  input.addEventListener("keydown", e => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (list.hidden) { update(); return; }
      e.preventDefault();
      setActive(active + (e.key === "ArrowDown" ? 1 : -1));
    } else if (e.key === "Enter") {
      const q = input.value.trim();
      // a highlighted row, else the best listing, else (map) the typed address
      if (active >= hits.length && toolbar) { e.preventDefault(); lookUp(q); return; }
      const d = hits[active >= 0 ? active : 0];
      if (d && !list.hidden) { e.preventDefault(); pick(d); }
      else if (toolbar && q.length >= 3) { e.preventDefault(); lookUp(q); }
    } else if (e.key === "Escape") {
      if (!list.hidden) { e.preventDefault(); show(false); } else input.value = "";
    }
  });
  input.addEventListener("blur", () => show(false));

  // --- map: look an address up and pin it with its area's safety rating -----------------
  // Nominatim (free, OpenStreetMap): one request per explicit "Show on the map", limited to the
  // search region; the rating comes from the same safety-areas.geojson the map draws.
  const REGION_BOX = "-74.125,40.800,-73.985,40.655";   // viewbox: west,north,east,south (JC, Hoboken, Weehawken, UC, WNY)
  const TIER_LABEL = { ok: "Safe", mostly: "Mostly safe", caution: "Caution", avoid: "Avoid" };
  let areas = null, marker = null, popup = null, lastLookup = 0;
  const loadAreas = () => areas ||= fetch("/safety-areas.geojson").then(r => r.ok ? r.json() : { features: [] })
    .then(g => g.features.filter(f => f.properties.kind === "region")).catch(() => []);
  function inRing(x, y, ring) {   // ray casting
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i], [xj, yj] = ring[j];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  const inPolygon = (x, y, rings) => inRing(x, y, rings[0]) && !rings.slice(1).some(h => inRing(x, y, h));
  async function areaAt(lng, lat) {
    for (const f of await loadAreas()) {
      const g = f.geometry, polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
      if (polys.some(p => inPolygon(lng, lat, p))) return f.properties;
    }
    return null;
  }
  function clearPlace() { popup?.remove(); marker?.remove(); popup = marker = null; }
  function placeLabel(r) {   // "15 Saint Pauls Avenue, Jersey City" from Nominatim's parts
    const a = r.address || {};
    const street = [a.house_number, a.road || a.pedestrian || a.footway].filter(Boolean).join(" ");
    const town = a.city || a.town || a.village || a.suburb || a.county;
    return [street || r.name, town].filter(Boolean).join(", ") || r.display_name;
  }
  async function lookUp(q) {
    const m = typeof map !== "undefined" ? map : null;
    if (!m || !q) return;
    show(false);
    input.blur();
    const wait = 1100 - (Date.now() - lastLookup);   // Nominatim's limit: one request a second
    if (wait > 0) await new Promise(r => setTimeout(r, wait));
    lastLookup = Date.now();
    const url = "https://nominatim.openstreetmap.org/search?" + new URLSearchParams({
      q, format: "jsonv2", addressdetails: "1", limit: "1", countrycodes: "us", viewbox: REGION_BOX, bounded: "1" });
    let r = null;
    try { r = (await fetch(url, { headers: { "Accept-Language": "en" } }).then(x => x.ok ? x.json() : []))[0]; }
    catch { r = null; }
    clearPlace();
    if (typeof detail !== "undefined" && detail?.open) detail.close();
    if (!r) { showNotFound(q); return; }
    const lng = +r.lon, lat = +r.lat, area = await areaAt(lng, lat);
    const card = el("div", "place-card");
    card.append(el("p", "place-card__addr", placeLabel(r)));
    const line = el("p", "place-card__safety");
    if (area) {
      const tag = el("span", "safety-tag", TIER_LABEL[area.tier] || area.tier);
      tag.dataset.tier = area.tier;
      line.append(tag, el("span", "place-card__hood", area.name));
    } else line.append(el("span", "place-card__hood", "Outside the rated areas"));
    card.append(line);
    // red: a looked-up address, not a listing (user 2026-12-05)
    marker = new maplibregl.Marker({ color: "#d4453b" }).setLngLat([lng, lat]).addTo(m);
    popup = new maplibregl.Popup({ offset: [0, -40], className: "place-tip", maxWidth: "280px", closeOnClick: false })
      .setLngLat([lng, lat]).setDOMContent(card).addTo(m);
    popup.on("close", () => { marker?.remove(); marker = null; });
    marker.getElement().addEventListener("click", e => { e.stopPropagation(); if (popup && !popup.isOpen()) popup.addTo(m); });
    m.easeTo({ center: [lng, lat], zoom: Math.max(m.getZoom(), 15.5), duration: 700 });
  }
  function showNotFound(q) {
    list.replaceChildren(el("li", "search__empty", `Couldn't find "${q}" around Jersey City or Hoboken`));
    show(true);
    setTimeout(() => show(false), 3500);
  }
})();
