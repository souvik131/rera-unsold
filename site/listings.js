const BOOK_KINDS = [
  ["rera", "New projects"],
  ["resale_residential", "Resale homes"],
  ["resale_commercial", "Resale commercial"],
  ["rent_residential", "Rent homes"],
  ["rent_commercial", "Rent commercial"],
  ["land_sale", "Land sale"],
  ["archived", "Archived"],
];

const MEDIA_TAGS = ["", "bedroom", "bathroom", "kitchen", "living", "balcony", "exterior", "floor", "parking", "other"];
const CONTACT_ROLES = ["owner", "guard", "builder", "broker"];

const book = {
  kind: "rera",
  listings: [],
  overlays: {},
  open: null,
};

function bookMoney(amount, kind) {
  if (amount == null || amount === "") return "No price";
  if (String(kind || "").startsWith("rent")) {
    if (amount >= 100000) return `${(amount / 100000).toLocaleString("en-IN")} lakh / month`;
    return `₹${Number(amount).toLocaleString("en-IN")} / month`;
  }
  if (amount >= 10000000) return `${(amount / 10000000).toLocaleString("en-IN")} crore`;
  if (amount >= 100000) return `${(amount / 100000).toLocaleString("en-IN")} lakh`;
  return `₹${Number(amount).toLocaleString("en-IN")}`;
}

function overlayOf(id) {
  if (String(id).startsWith("lst:")) {
    return book.listings.find((row) => row.id === id) || { contacts: [], media: [] };
  }
  return book.overlays[id] || book.overlays[`rera:${id}`] || { contacts: [], media: [] };
}

function loadBook() {
  return fetch("/api/book", { cache: "no-store" })
    .then((res) => (res.ok ? res.json() : { listings: [], overlays: {} }))
    .then((payload) => {
      book.listings = Array.isArray(payload.listings) ? payload.listings : [];
      book.overlays = payload.overlays && typeof payload.overlays === "object" ? payload.overlays : {};
      paintBook();
      return payload;
    })
    .catch(() => ({ listings: [], overlays: {} }));
}

function paintBookTabs() {
  const host = document.getElementById("book-tabs");
  if (!host) return;
  host.innerHTML = BOOK_KINDS.map(([key, label]) => (
    `<button type="button" data-book="${key}" aria-pressed="${book.kind === key}">${label}</button>`
  )).join("");
}

function preferredContact(contacts, rera) {
  const rows = contacts || [];
  if (rera) {
    return rows.find((item) => item.role === "builder") || rows[0] || null;
  }
  return rows.find((item) => item.role === "owner") || rows[0] || null;
}

function callButton(id, contacts, rera) {
  const contact = preferredContact(contacts, rera);
  if (contact && contact.phone) {
    return `<a class="call-btn" data-call="${escapeHtml(id)}" href="tel:+91${escapeHtml(contact.phone)}" title="Call" aria-label="Call">${phoneIcon(false)}</a>`;
  }
  const fetch = rera
    ? `<button type="button" class="call-btn muted" data-fetch-phone="${escapeHtml(id)}" title="Fetch builder number" aria-label="No number yet. Fetch builder number">${phoneIcon(true)}</button>`
    : `<span class="call-btn muted" title="No number yet" aria-label="No number yet">${phoneIcon(true)}</span>`;
  return fetch;
}

function phoneIcon(muted) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7.2 3.8c.4-.4 1-.5 1.5-.3l2.2 1c.5.2.8.7.8 1.2v2.1c0 .4-.2.8-.6 1L9.8 10c.8 1.6 2.1 2.9 3.7 3.7l1.2-1.3c.3-.3.7-.5 1.1-.5h2.1c.5 0 1 .3 1.2.8l1 2.2c.2.5.1 1.1-.3 1.5l-1.3 1.3c-.4.4-1 .6-1.6.5-3.3-.6-6.3-2.4-8.6-4.7S4.4 8.4 3.8 5.1c-.1-.6.1-1.2.5-1.6L7.2 3.8z" fill="${muted ? "none" : "currentColor"}" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>`;
}

