const data = window.INVENTORY;

const FILTERS = [
  ["flats", "Flats"],
  ["commercial", "Commercial"],
  ["plots", "Plots"],
  ["registered", "No sales return"],
  ["uncounted", "No unit count"],
  ["all", "All projects"],
];

const state = {
  stock: "flats",
  q: "",
  includeInconsistent: false,
  showDup: false,
  sort: "unsold",
  dir: "desc",
  open: null,
  area: null,
  horizon: "",
  bhk: "",
  sqft: "",
  price: "",
};

const HORIZONS = [
  ["", "All dates"],
  ["3", "Next 3 months"],
  ["6", "Next 6 months"],
  ["12", "Next 1 year"],
];

const BHKS = [
  ["", "Any"],
  ["1", "1 BHK"],
  ["2", "2 BHK"],
  ["3", "3 BHK"],
  ["4", "4 BHK"],
  ["5", "5+ BHK"],
  ["unknown", "Unknown", "Bedroom count is not on the filing"],
];

const PRICES = [
  ["", "Any"],
  ["50", "Under 50 lakh"],
  ["75", "50–75 lakh"],
  ["100", "75 lakh–1 crore"],
  ["150", "1–1.5 crore"],
  ["150+", "1.5 crore+"],
  ["unknown", "No price", "No advertised asking price"],
];

const SIZES = [
  ["", "Any size"],
  ["600", "Under 600"],
  ["900", "600–900"],
  ["1200", "900–1,200"],
  ["1800", "1,200–1,800"],
  ["1800+", "1,800+"],
  ["unknown", "Unknown", "Carpet area is not on the filing"],
];

const SQFT_PER_SQM = 10.7639104167;

const fmt = (n) => (n === null || n === undefined || n === "" ? "—" : Number(n).toLocaleString("en-IN"));

function isInconsistent(r) {
  return /sales|quarter/i.test(r.flag || "");
}

function matchesStock(r) {
  if (state.stock === "all") return true;
  if (state.stock === "plots") return (r.plots_unsold || 0) > 0;
  return r.stock === state.stock;
}

function visible(opts = {}) {
  const q = state.q.trim().toLowerCase();
  return data.filter((r) => {
    if (!matchesStock(r)) return false;
    if (!state.showDup && r.duplicate) return false;
    if (!state.includeInconsistent && isInconsistent(r)) return false;
    if (!opts.ignoreArea && state.area && r.area !== state.area) return false;
    if (!opts.ignoreHorizon && !inHandoverWindow(r)) return false;
    if (!matchesHome(r)) return false;
    if (!q) return true;
    return [r.name, r.promoter, r.location, r.area, r.reg, r.district].join(" ").toLowerCase().includes(q);
  });
}

function quarterRank(q) {
  const order = { "Jan–Mar": 1, "Apr–Jun": 2, "Jul–Sep": 3, "Oct–Dec": 4 };
  const m = (q || "").match(/(Jan–Mar|Apr–Jun|Jul–Sep|Oct–Dec) (\d{4})/);
  if (!m) return 0;
  return Number(m[2]) * 10 + order[m[1]];
}

function sortValue(r) {
  if (state.sort === "name") return r.name.toLowerCase();
  if (state.sort === "sold") return (state.stock === "plots" ? r.plots_sold : r.sold) ?? -1;
  if (state.sort === "total") return (state.stock === "plots" ? r.plots : (r.total ?? r.registered_units)) ?? -1;
  if (state.sort === "plots") return r.plots_unsold ?? -1;
  if (state.sort === "quarter") return quarterRank(r.quarter);
  if (state.sort === "handover") return handoverRank(r);
  if (state.sort === "builder") return r.builder_n || 0;
  if (state.sort === "popularity") {
    if (r.popularity == null) return state.dir === "desc" ? -1 : 101;
    return r.popularity;
  }
  if (state.sort === "risk") {
    const risk = riskScore(r);
    if (!risk) return state.dir === "desc" ? -1 : 101;
    return risk.score;
  }
  if (state.sort === "location") {
    const location = locationScore(r);
    if (!location) return state.dir === "desc" ? -1 : 101;
    return location.score;
  }
  if (state.sort === "completion") {
    if (r.completion == null) return state.dir === "desc" ? -1 : 101;
    return r.completion;
  }
  if (state.sort === "money") {
    const rank = { red: 3, yellow: 2, green: 1 };
    if (!r.money || !rank[r.money.level]) return state.dir === "desc" ? 0 : 4;
    return rank[r.money.level];
  }
  if (state.sort === "certs") {
    const count = certCount(r);
    if (count == null) return state.dir === "desc" ? -1 : 6;
    return count;
  }
  if (state.sort === "approvals") {
    const count = approvalCount(r);
    if (count == null) return state.dir === "desc" ? -1 : 7;
    return count;
  }
  if (state.stock === "plots") return r.plots_unsold ?? -1;
  if (state.stock === "registered") return r.registered_units ?? -1;
  return r.unsold ?? r.plots_unsold ?? r.registered_units ?? -1;
}

function sorted(rows) {
  const dir = state.dir === "asc" ? 1 : -1;
  return rows.slice().sort((a, b) => {
    const av = sortValue(a);
    const bv = sortValue(b);
    if (typeof av === "string") return av.localeCompare(bv) * dir;
    return (av - bv) * dir;
  });
}

function sum(rows, key) {
  return rows.reduce((s, r) => s + (Number(r[key]) || 0), 0);
}

function renderHero(rows) {
  const hero = document.getElementById("hero");
  let stats;
  if (state.stock === "plots") {
    stats = [
      [fmt(sum(rows, "plots_unsold")), "Unsold plots", "rust"],
      [fmt(sum(rows, "plots")), "Plots on file", ""],
      [fmt(sum(rows, "plots_sold")), "Plots reported sold", "pine"],
      [fmt(rows.length), "Projects", ""],
    ];
  } else if (state.stock === "registered") {
    const withUnits = rows.filter((r) => r.registered_units);
    stats = [
      [fmt(sum(withUnits, "registered_units")), "Flats on the registration form", ""],
      [fmt(withUnits.length), "Projects with a unit count", ""],
      [fmt(rows.length - withUnits.length), "Forms with no unit count", ""],
      [fmt(rows.length), "Projects with no sales return", ""],
    ];
  } else if (state.stock === "uncounted") {
    stats = [
      [fmt(rows.length), "Projects with no public unit count", ""],
      ["—", "Unsold", ""],
      ["—", "Sold", ""],
      ["—", "Total", ""],
    ];
  } else {
    const flats = rows.filter((r) => r.unsold !== null && r.unsold !== undefined);
    stats = [
      [fmt(sum(flats, "unsold")), "Unsold flats", "rust"],
      [fmt(sum(flats, "total")), "Flats on file", ""],
      [fmt(sum(flats, "sold")), "Flats reported sold", "pine"],
      [fmt(flats.length), "Projects", ""],
    ];
  }
  hero.innerHTML = stats.map(([value, label, tone]) =>
    `<div class="stat"><span class="value ${tone}">${value}</span><span class="label">${label}</span></div>`
  ).join("");
}

function bedroomCount(unit) {
  const n = Number(unit.bhk);
  if (!Number.isFinite(n) || n < 1 || n > 12) return null;
  if (Math.abs(n * 2 - Math.round(n * 2)) > 0.05) return null;
  return Math.floor(n);
}

function carpetSqft(unit) {
  const n = Number(unit.carpet);
  if (!Number.isFinite(n) || n <= 0) return null;
  return n * SQFT_PER_SQM;
}

function sizeMatches(sqft, id) {
  if (!id) return true;
  if (sqft == null) return false;
  if (id === "600") return sqft < 600;
  if (id === "900") return sqft >= 600 && sqft < 900;
  if (id === "1200") return sqft >= 900 && sqft < 1200;
  if (id === "1800") return sqft >= 1200 && sqft < 1800;
  return sqft >= 1800;
}

function bedroomBucket(unit) {
  const beds = bedroomCount(unit);
  if (beds == null) return null;
  return beds >= 5 ? "5" : String(beds);
}

function priceBounds(id) {
  if (id === "50") return [0, 4999999];
  if (id === "75") return [5000000, 7500000];
  if (id === "100") return [7500000, 10000000];
  if (id === "150") return [10000000, 15000000];
  if (id === "150+") return [15000000, Infinity];
  return null;
}

