const BOOK_KINDS = [
  ["rera", "New projects"],
  ["resale_residential", "Resale homes"],
  ["resale_commercial", "Resale commercial"],
  ["rent_residential", "Rent homes"],
  ["rent_commercial", "Rent commercial"],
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

function listingCard(row) {
  const bits = [
    row.bhk && `${row.bhk} BHK`,
    row.carpet_sqft && `${row.carpet_sqft} sq ft`,
    row.floor && `floor ${row.floor}`,
    row.place,
  ].filter(Boolean);
  const photo = (row.media || []).find((item) => item.type === "photo");
  const thumb = photo
    ? `<img src="/api/media/${encodeURIComponent(photo.id)}" alt="">`
    : `<span>${row.kind && row.kind.includes("commercial") ? "Space" : "Home"}</span>`;
  return `<button type="button" class="listing-card" data-listing="${escapeHtml(row.id)}">
    <span class="listing-thumb">${thumb}</span>
    <span class="listing-copy">
      <strong>${escapeHtml(row.title || "Listing")}</strong>
      <span>${escapeHtml(bits.join(" · ") || "Details still being filled")}</span>
      <span>${escapeHtml(bookMoney(row.price, row.kind))}${row.negotiable ? " · negotiable" : ""}</span>
    </span>
  </button>`;
}

function paintBook() {
  paintBookTabs();
  const rera = book.kind === "rera";
  document.body.dataset.bookKind = book.kind;
  const panel = document.getElementById("book");
  const reraBits = document.querySelectorAll(".rera-only");
  reraBits.forEach((node) => { node.hidden = !rera; });
  if (!panel) return;
  panel.hidden = rera;
  if (rera) return;
  const rows = book.listings.filter((row) => row.kind === book.kind);
  panel.innerHTML = `
    <div class="book-head">
      <div>
        <h2>${BOOK_KINDS.find(([key]) => key === book.kind)[1]}</h2>
        <p>${rows.length} on the desk. Add a listing from a WhatsApp note, or fill the form.</p>
      </div>
      <button type="button" id="book-add">Add listing</button>
    </div>
    <div class="listing-grid">${rows.map(listingCard).join("") || `<p class="empty">No listings in this book yet.</p>`}</div>
  `;
}

function mediaHtml(items) {
  if (!items || !items.length) return `<p class="muted">No photos or videos yet.</p>`;
  return `<div class="media-grid">${items.map((item) => {
    const src = `/api/media/${encodeURIComponent(item.id)}`;
    const tag = item.tag ? `<span>${escapeHtml(item.tag)}</span>` : "";
    if (item.type === "video") {
      return `<figure><video src="${src}" controls playsinline></video>${tag}</figure>`;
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
      <form class="upload-form" data-upload="${escapeHtml(id)}">
        <label>Tag
          <select name="tag">${MEDIA_TAGS.map((tag) => `<option value="${tag}">${tag || "No tag"}</option>`).join("")}</select>
        </label>
        <label class="file-btn">Add photo or video
          <input type="file" name="file" accept="image/*,video/*" capture="environment">
        </label>
      </form>
      <h3>Contacts</h3>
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
    ["Carpet", row.carpet_sqft && `${row.carpet_sqft} sq ft`],
    ["Super built-up", row.super_sqft && `${row.super_sqft} sq ft`],
    ["Floor", [row.floor, row.floors_total && `of ${row.floors_total}`].filter(Boolean).join(" ")],
    ["Year", row.year],
    ["Price", bookMoney(row.price, row.kind)],
    ["Rate", row.rent_psf && `₹${row.rent_psf} / sq ft`],
    ["Deposit", row.deposit && bookMoney(row.deposit, "resale")],
    ["Note", row.price_note || row.notes],
    ["Amenities", (row.amenities || []).join(", ")],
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
  map.hidden = row.lat == null;
  document.getElementById("home-modal-pin").textContent = row.lat != null ? "Pinned from the listing." : "No pin yet.";
  document.getElementById("home-modal-body").innerHTML = listingFacts(row) + extrasHtml(row.id, row);
  modal.hidden = false;
  document.body.classList.add("modal-open");
}

function fillHomeExtras(reg) {
  const body = document.getElementById("home-modal-body");
  if (!body || body.querySelector(".extras")) return;
  body.insertAdjacentHTML("beforeend", extrasHtml(`rera:${reg}`, overlayOf(reg)));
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
        <select name="kind">${BOOK_KINDS.filter(([key]) => key !== "rera").map(([key, label]) => (
          `<option value="${key}" ${row.kind === key ? "selected" : ""}>${label}</option>`
        )).join("")}</select>
      </label>
      <label>Title <input name="title" value="${escapeHtml(row.title || "")}"></label>
      <label>Place <input name="place" value="${escapeHtml(row.place || "")}"></label>
      <label>Building <input name="building" value="${escapeHtml(row.building || "")}"></label>
      <label>BHK <input name="bhk" value="${escapeHtml(row.bhk || "")}"></label>
      <label>Carpet sq ft <input name="carpet_sqft" inputmode="decimal" value="${escapeHtml(row.carpet_sqft || "")}"></label>
      <label>Super built-up <input name="super_sqft" inputmode="decimal" value="${escapeHtml(row.super_sqft || "")}"></label>
      <label>Floor <input name="floor" value="${escapeHtml(row.floor || "")}"></label>
      <label>Price or rent <input name="price" inputmode="decimal" value="${escapeHtml(row.price || "")}"></label>
      <label>Rate per sq ft <input name="rent_psf" inputmode="decimal" value="${escapeHtml(row.rent_psf || "")}"></label>
      <label>Deposit <input name="deposit" inputmode="decimal" value="${escapeHtml(row.deposit || "")}"></label>
      <label>Maps link <input name="maps_url" value="${escapeHtml(row.maps_url || "")}"></label>
      <label>Contacts, one per line
        <textarea name="contacts" rows="3" placeholder="owner 98xxxxxxxx">${escapeHtml(contacts)}</textarea>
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
  document.getElementById("home-modal-body").innerHTML = listingFormHtml(draft || { kind: book.kind === "rera" ? "rent_residential" : book.kind });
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
  if (String(form.dataset.upload).startsWith("lst:")) openListing(form.dataset.upload);
  else fillHomeExtras(form.dataset.upload.replace(/^rera:/, ""));
}

document.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-book]");
  if (tab) {
    book.kind = tab.dataset.book;
    paintBook();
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
        if (gps.dataset.gps.startsWith("lst:")) openListing(gps.dataset.gps);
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
      if (contact.dataset.contact.startsWith("lst:")) openListing(contact.dataset.contact);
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
      if (geo.dataset.geo.startsWith("lst:")) openListing(geo.dataset.geo);
    }
  }
});

document.addEventListener("change", async (event) => {
  const input = event.target.closest(".upload-form input[type=file]");
  if (!input || !input.files[0]) return;
  try { await uploadMedia(input.form); } catch (err) { alert(err.message); }
});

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

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

if (!document.body.dataset.desk) document.body.dataset.desk = "ask";
loadBook();
paintBook();