function listingCard(row) {
  const bits = [
    row.bhk && `${row.bhk} BHK`,
    row.plot_area && `${row.plot_area} ${row.plot_unit || ""}`.trim(),
    row.carpet_sqft && `${row.carpet_sqft} sq ft`,
    row.floor && `floor ${row.floor}`,
    row.place,
  ].filter(Boolean);
  const media = row.media || [];
  const photo = media.find((item) => item.type === "photo");
  const video = media.find((item) => item.type === "video");
  const photos = media.filter((item) => item.type === "photo").length;
  const videos = media.filter((item) => item.type === "video").length;
  const mediaBits = [
    photos ? `${photos} photo${photos === 1 ? "" : "s"}` : "",
    videos ? `${videos} video${videos === 1 ? "" : "s"}` : "",
  ].filter(Boolean);
  const thumbLabel = row.kind === "land_sale" ? "Land" : (row.kind && row.kind.includes("commercial") ? "Space" : "Home");
  const thumb = photo
    ? `<img src="/api/media/${encodeURIComponent(photo.id)}" alt="">`
    : video
      ? `<video src="/api/media/${encodeURIComponent(video.id)}" muted playsinline preload="metadata"></video>`
      : `<span>${thumbLabel}</span>`;
  return `<div class="listing-card" data-listing="${escapeHtml(row.id)}" role="button" tabindex="0">
    <span class="listing-thumb">${thumb}</span>
    <span class="listing-copy">
      <strong>${escapeHtml(row.title || "Listing")}</strong>
      <span>${escapeHtml(bits.join(" · ") || "Details still being filled")}</span>
      <span>${escapeHtml(bookMoney(row.price, row.kind))}${row.negotiable ? " · negotiable" : ""}${mediaBits.length ? ` · ${mediaBits.join(" · ")}` : ""}</span>
    </span>
    ${row.archived
      ? `<button type="button" class="archive-btn" data-archive="${escapeHtml(row.id)}" data-archived="0">Unarchive</button>`
      : callButton(row.id, row.contacts, false)}
  </div>`;
}

function paintBook() {
  paintBookTabs();
  const rera = book.kind === "rera";
  const archived = book.kind === "archived";
  document.body.dataset.bookKind = book.kind;
  const panel = document.getElementById("book");
  const reraBits = document.querySelectorAll(".rera-only");
  reraBits.forEach((node) => { node.hidden = !rera; });
  if (!panel) return;
  panel.hidden = rera;
  if (rera) {
    paintReraCalls();
    return;
  }
  const rows = book.listings.filter((row) => archived ? row.archived : (!row.archived && row.kind === book.kind));
  const heading = BOOK_KINDS.find(([key]) => key === book.kind)[1];
  const note = archived
    ? `${rows.length} archived. These stay off the main books until you unarchive them.`
    : `${rows.length} on the desk. Add a listing from a WhatsApp note, or fill the form.`;
  panel.innerHTML = `
    <div class="book-head">
      <div>
        <h2>${heading}</h2>
        <p>${note}</p>
      </div>
      <div class="book-actions">
        ${archived ? "" : `<button type="button" id="book-add">Add listing</button>`}
      </div>
    </div>
    <div class="listing-grid">${rows.map(listingCard).join("") || `<p class="empty">${archived ? "No archived listings." : "No listings in this book yet."}</p>`}</div>
  `;
  paintReraCalls();
}

function paintReraCalls() {
  document.querySelectorAll("tr.project[data-reg]").forEach((row) => {
    const id = `rera:${row.dataset.reg}`;
    const cell = row.querySelector("td");
    if (!cell || cell.querySelector("[data-call], [data-fetch-phone], .call-btn")) return;
    cell.insertAdjacentHTML("beforeend", callButton(id, overlayOf(id).contacts, true));
  });
}