function askingConfigs(row, bhk) {
  const hit = askingData && askingData[row.reg];
  const quotes = hit ? (hit.quotes || (hit.configs ? [{ configs: hit.configs }] : [])) : [];
  const configs = quotes.flatMap((quote) => quote.configs || []);
  if (!bhk) return configs;
  return configs.filter((item) => (bhk === "5" ? Number(item.bhk) >= 5 : item.bhk === bhk));
}

function priceMatches(row, bhk) {
  if (!state.price) return true;
  const priced = askingConfigs(row, bhk).filter((item) => item.min != null && item.max != null);
  if (state.price === "unknown") return priced.length === 0;
  const [low, high] = priceBounds(state.price);
  return priced.some((item) => item.min <= high && item.max >= low);
}

function matchesHome(r) {
  if (!state.bhk && !state.sqft && !state.price) return true;
  if (!state.bhk && !state.sqft) return priceMatches(r, null);
  const units = r.units || [];
  const statedBeds = units.some((unit) => bedroomBucket(unit) != null);
  const statedSize = units.some((unit) => carpetSqft(unit) != null);
  if (state.bhk === "unknown" && statedBeds) return false;
  if (state.sqft === "unknown" && statedSize) return false;
  if (state.bhk === "unknown" && (!state.sqft || state.sqft === "unknown")) return priceMatches(r, null);
  if (state.sqft === "unknown" && !state.bhk) return priceMatches(r, null);
  if (state.bhk === "unknown") return priceMatches(r, null) && units.some((unit) => sizeMatches(carpetSqft(unit), state.sqft));
  if (state.sqft === "unknown") return priceMatches(r, state.bhk) && units.some((unit) => bedroomBucket(unit) === state.bhk);
  return units.some((unit) => {
    if (state.bhk && bedroomBucket(unit) !== state.bhk) return false;
    if (!sizeMatches(carpetSqft(unit), state.sqft)) return false;
    return priceMatches(r, state.bhk || bedroomBucket(unit));
  });
}

function renderChoice(hostId, options, key, attr) {
  const host = document.getElementById(hostId);
  const saved = state[key];
  host.innerHTML = options.map(([id, label, title]) => {
    state[key] = id;
    const n = visible({ ignoreArea: true }).length;
    const count = key === "price" && !askingData ? "—" : n.toLocaleString("en-IN");
    const on = saved === id;
    const tip = title ? ` title="${escapeHtml(title)}"` : "";
    return `<button type="button" role="tab" data-${attr}="${id}" aria-selected="${on}"${tip}><span>${label}</span><span class="count">${count}</span></button>`;
  }).join("");
  state[key] = saved;
}

function renderHorizon() {
  const host = document.getElementById("horizon");
  const saved = state.horizon;
  host.innerHTML = HORIZONS.map(([id, label]) => {
    state.horizon = id;
    const n = visible({ ignoreArea: true }).length;
    const on = saved === id;
    return `<button type="button" role="tab" data-horizon="${id}" aria-selected="${on}"><span>${label}</span><span class="count">${n.toLocaleString("en-IN")}</span></button>`;
  }).join("");
  state.horizon = saved;
}