function omittedHtml(items) {
  const rows = items || [];
  if (!rows.length) return "";
  const videos = rows.filter((item) => item === "video").length;
  const photos = rows.filter((item) => item === "image").length;
  const bits = [
    videos ? `${videos} video${videos === 1 ? "" : "s"}` : "",
    photos ? `${photos} photo${photos === 1 ? "" : "s"}` : "",
  ].filter(Boolean);
  return `<p class="muted">WhatsApp left ${bits.join(" and ") || "media"} out of the export, so ${bits.length === 1 && (videos === 1 || photos === 1) ? "that file is" : "those files are"} not on the desk.</p>`;
}

function mediaHtml(items) {
  if (!items || !items.length) return `<p class="muted">No photos or videos yet.</p>`;
  return `<div class="media-grid">${items.map((item) => {
    const src = `/api/media/${encodeURIComponent(item.id)}`;
    const tag = item.tag ? `<span>${escapeHtml(item.tag)}</span>` : "";
    if (item.type === "video") {
      return `<figure><video src="${src}" controls playsinline preload="metadata"></video>${tag}</figure>`;
    }
    return `<figure><a href="${src}" target="_blank" rel="noopener"><img src="${src}" alt="${escapeHtml(item.tag || "Photo")}"></a>${tag}</figure>`;
  }).join("")}</div>`;
}

function contactsHtml(items) {
  if (!items || !items.length) return `<p class="muted">No contact number yet.</p>`;
  return `<ul class="contact-list">${items.map((item) => (
    `<li><a href="tel:+91${escapeHtml(item.phone)}">${escapeHtml(item.phone)}</a> · ${escapeHtml(item.role || "owner")}${item.name ? ` · ${escapeHtml(item.name)}` : ""}</li>`
  )).join("")}</ul>`;
}

function extrasHtml(id, overlay) {
  const pin = overlay.lat != null && overlay.lng != null
    ? `${Number(overlay.lat).toFixed(5)}, ${Number(overlay.lng).toFixed(5)}`
    : "No pin yet";
  return `
    <section class="extras" data-property="${escapeHtml(id)}">
      <h3>Photos and videos</h3>
      ${mediaHtml(overlay.media)}
      ${omittedHtml(overlay.omitted_media)}
      <form class="upload-form" data-upload="${escapeHtml(id)}">
        <label>Tag
          <select name="tag">${MEDIA_TAGS.map((tag) => `<option value="${tag}">${tag || "No tag"}</option>`).join("")}</select>
        </label>
        <label class="file-btn">Add photo or video
          <input type="file" name="file" accept="image/*,video/*" capture="environment">
        </label>
      </form>
      <h3>Contacts</h3>
      <p class="call-row">${callButton(id, overlay.contacts, String(id).startsWith("rera:"))}</p>
      ${contactsHtml(overlay.contacts)}
      <form class="contact-form" data-contact="${escapeHtml(id)}">
        <select name="role">${CONTACT_ROLES.map((role) => `<option value="${role}">${role}</option>`).join("")}</select>
        <input name="phone" inputmode="tel" placeholder="10-digit number" maxlength="16">
        <button type="submit">Save number</button>
      </form>
      <h3>Location</h3>
      <p>${escapeHtml(pin)}</p>
      <form class="geo-form" data-geo="${escapeHtml(id)}">
        <button type="button" data-gps="${escapeHtml(id)}">Use my location</button>
        <input name="maps_url" placeholder="Paste a Google Maps link">
        <button type="submit">Save pin</button>
      </form>
    </section>
  `;
}

function listingFacts(row) {
  const lines = [
    ["Book", BOOK_KINDS.find(([key]) => key === row.kind)?.[1]],
    ["Place", row.place],
    ["Landmark", row.landmark],
    ["Building", row.building],
    ["BHK", row.bhk],
    ["Plot", row.plot_area && `${row.plot_area} ${row.plot_unit || ""}`.trim()],
    ["Carpet", row.carpet_sqft && `${row.carpet_sqft} sq ft`],
    ["Super built-up", row.super_sqft && `${row.super_sqft} sq ft`],
    ["Floor", [row.floor, row.floors_total && `of ${row.floors_total}`].filter(Boolean).join(" ")],
    ["Year", row.year],
    ["Price", bookMoney(row.price, row.kind)],
    ["Rate", row.rent_psf && `₹${row.rent_psf} / sq ft`],
    ["Deposit", row.deposit && bookMoney(row.deposit, "resale")],
    ["Note", row.price_note || row.notes],
    ["Amenities", (row.amenities || []).join(", ")],
    ["WhatsApp", row.raw],
  ].filter(([, value]) => value);
  return `<dl class="listing-facts">${lines.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(String(value))}</dd></div>`).join("")}</dl>`;
}

function openListing(id) {
  const row = book.listings.find((item) => item.id === id);
  if (!row) return;
  book.open = id;
  const modal = document.getElementById("home-modal");
  document.getElementById("home-modal-title").textContent = row.title || "Listing";
  document.getElementById("home-modal-place").textContent = [row.place, row.landmark].filter(Boolean).join(" · ");
  const map = document.getElementById("home-modal-map");
  map.textContent = "";
  map.hidden = true;
  document.getElementById("home-modal-pin").textContent = row.lat != null ? "Pinned from the listing." : "No pin yet.";
  const archiveBtn = row.archived
    ? `<button type="button" class="archive-btn" data-archive="${escapeHtml(row.id)}" data-archived="0">Unarchive listing</button>`
    : `<button type="button" class="archive-btn" data-archive="${escapeHtml(row.id)}" data-archived="1">Archive listing</button>`;
  document.getElementById("home-modal-body").innerHTML = listingFacts(row) + extrasHtml(row.id, row) + archiveBtn;
  modal.hidden = false;
  document.body.classList.add("modal-open");
}

function fillHomeExtras(reg) {
  const body = document.getElementById("home-modal-body");
  if (!body) return;
  const existing = body.querySelector(".extras");
  if (existing) existing.remove();
  body.insertAdjacentHTML("beforeend", extrasHtml(`rera:${reg}`, overlayOf(reg)));
}

function refreshProperty(id) {
  if (String(id).startsWith("lst:")) openListing(id);
  else openHome(String(id).replace(/^rera:/, ""));
}

function listingFormHtml(draft) {
  const row = draft || {};
  const contacts = (row.contacts || []).map((item) => `${item.role || "owner"} ${item.phone}`).join("\n");
  return `
    <form id="listing-form" class="listing-form">
      <label>Paste WhatsApp text
        <textarea name="raw" rows="5" placeholder="3bhk 1370sqft carpet&#10;Uzan Bazar&#10;Rent 37k&#10;Owner number">${escapeHtml(row.raw || "")}</textarea>
      </label>
      <button type="button" id="listing-parse">Fill from text</button>
      <label>Book
        <select name="kind">${BOOK_KINDS.filter(([key]) => key !== "rera" && key !== "archived").map(([key, label]) => (
          `<option value="${key}" ${row.kind === key ? "selected" : ""}>${label}</option>`
        )).join("")}</select>
      </label>
      <label>Title <input name="title" value="${escapeHtml(row.title || "")}"></label>
      <label>Place <input name="place" value="${escapeHtml(row.place || "")}"></label>
      <label>Building <input name="building" value="${escapeHtml(row.building || "")}"></label>
      <label>BHK <input name="bhk" value="${escapeHtml(row.bhk || "")}"></label>
      <label>Plot size <input name="plot_area" inputmode="decimal" value="${escapeHtml(row.plot_area || "")}"></label>
      <label>Plot unit <input name="plot_unit" value="${escapeHtml(row.plot_unit || "")}" placeholder="katha, bigha, or sq ft"></label>
      <label>Carpet sq ft <input name="carpet_sqft" inputmode="decimal" value="${escapeHtml(row.carpet_sqft || "")}"></label>
      <label>Super built-up <input name="super_sqft" inputmode="decimal" value="${escapeHtml(row.super_sqft || "")}"></label>
      <label>Floor <input name="floor" value="${escapeHtml(row.floor || "")}"></label>
      <label>Price or rent <input name="price" inputmode="decimal" value="${escapeHtml(row.price || "")}"></label>
      <label>Rate per sq ft <input name="rent_psf" inputmode="decimal" value="${escapeHtml(row.rent_psf || "")}"></label>
      <label>Deposit <input name="deposit" inputmode="decimal" value="${escapeHtml(row.deposit || "")}"></label>
      <label>Maps link <input name="maps_url" value="${escapeHtml(row.maps_url || "")}"></label>
      <label>Contacts, one per line
        <textarea name="contacts" rows="3" placeholder="owner 98xxxxxxxx" required>${escapeHtml(contacts)}</textarea>
      </label>
      <label>Notes <textarea name="notes" rows="2">${escapeHtml(row.notes || "")}</textarea></label>
      <input type="hidden" name="lat" value="${escapeHtml(row.lat || "")}">
      <input type="hidden" name="lng" value="${escapeHtml(row.lng || "")}">
      <button type="submit">Save listing</button>
    </form>
  `;
}

function openListingForm(draft) {
  const modal = document.getElementById("home-modal");
  document.getElementById("home-modal-title").textContent = "Add listing";
  document.getElementById("home-modal-place").textContent = "Paste the WhatsApp note, or fill the fields.";
  const map = document.getElementById("home-modal-map");
  map.textContent = "";
  map.hidden = true;
  document.getElementById("home-modal-pin").textContent = "";
  const fallbackKind = (book.kind === "rera" || book.kind === "archived") ? "rent_residential" : book.kind;
  document.getElementById("home-modal-body").innerHTML = listingFormHtml(draft || { kind: fallbackKind });
  modal.hidden = false;
  document.body.classList.add("modal-open");
}

function parseContacts(text) {
  return String(text || "").split(/\n+/).map((line) => {
    const phone = (line.match(/[6-9]\d{9}/) || [])[0];
    const role = ((line.match(/\b(owner|guard|builder|broker)\b/i) || [])[1] || "owner").toLowerCase();
    return phone ? { role, phone } : null;
  }).filter(Boolean);
}

async function saveListingForm(form) {
  const data = Object.fromEntries(new FormData(form).entries());
  data.contacts = parseContacts(data.contacts);
  if (!data.contacts.length) throw new Error("A contact number is required.");
  data.negotiable = /negotiable/i.test(data.raw || data.notes || "");
  const res = await fetch("/api/listings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(payload.error || "The listing could not be saved.");
  await loadBook();
  openListing(payload.listing.id);
}

async function uploadMedia(form) {
  const file = form.querySelector("input[type=file]").files[0];
  if (!file) return;
  const body = new FormData();
  body.append("id", form.dataset.upload);
  body.append("tag", form.querySelector("select[name=tag]").value);
  body.append("file", file);
  const res = await fetch("/api/media", { method: "POST", body });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(payload.error || "The file could not be uploaded.");
  await loadBook();
  refreshProperty(form.dataset.upload);
}

document.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-book]");
  if (tab) {
    book.kind = tab.dataset.book;
    paintBook();
    return;
  }
  if (event.target.closest("[data-call]")) return;
  const fetchPhone = event.target.closest("[data-fetch-phone]");
  if (fetchPhone) {
    event.preventDefault();
    fetchBuilderPhone(fetchPhone.dataset.fetchPhone);
    return;
  }
  const archive = event.target.closest("[data-archive]");
  if (archive) {
    event.preventDefault();
    event.stopPropagation();
    setListingArchived(archive.dataset.archive, archive.dataset.archived === "1");
    return;
  }
  const card = event.target.closest("[data-listing]");
  if (card) {
    const id = card.dataset.listing;
    setTimeout(() => openListing(id), 0);
    return;
  }
  if (event.target.closest("#book-add")) {
    setTimeout(() => openListingForm(), 0);
    return;
  }
  const gps = event.target.closest("[data-gps]");
  if (gps) {
    if (!navigator.geolocation) {
      alert("This phone cannot share a location.");
      return;
    }
    navigator.geolocation.getCurrentPosition(async (pos) => {
      const res = await fetch("/api/overlay", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: gps.dataset.gps, lat: pos.coords.latitude, lng: pos.coords.longitude }),
      });
      if (res.ok) {
        await loadBook();
        refreshProperty(gps.dataset.gps);
      }
    }, () => alert("Location permission was refused."));
  }
});

document.addEventListener("submit", async (event) => {
  const listingForm = event.target.closest("#listing-form");
  if (listingForm) {
    event.preventDefault();
    try { await saveListingForm(listingForm); } catch (err) { alert(err.message); }
    return;
  }
  const contact = event.target.closest("[data-contact]");
  if (contact) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(contact).entries());
    const res = await fetch("/api/overlay", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: contact.dataset.contact, phone: data.phone, role: data.role }),
    });
    if (res.ok) {
      await loadBook();
      refreshProperty(contact.dataset.contact);
    }
    return;
  }
  const geo = event.target.closest("[data-geo]");
  if (geo) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(geo).entries());
    const res = await fetch("/api/overlay", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: geo.dataset.geo, maps_url: data.maps_url }),
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) alert(payload.error || "The pin could not be saved.");
    else {
      await loadBook();
      refreshProperty(geo.dataset.geo);
    }
  }
});

document.addEventListener("change", async (event) => {
  const zip = event.target.closest("#book-import");
  if (zip && zip.files[0]) {
    try { await importWhatsappZip(zip.files[0]); } catch (err) { alert(err.message); }
    zip.value = "";
    return;
  }
  const input = event.target.closest(".upload-form input[type=file]");
  if (!input || !input.files[0]) return;
  try { await uploadMedia(input.form); } catch (err) { alert(err.message); }
});

async function importWhatsappZip(file) {
  const body = new FormData();
  body.append("file", file);
  const res = await fetch("/api/listings/import", { method: "POST", body });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(payload.error || "The WhatsApp zip could not be imported.");
  await loadBook();
  const missing = (payload.imported || []).filter((row) => row.missing_contact).length;
  const bits = [`Imported ${payload.count || 0} listing${payload.count === 1 ? "" : "s"}.`];
  if (payload.skipped && payload.skipped.length) bits.push(`${payload.skipped.length} skipped.`);
  if (missing) bits.push(`${missing} still need a contact number.`);
  alert(bits.join(" "));
}

async function setListingArchived(id, archived) {
  const res = await fetch("/api/listings/archive", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, archived }),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    alert(payload.error || (archived ? "The listing could not be archived." : "The listing could not be unarchived."));
    return;
  }
  await loadBook();
  if (archived) {
    closeHome();
    book.kind = "archived";
    paintBook();
    return;
  }
  openListing(id);
}

async function fetchBuilderPhone(id) {
  const res = await fetch("/api/listings/fetch-contact", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    alert(payload.error || "The builder number could not be fetched.");
    return;
  }
  const contact = payload.contact || {};
  const label = [contact.name, contact.promoter, contact.source].filter(Boolean).join(" · ");
  if (!confirm(`Save builder number ${contact.phone}${label ? ` (${label})` : ""}?`)) return;
  const saved = await fetch("/api/overlay", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, phone: contact.phone, role: "builder", name: contact.name || "" }),
  });
  if (!saved.ok) {
    alert("The number could not be saved.");
    return;
  }
  await loadBook();
  refreshProperty(id);
}

document.addEventListener("click", async (event) => {
  if (event.target.id !== "listing-parse") return;
  const form = document.getElementById("listing-form");
  const text = form.querySelector("[name=raw]").value;
  const res = await fetch("/api/listings/parse", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    alert(payload.error || "The text could not be read.");
    return;
  }
  openListingForm(payload.listing);
});

const originalOpenHome = openHome;
openHome = function (reg) {
  originalOpenHome(reg);
  fillHomeExtras(reg);
};

const originalShowDesk = showDesk;
showDesk = function (which) {
  originalShowDesk(which);
  if (which === "inventory") {
    loadBook();
    paintBook();
  }
};

const originalRender = typeof render === "function" ? render : null;
if (originalRender) {
  render = function () {
    originalRender();
    paintReraCalls();
  };
}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

if (!document.body.dataset.desk) document.body.dataset.desk = "ask";
loadBook();
paintBook();