function renderFilters() {
  const host = document.getElementById("filters");
  host.innerHTML = FILTERS.map(([id, label]) => {
    const saved = state.stock;
    state.stock = id;
    const n = visible({ ignoreArea: true }).length;
    state.stock = saved;
    const on = state.stock === id;
    return `<button type="button" role="tab" data-stock="${id}" aria-selected="${on}"><span>${label}</span><span class="count">${n.toLocaleString("en-IN")}</span></button>`;
  }).join("");
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function handoverParts(r) {
  if (!r.handover) return null;
  const [dd, mm, yyyy] = r.handover.split("-").map(Number);
  if (!yyyy || !mm) return null;
  const label = `${MONTHS[mm - 1]} ${yyyy}`;
  const past = new Date(yyyy, mm - 1, dd) < new Date(2026, 11, 1);
  return { label, past };
}

function inHandoverWindow(r) {
  if (!state.horizon) return true;
  if (!r.handover) return false;
  const [dd, mm, yyyy] = r.handover.split("-").map(Number);
  if (!yyyy || !mm) return false;
  const when = new Date(yyyy, mm - 1, dd);
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const end = new Date(start);
  end.setMonth(end.getMonth() + Number(state.horizon));
  return when >= start && when <= end;
}

function handoverRank(r) {
  if (!r.handover) return 0;
  const [dd, mm, yyyy] = r.handover.split("-").map(Number);
  if (!yyyy || !mm) return 0;
  return yyyy * 10000 + mm * 100 + dd;
}

function handoverLine(r) {
  const when = handoverParts(r);
  if (!when) return "Not ready · no handover date on the form";
  return when.past ? `Not ready · filed ${when.label} has passed` : `Not ready · handover filed ${when.label}`;
}

function handoverNote(r) {
  const when = handoverParts(r);
  const base = "The register has no completion or occupancy certificate, so this is not ready to move.";
  if (!when) return `No likely completion date is on the registration form. ${base}`;
  if (when.past) return `The promoter filed ${when.label}, and that date has passed. ${base}`;
  return `The promoter filed ${when.label} as the likely completion. ${base}`;
}

function popularityNote(r) {
  const when = handoverParts(r);
  if (r.popularity == null && r.unsold === 0) {
    return "No popularity score. Nothing is left unsold, so it is out of stock and left out of the ranking.";
  }
  if (r.popularity == null && when && when.past) {
    return "No popularity score. The filed handover is before this month, so it is left out of the ranking.";
  }
  if (r.popularity == null) return "No popularity score. This filing has no unit total, no handover date, or sales that do not add up.";
  return `Popular ${r.popularity} of 100. Among projects handing over this month or later, 100 is the most popular and 0 is the least.`;
}

const RISK_ASOF = new Date(2026, 11, 1);

function monthsUntilHandover(handover) {
  if (!handover) return null;
  const [dd, mm, yyyy] = handover.split("-").map(Number);
  if (!yyyy || !mm) return null;
  return (new Date(yyyy, mm - 1, dd) - RISK_ASOF) / (1000 * 60 * 60 * 24 * 30.4375);
}

function riskScore(r) {
  if (isInconsistent(r) || r.duplicate) return null;
  if (r.land !== "free" && r.land !== "charged") return null;
  if (r.cases !== "none" && r.cases !== "pending") return null;
  let score = 0;
  const reasons = [];
  const add = (points, reason) => {
    score += points;
    reasons.push(reason);
  };
  if (r.land === "charged") add(70, "Land is charged");
  if (r.cases === "pending") add(70, "A case is pending");
  const money = r.money;
  const moneyMissing = !money;
  if (money && money.level === "red") add(35, "Under 40% of buyers' money is recorded as spent");
  else if (money && money.level === "yellow") add(15, "Between 40% and 75% of buyers' money is recorded as spent");
  else if (money && money.collected < 1 && money.spent < 1) add(8, "Under 1 lakh collected and under 1 lakh spent");
  const comp = r.completion;
  const months = monthsUntilHandover(r.handover);
  if (months != null && months < 0 && comp != null && comp < 40) add(35, "Handover has passed and the building is under 40%");
  else if (months != null && months < 0 && comp != null && comp < 75) add(15, "Handover has passed and the building is under 75%");
  else if (months != null && months <= 12 && comp != null && comp < 40) add(15, "Handover is inside a year and the building is under 40%");
  else if (months != null && months < 0 && comp == null) add(15, "Handover has passed and there is no architect's percent");
  else if (comp == null) add(8, "No architect's percent");
  if (moneyMissing && comp == null) add(20, "No money figures and no architect's percent");
  else if (moneyMissing) add(8, "No money figures");
  const fire = (r.nocs || []).find((item) => item.name === "Fire");
  if (fire && fire.status === "No") add(10, "Fire is marked No");
  if ((r.builder_n || 0) >= 3 && !(r.builder_oc > 0)) add(5, "Three or more projects and none has an occupancy certificate");
  return { score: Math.min(100, score), reasons };
}

function riskBlankReason(r) {
  if (isInconsistent(r)) return "No risk score. The sales figures on this filing do not add up.";
  if (r.duplicate) return "No risk score. This registration is a duplicate.";
  if (r.land !== "free" && r.land !== "charged") return "No risk score. The non-encumbrance certificate was not read.";
  if (r.cases !== "none" && r.cases !== "pending") return "No risk score. The no-litigation certificate was not read.";
  return "";
}

function riskNote(r) {
  const blank = riskBlankReason(r);
  if (blank) return blank;
  const { score, reasons } = riskScore(r);
  if (!reasons.length) return `Risk ${score} of 100. 0 is the least risk and 100 is the most. Nothing on this filing added points.`;
  return `Risk ${score} of 100. 0 is the least risk and 100 is the most. ${reasons.join(". ")}.`;
}

const PLACE_CAPS = {
  hospital: 6,
  school: 4,
  supermarket: 3,
  gym: 4,
  station: 12,
  airport: 40,
  center: 15,
};

const PLACE_LABELS = {
  hospital: "Hospital",
  school: "School",
  supermarket: "Supermarket",
  gym: "Gym",
  station: "Railway station",
  airport: "Airport",
  center: "Guwahati centre",
};

let placesData = null;
let placesPromise = null;
let geocodes = {};

function loadPlaces() {
  if (!placesPromise) {
    placesPromise = fetch("places.json", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null)
      .then((payload) => {
        placesData = payload && payload.center && payload.places ? payload : null;
        return placesData;
      });
  }
  return placesPromise;
}

function distanceKm(a, b) {
  const radius = 6371;
  const lat1 = (a.lat * Math.PI) / 180;
  const lat2 = (b.lat * Math.PI) / 180;
  const dlat = lat2 - lat1;
  const dlng = ((b.lng - a.lng) * Math.PI) / 180;
  const h = Math.sin(dlat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dlng / 2) ** 2;
  return 2 * radius * Math.asin(Math.min(1, Math.sqrt(h)));
}

function formatKm(km) {
  if (km < 1) return `${Math.max(1, Math.round(km * 1000))} m`;
  const rounded = Math.round(km * 10) / 10;
  return `${rounded.toLocaleString("en-IN")} km`;
}

function nearestPlace(list, pin) {
  let best = null;
  for (const place of list || []) {
    const km = distanceKm(pin, place);
    if (!best || km < best.km) best = { name: place.name || "", km };
  }
  return best;
}

function locationScore(row) {
  if (!placesData) return null;
  const pin = placed(row, geocodes);
  if (!pin) return null;
  const parts = ["hospital", "school", "supermarket", "gym", "station", "airport"].map((key) => {
    const hit = nearestPlace(placesData.places[key], pin);
    const cap = PLACE_CAPS[key];
    return {
      key,
      km: hit ? hit.km : null,
      name: hit ? hit.name : "",
      score: hit ? Math.round(100 * (1 - Math.min(hit.km, cap) / cap)) : 0,
    };
  });
  const centreKm = distanceKm(pin, placesData.center);
  parts.push({
    key: "center",
    km: centreKm,
    name: "",
    score: Math.round(100 * (1 - Math.min(centreKm, PLACE_CAPS.center) / PLACE_CAPS.center)),
  });
  return {
    score: Math.round(parts.reduce((sum, part) => sum + part.score, 0) / parts.length),
    parts,
    precise: pin.precise,
  };
}

function locationNote(row) {
  if (!placesData) return "Location score is still loading.";
  const location = locationScore(row);
  if (!location) return "No location score. This filing has no point on the map.";
  const lines = location.parts.map((part) => {
    if (part.km == null) return `${PLACE_LABELS[part.key]}: not mapped`;
    const named = part.name ? `, ${part.name}` : "";
    return `${PLACE_LABELS[part.key]} ${formatKm(part.km)}${named}`;
  });
  const from = location.precise
    ? "Distances are straight lines from the address on the filing."
    : "Distances are straight lines from the locality, because the street address is not pinned.";
  const centre = placesData.center;
  return `Location ${location.score} of 100. 100 is the closest. ${from} ${lines.join(". ")}. The centre of Guwahati is the OpenStreetMap point for the city, ${centre.lat.toFixed(4)}° N, ${centre.lng.toFixed(4)}° E. Places: OpenStreetMap.`;
}

let brokerNotes = [];
let askingData = null;
let askingPromise = null;

function loadBrokerNotes() {
  return fetch("/api/notes", { cache: "no-store" })
    .then((res) => (res.ok ? res.json() : { notes: [] }))
    .then((payload) => {
      brokerNotes = Array.isArray(payload.notes) ? payload.notes : [];
      return brokerNotes;
    })
    .catch(() => []);
}

function brokerNotesHtml(row) {
  const notes = brokerNotes.filter((note) => note.reg === row.reg || (
    note.tag === "builder" && note.builder && note.builder.toLowerCase() === (row.promoter || "").toLowerCase()
  ));
  if (!notes.length) return "";
  const lines = notes.map((note) => {
    const bits = [note.kind];
    if (note.bhk) bits.push(`${note.bhk} BHK`);
    if (note.floor) bits.push(`floor ${note.floor}`);
    if (note.facing) bits.push(note.facing);
    if (note.amount) bits.push(rupee(note.amount));
    if (note.text) bits.push(note.text);
    return bits.join(", ");
  });
  return `<p>Broker notes. ${escapeHtml(lines.join(". "))}.</p>`;
}

function loadAsking() {
  if (!askingPromise) {
    askingPromise = fetch("asking.json", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null)
      .then((payload) => {
        askingData = payload && payload.projects ? payload.projects : null;
        return askingData;
      });
  }
  return askingPromise;
}

function rupee(amount) {
  if (amount >= 10000000) {
    const value = Math.round((amount / 10000000) * 100) / 100;
    return `${value.toLocaleString("en-IN")} crore`;
  }
  const value = Math.round((amount / 100000) * 10) / 10;
  return `${value.toLocaleString("en-IN")} lakh`;
}

function askingSentence(source, configs) {
  const priced = configs.filter((item) => item.min);
  const unpriced = configs.filter((item) => !item.min).map((item) => `${item.bhk} BHK`);
  if (!priced.length && !unpriced.length) return "";
  const lines = priced.map((item) => {
    const price = item.min === item.max ? rupee(item.min) : `${rupee(item.min)} to ${rupee(item.max)}`;
    const count = item.listed === 1 ? "1 listing" : `${item.listed} listings`;
    return `${item.bhk} BHK ${price}, ${count}`;
  });
  const missing = unpriced.length ? ` ${unpriced.join(" and ")} ${unpriced.length === 1 ? "is" : "are"} listed without a price.` : "";
  return `Asking prices on ${source}, matched by the RERA number.${lines.length ? ` ${lines.join(". ")}.` : ""}${missing}`;
}

function askingNote(row) {
  const hit = askingData && askingData[row.reg];
  if (!hit) return "";
  const quotes = hit.quotes && hit.quotes.length ? hit.quotes : (hit.configs ? [{ source: "Magicbricks", configs: hit.configs }] : []);
  const lines = quotes.map((quote) => askingSentence(quote.source, quote.configs || [])).filter(Boolean);
  if (!lines.length) return "";
  return `${lines.join(" ")} These are advertised asking prices.`;
}

function builderLine(r) {
  if (!r.builder_n) return "";
  const projects = r.builder_n === 1 ? "1 project" : `${r.builder_n.toLocaleString("en-IN")} projects`;
  const occ = r.builder_oc
    ? `${r.builder_oc.toLocaleString("en-IN")} with an occupancy certificate`
    : "none with an occupancy certificate";
  return `${projects} on the register, ${occ}`;
}

function hasBuyer(r) {
  return Object.prototype.hasOwnProperty.call(r, "nocs");
}

function moneyTag(money) {
  if (!money) return "";
  if (money.level === "red") return "Little spent";
  if (money.level === "yellow") return "Partly spent";
  if (money.level === "green" && money.collected < 1 && money.spent < 1) return "Little collected";
  if (money.level === "green" && money.collected < 1) return "Spent";
  if (money.level === "green") return "Mostly spent";
  return "";
}

function certParts(r) {
  if (!hasBuyer(r) || !r.certs) return null;
  const readable = {
    architect: r.completion != null,
    engineer: r.infra_pct != null,
    encumbrance: r.land === "free" || r.land === "charged",
    litigation: r.cases === "none" || r.cases === "pending",
    jamabandi: true,
  };
  const labels = {
    architect: "architect’s letter",
    engineer: "engineer’s letter",
    encumbrance: "non-encumbrance certificate",
    litigation: "no-litigation certificate",
    jamabandi: "jamabandi",
  };
  return Object.keys(labels).map((key) => {
    const uploaded = !!r.certs[key];
    const counted = uploaded && readable[key];
    const reason = !uploaded ? "not uploaded" : counted ? "" : "could not be read";
    return { label: labels[key], counted, reason };
  });
}

function certCount(r) {
  const parts = certParts(r);
  if (!parts) return null;
  return parts.filter((part) => part.counted).length;
}

function approvalCount(r) {
  if (!hasBuyer(r) || !Array.isArray(r.nocs)) return null;
  return r.nocs.filter((item) => item.status === "Yes").length;
}

function buyerLine(r) {
  if (!hasBuyer(r)) return `<span class="buyer-line">Not read yet</span>`;
  const built = r.completion == null ? "Built —" : `Built ${r.completion}%`;
  const word = r.money ? moneyTag(r.money) : "Money —";
  const certs = certCount(r);
  const approvals = approvalCount(r);
  return `<span class="buyer-line"><span class="money ${r.money ? r.money.level : ""}">${escapeHtml(built)} · ${escapeHtml(word)}</span> <span class="buyer-counts">Certs ${certs}/5 · Approvals ${approvals}/6</span></span>`;
}

function certSentence(r) {
  const parts = certParts(r) || [];
  const counted = parts.filter((part) => part.counted).map((part) => part.label);
  const gaps = parts.filter((part) => !part.counted).map((part) => `${part.label} ${part.reason}`);
  if (!counted.length) return `None of the five certificates counted. ${gaps.join("; ")}.`;
  const held = `Counted: ${counted.join(", ")}.`;
  return gaps.length ? `${held} Not counted: ${gaps.join("; ")}.` : held;
}

function landSentence(r) {
  const land = !(r.certs && r.certs.encumbrance)
    ? "There is no non-encumbrance certificate"
    : r.land === "free"
      ? "The non-encumbrance certificate says the land is free of encumbrances"
      : r.land === "charged"
        ? "The non-encumbrance certificate records a charge"
        : r.land === "unreadable"
          ? "The non-encumbrance certificate could not be read"
          : "The non-encumbrance certificate could not be read";
  const cases = !(r.certs && r.certs.litigation)
    ? "the no-litigation certificate was not uploaded"
    : r.cases === "none"
      ? "the no-litigation certificate says no case is pending"
      : r.cases === "pending"
        ? "the no-litigation certificate says a case is pending"
        : "the no-litigation certificate could not be read";
  const both = r.land === "free" && r.cases === "none"
    ? "On these two letters the land is described as completely free. "
    : "These two letters do not both say the land is completely free. ";
  const dates = [];
  if (r.land_as_of) dates.push(`non-encumbrance ${r.land_as_of}`);
  if (r.cases_as_of) dates.push(`litigation search to ${r.cases_as_of}`);
  const notes = [r.land_note, r.cases_note].filter(Boolean).join(" ");
  return `${both}${land}, and ${cases}.${dates.length ? ` Dates: ${dates.join("; ")}.` : ""}${notes ? ` ${notes}` : ""}`;
}

function buyerDetail(r) {
  if (!hasBuyer(r)) {
    return `<p class="sub">This filing has not been read for completion, money, or certificates yet.</p>`;
  }
  const built = r.completion == null
    ? "No readable completion percent on the architect’s letter."
    : `Architect’s letter: ${r.completion}% complete${r.completion_as_of ? `, as of ${r.completion_as_of}` : ""}.`;
  const infra = r.infra_pct == null
    ? "No readable infrastructure percent on the engineer’s letter."
    : `Engineer’s letter: infrastructure ${r.infra_pct}%${r.infra_as_of ? `, as of ${r.infra_as_of}` : ""}.`;
  const money = r.money
    ? `<p class="money ${r.money.level}">${escapeHtml(moneyTag(r.money))}. ${escapeHtml(r.money.note)}${r.money.as_of ? ` Quarter ending ${escapeHtml(r.money.as_of)}.` : ""}</p>`
    : `<p>No quarterly cash figures.</p>`;
  const nocs = (r.nocs || []).map((item) => {
    const tone = item.status === "Yes" ? "yes" : item.status === "No" ? "no" : "";
    return `<li>${escapeHtml(item.name)} <strong class="${tone}">${escapeHtml(item.status)}</strong></li>`;
  }).join("");
  const units = (r.units || []).map((unit) => {
    const bhk = unit.bhk ? `${unit.bhk} BHK` : (unit.label || "Unit");
    const carpet = unit.carpet == null ? "carpet area not stated" : `${fmt(Math.round(unit.carpet * 10.7639104167))} sq ft carpet`;
    const towers = unit.towers == null ? "" : `, ${unit.towers} tower${Number(unit.towers) === 1 ? "" : "s"}`;
    return `<li>${escapeHtml(`${bhk}, ${carpet}, ${fmt(unit.count)} units${towers}`)}</li>`;
  }).join("");
  return `<p>${escapeHtml(built)} ${escapeHtml(infra)}</p>
    ${money}
    <p class="buyer-label">Approvals</p>
    <ul class="nocs">${nocs}</ul>
    <p>${escapeHtml(landSentence(r))}</p>
    <p>${escapeHtml(certSentence(r))}</p>
    <p class="buyer-label">What is for sale</p>
    ${units ? `<ul class="units">${units}</ul>` : `<p>No BHK or carpet area on the form.</p>`}`;
}

function columnFacts(r) {
  const when = handoverParts(r);
  const risk = riskScore(r);
  const location = locationScore(r);
  const heat = r.popularity == null ? "" : r.popularity >= 67 ? "green" : r.popularity >= 34 ? "yellow" : "red";
  const riskBand = !risk ? "" : risk.score <= 33 ? "low" : risk.score <= 66 ? "mid" : "high";
  const locationBand = !location ? "" : location.score >= 67 ? "green" : location.score >= 34 ? "yellow" : "red";
  const certs = certCount(r);
  const approvals = approvalCount(r);
  const cells = [
    ["Unsold", r.unsold === null || r.unsold === undefined ? fmt(r.registered_units) : fmt(r.unsold), ""],
    ["Popular", r.popularity == null ? "—" : fmt(r.popularity), heat ? `heat ${heat}` : ""],
    ["Risk", risk ? fmt(risk.score) : "—", riskBand ? `risk ${riskBand}` : ""],
    ["Location", location ? fmt(location.score) : "—", locationBand ? `heat ${locationBand}` : ""],
    ["Handover", when ? when.label : "—", when && when.past ? "late" : ""],
    ["Built", r.completion == null ? "—" : `${fmt(r.completion)}%`, ""],
    ["Money", r.money && moneyTag(r.money) ? moneyTag(r.money) : "—", r.money && moneyTag(r.money) ? `money ${r.money.level}` : ""],
    ["Certs", certs == null ? "—" : `${certs}/5`, ""],
    ["Approvals", approvals == null ? "—" : `${approvals}/6`, ""],
    ["Projects", r.builder_n ? fmt(r.builder_n) : "—", ""],
    ["Sold", fmt(r.sold), ""],
    ["Total", fmt(r.total ?? (r.stock === "registered" ? r.registered_units : null)), ""],
    ["Latest quarter", r.quarter || "—", ""],
    ["Place", r.area || r.location || "—", ""],
  ];
  return `<dl class="home-cols">${cells.map(([label, value, tone]) => `<div><dt>${label}</dt><dd class="${tone}">${escapeHtml(value)}</dd></div>`).join("")}</dl>`;
}

function homeFacts(r) {
  const bits = [];
  if (r.duplicate) bits.push(`<p class="flag">${escapeHtml(r.duplicate)}</p>`);
  if (r.flag) bits.push(`<p class="flag">${escapeHtml(r.flag)}</p>`);
  const links = [];
  if (r.quarter_url) links.push(`<a href="${r.quarter_url}" target="_blank" rel="noopener">Quarterly progress</a>`);
  if (r.form_url) links.push(`<a href="${r.form_url}" target="_blank" rel="noopener">Registration form</a>`);
  const mapQuery = encodeURIComponent(`${r.location}, Guwahati, Assam`);
  links.push(`<a href="https://www.google.com/maps/search/?api=1&query=${mapQuery}" target="_blank" rel="noopener">This address on Google Maps</a>`);
  const mix = r.sold_by_type || r.mix;
  return `<div class="detail-grid">
    <div>
      <p><strong>${escapeHtml(r.promoter || "Promoter not named")}</strong></p>
      <p>${escapeHtml(r.reg)}</p>
      <p>${escapeHtml(r.district)} · registered ${escapeHtml(r.approved || "—")} · registration runs to ${escapeHtml(r.expiry || "—")}</p>
      <p>${builderLine(r) ? escapeHtml(builderLine(r)) + "." : ""}</p>
      <p>${links.join(" · ") || "No public document link"}</p>
    </div>
    <div>
      <p class="${handoverParts(r) && handoverParts(r).past ? "handover late" : "handover"}">${escapeHtml(handoverNote(r))}</p>
      <p>${escapeHtml(popularityNote(r))}</p>
      <p>${escapeHtml(riskNote(r))}</p>
      <p>${escapeHtml(locationNote(r))}</p>
      ${brokerNotesHtml(r)}
      ${askingNote(r) ? `<p>${escapeHtml(askingNote(r))}</p>` : ""}
      ${bits.join("")}
      ${mix ? `<p>Sales by type: ${escapeHtml(mix)}</p>` : ""}
      ${r.registered_units ? `<p>Flats listed at registration: ${fmt(r.registered_units)}</p>` : ""}
      ${r.plots ? `<p>Plots: ${fmt(r.plots_unsold)} unsold of ${fmt(r.plots)} (${fmt(r.plots_sold)} sold)</p>` : ""}
      <p class="sub">${escapeHtml(r.source)}</p>
    </div>
    <div class="buyer-span">${buyerDetail(r)}</div>
  </div>`;
}

function detail(r) {
  return `<tr class="detail"><td colspan="15">${homeFacts(r)}<p><button type="button" data-open="${escapeHtml(r.reg)}">Open this home</button></p></td></tr>`;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function renderRows(rows) {
  const body = document.getElementById("rows");
  const empty = document.getElementById("empty");
  empty.hidden = rows.length > 0;
  body.innerHTML = rows.map((r) => {
    const plotsView = state.stock === "plots";
    const unsoldLabel = plotsView
      ? fmt(r.plots_unsold)
      : (r.unsold === null || r.unsold === undefined ? fmt(r.registered_units) : fmt(r.unsold));
    const soldLabel = plotsView ? fmt(r.plots_sold) : fmt(r.sold);
    const totalLabel = plotsView ? fmt(r.plots) : fmt(r.total ?? (r.stock === "registered" ? r.registered_units : null));
    const marks = [
      isInconsistent(r) ? `<span class="mark">Inconsistent filing</span>` : "",
      r.flag && !isInconsistent(r) ? `<span class="mark">Plot figure is the site area</span>` : "",
      r.duplicate ? `<span class="mark">Duplicate registration</span>` : "",
    ].join("");
    const open = state.open === r.reg;
    const extra = plotsView && r.unsold !== null && r.unsold !== undefined
      ? `<span class="sub">${fmt(r.unsold)} flats still unsold</span>`
      : !plotsView && r.plots_unsold
        ? `<span class="sub">${fmt(r.plots_unsold)} plots still unsold</span>`
        : "";
    const place = r.area
      ? `<span class="area-name">${escapeHtml(r.area)}</span><span class="sub">${escapeHtml(r.location)}</span>${extra}`
      : `${escapeHtml(r.location)}${extra}`;
    const when = handoverParts(r);
    const heat = r.popularity == null ? "" : r.popularity >= 67 ? "green" : r.popularity >= 34 ? "yellow" : "red";
    const popularityCell = r.popularity == null
      ? `<td class="num" data-label="Popular">—</td>`
      : `<td class="num heat ${heat}" data-label="Popular">${fmt(r.popularity)}</td>`;
    const risk = riskScore(r);
    const riskBand = !risk ? "" : risk.score <= 33 ? "low" : risk.score <= 66 ? "mid" : "high";
    const riskCell = !risk
      ? `<td class="num" data-label="Risk" title="${escapeHtml(riskBlankReason(r))}">—</td>`
      : `<td class="num risk ${riskBand}" data-label="Risk" title="${escapeHtml(risk.reasons.join(". ") || "Nothing on this filing added points")}">${fmt(risk.score)}</td>`;
    const location = locationScore(r);
    const locationBand = !location ? "" : location.score >= 67 ? "green" : location.score >= 34 ? "yellow" : "red";
    const locationCell = !location
      ? `<td class="num" data-label="Location">—</td>`
      : `<td class="num heat ${locationBand}" data-label="Location">${fmt(location.score)}</td>`;
    const handoverCell = when
      ? `${when.label}${when.past ? `<span class="sub">Passed, no certificate</span>` : ""}`
      : "—";
    const builtCell = r.completion == null ? "—" : `${fmt(r.completion)}%`;
    const moneyCell = r.money && moneyTag(r.money)
      ? `<td class="money ${r.money.level}">${moneyTag(r.money)}</td>`
      : `<td class="money">—</td>`;
    const certs = certCount(r);
    const approvals = approvalCount(r);
    const certGaps = (certParts(r) || []).filter((part) => !part.counted).map((part) => `${part.label} ${part.reason}`);
    const certCell = certs == null
      ? `<td class="num">—</td>`
      : `<td class="num${certs < 5 ? " gap" : ""}" title="${escapeHtml(certGaps.join("; "))}">${certs}/5</td>`;
    const approvalCell = approvals == null ? "—" : `${approvals}/6`;
    const certBadge = r.builder_oc
      ? `<span class="oc" title="${fmt(r.builder_oc)} with an occupancy certificate"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="3.5" width="16" height="12" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M8 7.2h8M8 10.4h5.2" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><circle cx="12" cy="16.8" r="2.5" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M10.2 18.7 9.2 21.4l2.8-1.2 2.8 1.2-1-2.7" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/></svg>${fmt(r.builder_oc)}</span>`
      : "";
    const builderCell = r.builder_n
      ? `<span class="projects">${fmt(r.builder_n)}${certBadge}</span>`
      : "—";
    return `<tr class="project${open ? " open" : ""}" data-reg="${escapeHtml(r.reg)}" role="button" tabindex="0" aria-expanded="${open}">
      <td><span class="name">${escapeHtml(r.name)}</span><span class="promoter">${escapeHtml(r.promoter || "")}</span>${buyerLine(r)}${marks}</td>
      <td class="num unsold" data-label="Unsold">${unsoldLabel}</td>
      ${popularityCell}
      ${riskCell}
      ${locationCell}
      <td class="${when && when.past ? "late" : ""}" data-label="Handover">${handoverCell}</td>
      <td class="num">${builtCell}</td>
      ${moneyCell}
      ${certCell}
      <td class="num">${approvalCell}</td>
      <td class="num">${builderCell}</td>
      <td class="num">${soldLabel}</td>
      <td class="num">${totalLabel}</td>
      <td>${escapeHtml(r.quarter || "—")}</td>
      <td class="place">${place}</td>
    </tr>${open ? detail(r) : ""}`;
  }).join("");
}

function weight(r) {
  if (state.stock === "plots") return r.plots_unsold || 0;
  if (state.stock === "registered") return r.registered_units || 0;
  if (state.stock === "uncounted") return 1;
  if (r.unsold !== null && r.unsold !== undefined) return r.unsold;
  return r.registered_units || r.plots_unsold || 0;
}

function metricNoun() {
  if (state.stock === "plots") return "unsold plots";
  if (state.stock === "registered") return "flats on the form";
  if (state.stock === "uncounted") return "projects";
  return "unsold flats";
}

function cssColor(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}
function hexToRgb(hex) {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h;
  const n = parseInt(full, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
function shade(t) {
  const from = hexToRgb(cssColor("--pine", "#4ade80"));
  const to = hexToRgb(cssColor("--rust", "#ef4444"));
  const rgb = from.map((v, i) => Math.round(v + (to[i] - v) * t));
  return `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`;
}

let map;
let markers = [];
let fittedFor = "";
let mapToken = 0;
let geocodesPromise = null;

const NIGHT = [
  { elementType: "geometry", stylers: [{ color: "#1d232b" }] },
  { elementType: "labels.text.fill", stylers: [{ color: "#8b949e" }] },
  { elementType: "labels.text.stroke", stylers: [{ color: "#1d232b" }] },
  { featureType: "road", elementType: "geometry", stylers: [{ color: "#2b333d" }] },
  { featureType: "water", elementType: "geometry", stylers: [{ color: "#0e1520" }] },
  { featureType: "poi", stylers: [{ visibility: "off" }] },
];

function inGuwahati(lat, lng) {
  return lat >= 25.95 && lat <= 26.4 && lng >= 91.35 && lng <= 92.1;
}

function mapStyles() {
  return document.documentElement.dataset.theme === "dark" ? NIGHT : [];
}

function ensureMaps() {
  if (window.google && window.google.maps) return Promise.resolve(true);
  if (!window.MAPS_KEY) return Promise.resolve(false);
  if (!ensureMaps.pending) {
    ensureMaps.pending = new Promise((resolve, reject) => {
      window.__parramatoMaps = () => resolve(true);
      const script = document.createElement("script");
      script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(window.MAPS_KEY)}&callback=__parramatoMaps&v=weekly`;
      script.async = true;
      script.onerror = () => reject(new Error("map"));
      document.head.appendChild(script);
    });
  }
  return ensureMaps.pending;
}

function loadGeocodes() {
  if (!geocodesPromise) {
    geocodesPromise = fetch("geocodes.json", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : {}))
      .catch(() => ({}))
      .then((payload) => {
        geocodes = payload && typeof payload === "object" ? payload : {};
        return geocodes;
      });
  }
  return geocodesPromise;
}

function placed(row, geocodes) {
  const hit = geocodes[row.reg];
  if (hit && inGuwahati(Number(hit.lat), Number(hit.lng))) {
    return { lat: Number(hit.lat), lng: Number(hit.lng), precise: true };
  }
  if (row.lat != null && row.lng != null && inGuwahati(Number(row.lat), Number(row.lng))) {
    return { lat: Number(row.lat), lng: Number(row.lng), precise: false };
  }
  return null;
}

function highlightedArea() {
  if (state.open) {
    const row = data.find((r) => r.reg === state.open);
    if (row && row.area) return row.area;
  }
  return state.area;
}

function selectArea(name) {
  state.area = state.area === name ? null : name;
  state.open = null;
  render();
  if (state.area) document.getElementById("list-head").scrollIntoView({ behavior: "smooth", block: "start" });
}

function updateMap(rows) {
  const token = ++mapToken;
  Promise.all([ensureMaps(), loadGeocodes()]).then(([, geocodes]) => {
    if (token !== mapToken) return;
    paintMap(rows, geocodes);
  }).catch(() => {
    if (token !== mapToken) return;
    const host = document.getElementById("map");
    if (!map) host.textContent = "The map could not be loaded.";
  });
}

function paintMap(rows, geocodes) {
  const noun = metricNoun();
  const spots = rows.map((r) => ({ row: r, pin: placed(r, geocodes) })).filter((item) => item.pin);
  const precise = spots.filter((item) => item.pin.precise);
  const localityRows = spots.filter((item) => !item.pin.precise && item.row.area);
  const note = document.getElementById("map-note");
  const unnamed = rows.filter((r) => !r.area && !placed(r, geocodes)).length;
  if (precise.length) {
    const localities = new Set(localityRows.map((item) => item.row.area));
    note.textContent = `${precise.length.toLocaleString("en-IN")} projects are pinned to the address on the filing.${localities.size ? ` ${localities.size.toLocaleString("en-IN")} localities still share one circle.` : ""} Click a pin to list that place.`;
  } else {
    const localities = new Set(localityRows.map((item) => item.row.area));
    note.textContent = localities.size
      ? `${localities.size.toLocaleString("en-IN")} localities on the map, coloured by ${noun}. Click a circle to list the projects filed there.${unnamed ? ` ${unnamed.toLocaleString("en-IN")} filings name a house or a street and stay in the list below.` : ""}`
      : "Addresses from the RERA filings are not on the map yet.";
  }

  const stray = new Map();
  rows.forEach((r) => {
    if (!r.area || placed(r, geocodes)) return;
    stray.set(r.area, (stray.get(r.area) || 0) + 1);
  });
  document.getElementById("unplaced").innerHTML = [...stray.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([name, n]) => `<button type="button" data-area="${escapeHtml(name)}" aria-pressed="${state.area === name}">${escapeHtml(name)} <span class="count">${n}</span></button>`)
    .join("");

  const host = document.getElementById("map");
  if (!(window.google && window.google.maps)) {
    if (!map) host.textContent = "The map could not be loaded.";
    return;
  }
  if (!map) {
    map = new google.maps.Map(host, {
      center: { lat: 26.15, lng: 91.75 },
      zoom: 12,
      gestureHandling: "cooperative",
      styles: mapStyles(),
      mapTypeControl: false,
      streetViewControl: false,
      fullscreenControl: false,
    });
    map.addListener("click", () => {
      if (!state.area && !state.open) return;
      state.area = null;
      state.open = null;
      render();
    });
  } else {
    map.setOptions({ styles: mapStyles() });
  }
  markers.forEach((marker) => marker.setMap(null));
  markers = [];

  const bubbles = [];
  precise.forEach((item) => {
    bubbles.push({
      name: item.row.area || item.row.location || item.row.name,
      projects: [item.row],
      value: weight(item.row),
      lat: item.pin.lat,
      lng: item.pin.lng,
      precise: true,
    });
  });
  const grouped = new Map();
  localityRows.forEach((item) => {
    if (!grouped.has(item.row.area)) grouped.set(item.row.area, []);
    grouped.get(item.row.area).push(item);
  });
  grouped.forEach((items, name) => {
    bubbles.push({
      name,
      projects: items.map((item) => item.row),
      value: items.reduce((sum, item) => sum + weight(item.row), 0),
      lat: items[0].pin.lat,
      lng: items[0].pin.lng,
      precise: false,
    });
  });

  const max = Math.max(1, ...bubbles.map((g) => g.value));
  const bounds = new google.maps.LatLngBounds();
  bubbles.forEach((g) => {
    const t = Math.sqrt(g.value / max);
    const selected = g.precise
      ? (state.open && g.projects.some((r) => r.reg === state.open)) || highlightedArea() === g.name
      : highlightedArea() === g.name;
    const marker = new google.maps.Marker({
      position: { lat: g.lat, lng: g.lng },
      map,
      title: g.precise
        ? `${g.projects[0].name} · ${g.name}`
        : `${g.name} · ${fmt(g.value)} ${noun} · ${g.projects.length} ${g.projects.length === 1 ? "project" : "projects"}`,
      zIndex: selected ? 1000 : Math.round(t * 100),
      icon: {
        path: google.maps.SymbolPath.CIRCLE,
        scale: g.precise ? 7 : 8 + 14 * t,
        fillColor: g.value ? shade(t) : cssColor("--pine", "#4ade80"),
        fillOpacity: selected ? 0.95 : 0.55,
        strokeColor: selected ? cssColor("--ink", "#e6edf3") : cssColor("--muted", "#7d8590"),
        strokeWeight: selected ? 2 : 1,
      },
    });
    marker.addListener("click", () => {
      if (g.precise && g.projects.length === 1) {
        state.area = g.projects[0].area || null;
        state.open = g.projects[0].reg;
        render();
        document.getElementById("list-head").scrollIntoView({ behavior: "smooth", block: "start" });
        return;
      }
      selectArea(g.name);
    });
    markers.push(marker);
    bounds.extend(marker.getPosition());
  });
  const fitKey = `${state.stock}|${state.q}|${state.horizon}|${state.bhk}|${state.sqft}|${state.price}|${bubbles.length}|${precise.length}`;
  if (bubbles.length && fittedFor !== fitKey) {
    map.fitBounds(bounds, 28);
    google.maps.event.addListenerOnce(map, "idle", () => {
      if (map.getZoom() > 14) map.setZoom(14);
    });
    fittedFor = fitKey;
  }
}

function renderListHead() {
  const head = document.getElementById("list-head");
  if (!state.area) {
    head.hidden = true;
    head.innerHTML = "";
    return;
  }
  head.hidden = false;
  head.innerHTML = `<span>${escapeHtml(state.area)}</span><button type="button" id="clear-area">Show every locality</button>`;
}

function renderReadProgress() {
  const el = document.getElementById("read-progress");
  const read = data.filter(hasBuyer).length;
  el.textContent = read
    ? `${read.toLocaleString("en-IN")} of ${data.length.toLocaleString("en-IN")} filings have buyer details so far. A dash means that project is still waiting.`
    : "Buyer details appear as each filing is read. A dash means that project is still waiting.";
}

function render() {
  const y = window.scrollY;
  const rows = sorted(visible());
  renderHero(rows);
  renderFilters();
  renderHorizon();
  renderChoice("bhks", BHKS, "bhk", "bhk");
  renderChoice("sqft", SIZES, "sqft", "sqft");
  renderChoice("prices", PRICES, "price", "price");
  updateMap(visible({ ignoreArea: true }));
  renderListHead();
  renderReadProgress();
  const heads = state.stock === "plots"
    ? { unsold: "Unsold plots", sold: "Plots sold", total: "Plots", plots: "Flats left" }
    : state.stock === "registered"
      ? { unsold: "Listed", sold: "Sold", total: "Total", plots: "Plots left" }
      : { unsold: "Unsold", sold: "Sold", total: "Total", plots: "Plots left" };
  document.querySelectorAll("th[data-sort]").forEach((th) => {
    if (heads[th.dataset.sort]) th.firstChild.textContent = heads[th.dataset.sort];
    th.setAttribute("aria-sort", th.dataset.sort === state.sort ? (state.dir === "asc" ? "ascending" : "descending") : "none");
  });
  renderRows(rows);
  window.scrollTo(0, y);
}

document.getElementById("filters").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-stock]");
  if (!btn) return;
  state.stock = btn.dataset.stock;
  state.open = null;
  state.area = null;
  if (!state.horizon) {
    state.sort = "unsold";
    state.dir = "desc";
  }
  render();
});

function choose(hostId, attr, key) {
  document.getElementById(hostId).addEventListener("click", (e) => {
    const btn = e.target.closest(`button[data-${attr}]`);
    if (!btn) return;
    state[key] = btn.getAttribute(`data-${attr}`);
    state.open = null;
    render();
  });
}

choose("bhks", "bhk", "bhk");
choose("sqft", "sqft", "sqft");
choose("prices", "price", "price");

document.getElementById("horizon").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-horizon]");
  if (!btn) return;
  state.horizon = btn.dataset.horizon;
  state.open = null;
  if (state.horizon) {
    state.sort = "handover";
    state.dir = "asc";
  } else {
    state.sort = "unsold";
    state.dir = "desc";
  }
  render();
});

document.getElementById("q").addEventListener("input", (e) => {
  state.q = e.target.value;
  state.open = null;
  render();
});

document.getElementById("include-inconsistent").addEventListener("change", (e) => {
  state.includeInconsistent = e.target.checked;
  render();
});

document.getElementById("dups").addEventListener("change", (e) => {
  state.showDup = e.target.checked;
  render();
});

document.querySelector("thead").addEventListener("click", (e) => {
  const th = e.target.closest("th[data-sort]");
  if (!th) return;
  if (state.sort === th.dataset.sort) state.dir = state.dir === "asc" ? "desc" : "asc";
  else {
    state.sort = th.dataset.sort;
    state.dir = state.sort === "name" ? "asc" : "desc";
  }
  render();
});

function toggleRow(tr) {
  state.open = state.open === tr.dataset.reg ? null : tr.dataset.reg;
  render();
}

document.getElementById("rows").addEventListener("click", (e) => {
  if (e.target.closest("a, [data-call], [data-fetch-phone]")) return;
  const open = e.target.closest("button[data-open]");
  if (open) {
    openHome(open.dataset.open);
    return;
  }
  const tr = e.target.closest("tr.project");
  if (tr) toggleRow(tr);
});

document.getElementById("unplaced").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-area]");
  if (btn) selectArea(btn.dataset.area);
});

document.getElementById("list-head").addEventListener("click", (e) => {
  if (e.target.id === "clear-area") selectArea(state.area);
});

document.getElementById("rows").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  const tr = e.target.closest("tr.project");
  if (!tr) return;
  e.preventDefault();
  toggleRow(tr);
});

async function refreshInventory() {
  try {
    const res = await fetch(`inventory.js?live=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) return;
    const text = await res.text();
    const start = text.indexOf("[");
    const end = text.lastIndexOf("]");
    if (start < 0 || end <= start) return;
    const next = JSON.parse(text.slice(start, end + 1));
    if (!Array.isArray(next) || !next.length) return;
    const sig = (rows) => rows.map((r) => `${r.reg}|${r.completion ?? ""}|${r.infra_pct ?? ""}|${r.land ?? ""}|${r.cases ?? ""}|${r.money ? r.money.level : ""}|${(r.missing || []).length}`).join("\n");
    if (sig(next) === sig(data)) return;
    data.splice(0, data.length, ...next);
    render();
  } catch (err) {
    // The file is rewritten as each project finishes, so a fetch can land mid-write.
  }
}

function pinTable() {
  const bar = document.querySelector(".top");
  const stick = document.querySelector(".stick");
  if (!bar || !stick) return;
  const barHeight = bar.getBoundingClientRect().height;
  document.documentElement.style.setProperty("--bar", `${barHeight}px`);
  document.documentElement.style.setProperty("--stick", `${barHeight + stick.getBoundingClientRect().height}px`);
}

function showReadDate() {
  const kicker = document.querySelector(".kicker");
  if (!kicker) return;
  fetch("updated.json", { cache: "no-store" })
    .then((res) => (res.ok ? res.json() : null))
    .then((payload) => {
      if (payload && payload.read) kicker.textContent = `Assam Real Estate Regulatory Authority · read ${payload.read}`;
    })
    .catch(() => {});
}

render();
showReadDate();
pinTable();
Promise.all([loadGeocodes(), loadPlaces(), loadAsking(), loadBrokerNotes()]).then(() => render());
setInterval(refreshInventory, 5000);
document.addEventListener("parramato-theme", () => render());
window.addEventListener("resize", pinTable);
if (window.ResizeObserver) {
  const pin = new ResizeObserver(pinTable);
  pin.observe(document.querySelector(".top"));
  pin.observe(document.querySelector(".stick"));
}

const askThread = [];
const ASK_STORE = "parramato-ask-v1";

function conversationId(fresh) {
  if (fresh) {
    const id = crypto.randomUUID();
    sessionStorage.setItem("parramato-chat", id);
    return id;
  }
  let id = sessionStorage.getItem("parramato-chat");
  if (!id) {
    id = crypto.randomUUID();
    sessionStorage.setItem("parramato-chat", id);
  }
  return id;
}

function rememberAsk() {
  const messages = askThread.filter((message) => !message.pending).map((message) => ({
    role: message.role,
    text: message.text || "",
    picks: message.picks || [],
  }));
  localStorage.setItem(ASK_STORE, JSON.stringify({ id: conversationId(), messages }));
}

function showStoredAsk(messages) {
  askThread.splice(0, askThread.length);
  for (const message of messages || []) {
    if (!message || (message.role !== "user" && message.role !== "assistant")) continue;
    askThread.push({
      role: message.role,
      text: message.text || "",
      picks: message.picks || [],
      proposals: [],
      steps: [],
      pending: false,
    });
  }
  paintAsk();
}

function showDesk(which) {
  document.body.dataset.desk = which;
  document.getElementById("tab-ask").setAttribute("aria-selected", which === "ask" ? "true" : "false");
  document.getElementById("tab-inventory").setAttribute("aria-selected", which === "inventory" ? "true" : "false");
  if (which === "inventory") {
    pinTable();
    render();
  }
}

let homeMap = null;
let homeMarker = null;

function openHome(reg) {
  const row = data.find((item) => item.reg === reg);
  if (!row) return;
  const modal = document.getElementById("home-modal");
  document.getElementById("home-modal-title").textContent = row.name;
  document.getElementById("home-modal-place").textContent = [row.area, row.location].filter(Boolean).join(" · ");
  document.getElementById("home-modal-body").innerHTML = columnFacts(row) + homeFacts(row);
  document.getElementById("home-modal-map").hidden = false;
  modal.hidden = false;
  document.body.classList.add("modal-open");
  paintHomeMap(row);
  document.getElementById("home-modal-close").focus();
}

function closeHome() {
  const modal = document.getElementById("home-modal");
  if (!modal || modal.hidden) return;
  modal.hidden = true;
  document.body.classList.remove("modal-open");
}

function paintHomeMap(row) {
  const host = document.getElementById("home-modal-map");
  const note = document.getElementById("home-modal-pin");
  if (!homeMap) host.replaceChildren();
  Promise.all([ensureMaps(), loadGeocodes()]).then(([, geocodes]) => {
    const pin = placed(row, geocodes);
    if (!pin) {
      note.textContent = "This home has no point on the map.";
      host.textContent = "No map point for this home.";
      return;
    }
    note.textContent = pin.precise
      ? "The pin is the address on the filing."
      : "The pin is the locality, because the street address is not pinned.";
    if (!(window.google && window.google.maps)) {
      host.textContent = "The map could not be loaded.";
      return;
    }
    const center = { lat: pin.lat, lng: pin.lng };
    if (!homeMap) {
      homeMap = new google.maps.Map(host, {
        center,
        zoom: pin.precise ? 16 : 13,
        gestureHandling: "cooperative",
        styles: mapStyles(),
        mapTypeControl: false,
        streetViewControl: false,
        fullscreenControl: false,
      });
    } else {
      homeMap.setCenter(center);
      homeMap.setZoom(pin.precise ? 16 : 13);
      homeMap.setOptions({ styles: mapStyles() });
    }
    if (homeMarker) homeMarker.setMap(null);
    homeMarker = new google.maps.Marker({ position: center, map: homeMap, title: row.name });
    requestAnimationFrame(() => {
      google.maps.event.trigger(homeMap, "resize");
      homeMap.setCenter(center);
    });
  }).catch(() => {
    host.textContent = "The map could not be loaded.";
  });
}

function openProject(reg) {
  showDesk("inventory");
  state.horizon = "3";
  state.open = reg;
  state.area = null;
  render();
  const row = document.querySelector(`tr[data-reg="${CSS.escape(reg)}"]`);
  if (row) row.scrollIntoView({ behavior: "smooth", block: "center" });
}

const NOTE_LABEL = {
  price: "Asking price",
  brochure: "Brochure",
  geo: "Location",
  site: "Site note",
  floor: "Floor and facing",
  vastu: "Vastu",
  video: "Video",
  photo: "Photos",
  contact: "Contact",
};

function paintAsk() {
  const log = document.getElementById("ask-log");
  const previous = log.scrollTop;
  const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 140;
  log.innerHTML = askThread.map((message, index) => {
    if (message.role === "user") {
      return `<div class="ask-msg user"><p>${escapeHtml(message.text)}</p></div>`;
    }
    const steps = message.steps || [];
    const done = message.pending ? steps.slice(0, -1) : steps;
    const current = message.pending ? steps[steps.length - 1] : "";
    const trail = done.map((step) => `<li>${escapeHtml(step)}</li>`).join("");
    const now = current ? `<p class="ask-now">${escapeHtml(current)}</p>` : "";
    const cards = (message.picks || []).map((pick) => {
      const row = data.find((item) => item.reg === pick.reg);
      const title = row ? row.name : (pick.title || (pick.listing ? "Listing" : "Home"));
      const where = row ? ` · ${row.area || row.location || ""}` : "";
      const open = pick.reg ? `<button type="button" data-open="${escapeHtml(pick.reg)}">Open this home</button>` : "";
      return `<div class="ask-card"><p><strong>${escapeHtml(title)}</strong>${escapeHtml(where)}</p><p>${escapeHtml(pick.reason || "")}</p>${open}</div>`;
    }).join("");
    const proposals = (message.proposals || []).map((proposal, proposalIndex) => {
      const saved = proposal.saved ? "Kept." : "";
      const label = [NOTE_LABEL[proposal.kind] || "Note", proposal.bhk && `${proposal.bhk} BHK`, proposal.floor && `floor ${proposal.floor}`, proposal.facing, proposal.amount && rupee(proposal.amount), proposal.phone, proposal.role, proposal.text].filter(Boolean).join(". ");
      const button = proposal.saved ? "" : `<button type="button" data-save="${index}:${proposalIndex}">Keep this</button>`;
      return `<div class="ask-proposal"><p>${escapeHtml(label)}</p>${button}${saved ? `<p>${escapeHtml(saved)}</p>` : ""}</div>`;
    }).join("");
    const answer = message.text ? `<p>${escapeHtml(message.text)}</p>` : "";
    return `<div class="ask-msg">${trail ? `<ul class="ask-steps">${trail}</ul>` : ""}${now}${answer}<div class="ask-cards">${cards}${proposals}</div></div>`;
  }).join("");
  log.scrollTop = nearBottom ? log.scrollHeight : previous;
}

function homesOnTheTable() {
  const last = [...askThread].reverse().find((message) => message.role === "assistant" && message.picks && message.picks.length);
  if (!last) return [];
  return last.picks.map((pick) => {
    const row = data.find((item) => item.reg === pick.reg);
    return {
      reg: pick.reg,
      name: row ? row.name : "Home",
      area: row ? (row.area || row.location || "") : "",
      reason: pick.reason || "",
    };
  });
}

function addStep(message, text) {
  if (!text || message.steps[message.steps.length - 1] === text) return;
  message.steps.push(text);
}

async function readAsk(res, message) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const chunk = await reader.read();
    if (chunk.done) break;
    buffer += decoder.decode(chunk.value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) {
      const line = part.split("\n").filter((item) => item.startsWith("data:")).map((item) => item.slice(5).trim()).join("");
      if (!line) continue;
      const event = JSON.parse(line);
      if (event.type === "status") addStep(message, event.text);
      if (event.type === "answer") {
        message.text = event.reply || "";
        message.picks = event.picks || [];
      }
      if (event.type === "proposal" && event.proposal) message.proposals.push(event.proposal);
      if (event.type === "error") {
        message.text = event.text || "Something went wrong. Please try again.";
        message.pending = false;
      }
      if (event.type === "done") {
        message.pending = false;
        if (event.conversation) sessionStorage.setItem("parramato-chat", event.conversation);
        rememberAsk();
      }
      paintAsk();
    }
  }
  if (message.pending) {
    message.pending = false;
    if (!message.text) message.text = "The answer stopped before it finished. Please try again.";
    paintAsk();
  }
}

document.getElementById("tab-ask").addEventListener("click", () => showDesk("ask"));
document.getElementById("tab-inventory").addEventListener("click", () => showDesk("inventory"));

document.getElementById("ask-log").addEventListener("click", async (event) => {
  const open = event.target.closest("button[data-open]");
  if (open) {
    openHome(open.dataset.open);
    return;
  }
  const save = event.target.closest("button[data-save]");
  if (!save) return;
  const [messageIndex, proposalIndex] = save.dataset.save.split(":").map(Number);
  const proposal = askThread[messageIndex] && askThread[messageIndex].proposals[proposalIndex];
  if (!proposal || proposal.saved) return;
  save.disabled = true;
  const res = await fetch("/api/notes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(proposal),
  });
  if (!res.ok) {
    save.disabled = false;
    return;
  }
  const payload = await res.json();
  proposal.saved = true;
  brokerNotes.push(payload.note);
  paintAsk();
});

document.querySelectorAll(".ask-examples button").forEach((button) => {
  button.addEventListener("click", () => {
    if (!button.dataset.example) return;
    document.getElementById("ask-q").value = button.dataset.example;
    document.getElementById("ask-form").requestSubmit();
  });
});

document.getElementById("ask-new").addEventListener("click", () => {
  conversationId(true);
  askThread.splice(0, askThread.length);
  rememberAsk();
  paintAsk();
  document.getElementById("ask-q").focus();
});

document.getElementById("ask-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.getElementById("ask-q");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  const homes = homesOnTheTable();
  askThread.push({ role: "user", text });
  const reply = {
    role: "assistant",
    text: "",
    picks: [],
    proposals: [],
    steps: ["Reading the conversation."],
    pending: true,
  };
  askThread.push(reply);
  paintAsk();
  const send = document.getElementById("ask-send");
  send.disabled = true;
  send.textContent = "Working";
  try {
    const history = askThread.filter((message) => message !== reply && (message.role === "user" || message.text));
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        conversation: conversationId(),
        messages: history.map((message) => ({
          role: message.role,
          text: message.text,
          picks: message.picks || [],
        })),
        homes,
      }),
    });
    if (!res.ok || !res.body) {
      let reason = "The assistant could not answer. Please try again.";
      try {
        const payload = await res.json();
        if (payload.error) reason = payload.error;
      } catch (err) {}
      throw new Error(reason);
    }
    await readAsk(res, reply);
  } catch (error) {
    reply.pending = false;
    reply.text = error.message;
    paintAsk();
  }
  send.disabled = false;
  send.textContent = "Ask";
});

(function restoreAsk() {
  let stored = null;
  try {
    stored = JSON.parse(localStorage.getItem(ASK_STORE) || "null");
  } catch (err) {
    stored = null;
  }
  if (stored && stored.id && Array.isArray(stored.messages) && stored.messages.length) {
    sessionStorage.setItem("parramato-chat", stored.id);
    showStoredAsk(stored.messages);
  }
  const id = sessionStorage.getItem("parramato-chat");
  if (!id) return;
  fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ restore: true, conversation: id }),
  }).then((res) => (res.ok ? res.json() : null)).then((payload) => {
    if (!payload || !Array.isArray(payload.messages)) return;
    if (payload.messages.length <= askThread.length) return;
    if (payload.conversation) sessionStorage.setItem("parramato-chat", payload.conversation);
    showStoredAsk(payload.messages);
    rememberAsk();
  }).catch(() => {});
})();
